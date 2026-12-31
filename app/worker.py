from __future__ import annotations

import asyncio
import random
import time
from pathlib import Path
from typing import Dict, List, Optional

from .config import config
from .database import db
from .diagnostics import classify_error, friendly_message, record_event
from .postprocess import apply_finishing_pass, create_compare_sheet, create_watermarked_preview
from .providers import ProviderError, ProviderResult, ProviderRequest, get_provider
from .providers.custom_api import find_custom_channel
from .qa import run_qa_check
from .templates import templates


class JobQueueWorker:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._workers: List[asyncio.Task[None]] = []
        self._enqueued: set[str] = set()
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        # Each ASGI lifespan owns its queue. Restore pending IDs from SQLite.
        self._queue = asyncio.Queue()
        self._enqueued.clear()
        settings = db.get_effective_settings()
        try:
            n = max(1, min(8, int(settings.get("max_concurrency") or config.max_concurrency)))
        except ValueError:
            n = config.max_concurrency
        # Re-queue any unfinished jobs left over from previous process exit
        for job in db.list_active_jobs():
            if job["status"] == "running" and job["provider"] != "mock":
                db.update_job(job["id"], status="failed", progress=0, error="服务中断，请确认云端任务状态后手动重试")
                db.refresh_order_status(job["order_id"])
                continue
            await self.enqueue(job["id"])
        for idx in range(n):
            self._workers.append(asyncio.create_task(self._worker_loop(idx)))

    async def stop(self) -> None:
        self._running = False
        for task in self._workers:
            task.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    async def enqueue(self, job_id: str) -> None:
        if job_id in self._enqueued:
            return
        self._enqueued.add(job_id)
        await self._queue.put(job_id)

    async def _worker_loop(self, worker_idx: int) -> None:
        while self._running:
            try:
                job_id = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                await self._process_job(job_id)
            except Exception as exc:  # pragma: no cover - safety net
                job = db.get_job(job_id)
                if job:
                    db.update_job(job_id, status="failed", error=f"内部调度异常: {exc}", progress=0)
                    db.refresh_order_status(job["order_id"])
            finally:
                self._enqueued.discard(job_id)
                self._queue.task_done()

    async def _process_job(self, job_id: str) -> None:
        job = db.get_job(job_id)
        if not job or job["status"] not in ("queued","running","failed"):
            return
        item = db.get_item(job["item_id"])
        group = db.get_group(job["group_id"])
        spec = templates.get(job["template_id"])
        if not item or not group or not spec:
            db.update_job(job_id, status="failed", error="关联的原图、分组或模板已被删除", progress=0)
            db.refresh_order_status(job["order_id"])
            return

        settings = db.get_effective_settings()
        if job["provider"]=="openai_gpt" and job.get("image_model_override"):
            settings = {**settings, "openai_image_model":job["image_model_override"]}
        try:
            usd_to_cny = float(settings.get("usd_to_cny") or config.usd_to_cny)
        except ValueError:
            usd_to_cny = config.usd_to_cny
        watermark_text = settings.get("watermark_text") or config.default_watermark_text


        quality = (job.get("quality_override") or "").strip() or group.get("quality") or spec.default_quality
        aspect_ratio = group.get("aspect_ratio") or spec.default_aspect_ratio
        order_row = db.get_order_summary(job["order_id"]) or {}
        if order_row.get("profile_id"):
            prof = db.get_profile(str(order_row["profile_id"]))
            if prof and prof.get("watermark_text"):
                watermark_text = str(prof["watermark_text"])
        input_path = Path(item["original_path"])
        if not input_path.is_file():
            db.update_job(job_id, status="failed", error=f"找不到原图文件: {input_path.name}", progress=0)
            db.refresh_order_status(job["order_id"])
            return

        started = time.perf_counter()
        attempts = int(job.get("attempts") or 0) + 1
        db.update_job(job_id, status="running", progress=10, attempts=attempts, error="")
        db.refresh_order_status(job["order_id"])

        async def on_progress(pct: int, stage: str) -> None:
            db.update_job(job_id, progress=max(10, min(95, pct)), metadata={"stage": stage})

        extra_image_paths: List[Path] = []
        ref_raw = (group.get("ref_image_path") or "").strip()
        if ref_raw:
            ref_path = Path(ref_raw)
            if ref_path.is_file():
                extra_image_paths.append(ref_path)

        checkpoint = config.data_dir / "outputs" / f"{job_id}.raw"
        recovering = checkpoint.is_file() and job["status"] != "succeeded"
        if recovering:
            result = ProviderResult(await asyncio.to_thread(checkpoint.read_bytes),
                                    model=job.get("model") or "", remote_task_id=job.get("remote_task_id") or "",
                                    cost_usd=job.get("cost_usd") or 0)
        else:
            # A timeout can occur after billing. Only an operator may resubmit.
            result = None
            last_err = ""
            try:
                req = ProviderRequest(
                    input_path=input_path,
                    prompt=job["prompt_used"],
                    template=spec,
                    quality=quality,
                    aspect_ratio=aspect_ratio,
                    seed=int(job["seed"] or random.randint(1, 2_000_000_000)),
                    settings=settings,
                    extra_image_paths=extra_image_paths,
                    on_progress=on_progress,
                )
                result = await get_provider(job["provider"]).run(req)
            except Exception as exc:
                err_cat, http_status = classify_error(exc)
                last_err = friendly_message(err_cat, http_status)
                record_event(
                    provider=job["provider"],
                    model=job.get("model") or "",
                    stage="batch",
                    ok=False,
                    http_status=http_status,
                    error_category=err_cat,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )

            if result is None:
                duration_ms = int((time.perf_counter() - started) * 1000)
                db.update_job(
                    job_id,
                    status="failed",
                    progress=0,
                    error=last_err or "任务执行失败",
                    duration_ms=duration_ms,
                )
                db.refresh_order_status(job["order_id"])
                return

        # Keep the remote receipt even if local processing fails or is interrupted.
        db.update_job(job_id, model=result.model, remote_task_id=result.remote_task_id,
                      cost_usd=round(float(result.cost_usd or 0), 4))
        await on_progress(86, "optical_finishing")
        output_path = config.data_dir / "outputs" / f"{job_id}.png"
        preview_path = config.data_dir / "previews" / f"{job_id}.jpg"
        compare_path = config.data_dir / "compares" / f"{job_id}.jpg"

        try:
            if not recovering:
                temp = checkpoint.with_suffix(".partial")
                try:
                    await asyncio.to_thread(temp.write_bytes, result.image_bytes)
                    temp.replace(checkpoint)
                finally:
                    temp.unlink(missing_ok=True)
            await asyncio.to_thread(apply_finishing_pass, result.image_bytes, spec.finishing, output_path, int(job["seed"] or 42))
            await asyncio.to_thread(create_watermarked_preview, output_path, preview_path, watermark_text)
            await asyncio.to_thread(create_compare_sheet, input_path, output_path, compare_path, f"{spec.code} {spec.name}")

            await on_progress(93, "auto_qa")
            qa_res = await run_qa_check(input_path, output_path, group.get("preserve_notes") or spec.preserve_defaults, {} if recovering else settings)

        except Exception:
            import io
            from PIL import Image
            from .finishing import validate_result
            try:
                with Image.open(io.BytesIO(result.image_bytes)) as raw:
                    validate_result(raw.convert("RGB"))
            except Exception:
                checkpoint.unlink(missing_ok=True)
            message = ("已缓存模型结果，重试仅恢复本地处理。" if checkpoint.exists()
                       else "模型结果损坏或缓存失败，请先核对云端扣费。")
            duration_ms = int((time.perf_counter() - started) * 1000)
            db.update_job(job_id, status="failed", progress=0, error=message, duration_ms=duration_ms)
            db.refresh_order_status(job["order_id"])
            record_event(provider=job["provider"], model=result.model, stage="batch", ok=False,
                         error_category="finishing", latency_ms=duration_ms, summary=message)
            return

        cost_usd = round(float(result.cost_usd or 0.0), 4)
        flat_cny_raw = ""
        if job["provider"] == "openai_gpt":
            flat_cny_raw = (settings.get("openai_flat_cost_cny") or "").strip()
        elif job["provider"] == "gemini":
            flat_cny_raw = (settings.get("gemini_flat_cost_cny") or "").strip()
        elif job["provider"] == "qwen_wan":
            flat_cny_raw = (settings.get("dashscope_flat_cost_cny") or "").strip()
        elif job["provider"] == "custom_api" or job["provider"].startswith("custom:"):
            cid = job["provider"].split(":", 1)[1] if job["provider"].startswith("custom:") else None
            ch = find_custom_channel(settings, cid)
            if ch and ch["flat_cost_cny"] > 0:
                flat_cny_raw = str(ch["flat_cost_cny"])

        if flat_cny_raw:
            try:
                flat_cny = float(flat_cny_raw)
                if flat_cny > 0:
                    cost_cny = round(flat_cny, 4)
                    cost_usd = round(flat_cny / max(0.01, usd_to_cny), 4)
                else:
                    cost_cny = round(cost_usd * usd_to_cny, 4)
            except ValueError:
                cost_cny = round(cost_usd * usd_to_cny, 4)
        else:
            cost_cny = round(cost_usd * usd_to_cny, 4)
        duration_ms = int((time.perf_counter() - started) * 1000)

        record_event(
            provider=job["provider"],
            model=result.model,
            stage="batch",
            ok=True,
            http_status=200,
            latency_ms=duration_ms,
            summary=f"批处理完成（{duration_ms}ms）",
        )

        meta: Dict[str, object] = {
            **result.metadata,
            "stage": "completed",
            "finishing_preset": spec.finishing.preset,
            "qa": qa_res,
        }
        db.update_job(
            job_id,
            status="succeeded",
            progress=100,
            model=result.model,
            remote_task_id=result.remote_task_id,
            output_path=str(output_path),
            preview_path=str(preview_path),
            compare_path=str(compare_path),
            cost_usd=cost_usd,
            cost_cny=cost_cny,
            duration_ms=duration_ms,
            qa_score=int(qa_res.get("score", -1)),
            qa_summary=str(qa_res.get("summary", "")),
            metadata=meta,
            error="",
        )
        try:
            checkpoint.unlink(missing_ok=True)
        except OSError:
            pass
        db.refresh_order_status(job["order_id"])


def resolve_provider_for_group(group: dict, spec, settings: dict, override: Optional[str] = None) -> str:
    if override:
        return override
    if group.get("provider_override"):
        return str(group["provider_override"])
    default_setting = settings.get("default_provider", "mock")
    if default_setting == "mock":
        return "mock"
    # If template's default provider is configured, prefer it; otherwise fall back to configured default_setting
    try:
        tpl_provider = get_provider(spec.default_provider)
        if tpl_provider.is_configured(settings, spec):
            return spec.default_provider
    except ProviderError:
        pass
    return default_setting


worker = JobQueueWorker()

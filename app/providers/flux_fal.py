from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

import httpx

from ..models import TemplateSpec
from .base import (
    fetch_result,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    detect_image_ext,
    image_to_data_url,
)

QUALITY_COST_USD = {
    "low": 0.03,
    "medium": 0.05,
    "high": 0.08,
}

QUALITY_RESOLUTION = {
    "low": "768sq",
    "medium": "1k",
    "high": "2k",
}

ALLOWED_RATIOS = {"1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"}


class FluxFalProvider(RetouchProvider):
    """Black Forest Labs FLUX 编辑系列（通过 fal.ai 队列 API 调用）."""

    name = "flux_fal"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("fal_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        fal_key = req.settings.get("fal_key", "").strip()
        if not fal_key:
            raise ProviderError("未配置 FAL_KEY，请在设置面板填写或切换其他引擎")
        base_url = (req.settings.get("fal_queue_base_url") or "https://queue.fal.run").rstrip("/")
        endpoint_id = (req.settings.get("fal_flux_endpoint") or "blackforestlabs/flux-3.1/edit-image").strip("/")
        res_setting = (req.settings.get("fal_flux_resolution") or "auto").strip().lower()
        try:
            safety_tol = max(0, min(4, int(req.settings.get("fal_safety_tolerance") or "2")))
        except ValueError:
            safety_tol = 2

        headers = {
            "Authorization": f"Key {fal_key}",
            "Content-Type": "application/json",
        }
        data_url = image_to_data_url(req.input_path)
        extra_urls = [image_to_data_url(p) for p in req.extra_image_paths if p.is_file()]

        # Kontext 单图端点使用 image_url，FLUX.2 / FLUX.3+ 使用 image_urls 数组
        if "kontext" in endpoint_id.lower() and not extra_urls:
            payload: Dict[str, Any] = {
                "prompt": req.prompt,
                "image_url": data_url,
                "seed": req.seed,
                "safety_tolerance": safety_tol,
            }
            if req.aspect_ratio in ALLOWED_RATIOS:
                payload["aspect_ratio"] = req.aspect_ratio
        else:
            resolution = QUALITY_RESOLUTION.get(req.quality, "1k") if res_setting == "auto" else res_setting
            payload = {
                "prompt": req.prompt,
                "image_urls": [data_url, *extra_urls],
                "enable_safety_checker": True,
                "safety_tolerance": safety_tol,
                "resolution": resolution,
                "seed": req.seed,
            }
            if req.aspect_ratio in ALLOWED_RATIOS:
                payload["aspect_ratio"] = req.aspect_ratio
            if req.mask_path and req.mask_path.is_file():
                payload["mask_url"] = image_to_data_url(req.mask_path)

        submit_url = f"{base_url}/{endpoint_id}"
        if req.on_progress:
            await req.on_progress(18, "fal_submit")

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            submit_resp = await client.post(submit_url, headers=headers, json=payload)
            if submit_resp.status_code >= 400:
                raise ProviderError(f"fal.ai 提交失败 (HTTP {submit_resp.status_code}): {submit_resp.text[:400]}")
            ticket = submit_resp.json()
            request_id = str(ticket.get("request_id", ""))
            status_url = ticket.get("status_url") or f"{base_url}/{endpoint_id}/requests/{request_id}/status"
            response_url = ticket.get("response_url") or f"{base_url}/{endpoint_id}/requests/{request_id}"

            result_data: Optional[Dict[str, Any]] = None
            for attempt in range(90):
                await asyncio.sleep(2.0)
                st_resp = await fetch_result(client, status_url, headers={"Authorization": f"Key {fal_key}"})
                if st_resp.status_code >= 400:
                    raise ProviderError(f"fal.ai 状态查询失败 (HTTP {st_resp.status_code}): {st_resp.text[:300]}")
                st = st_resp.json()
                status = str(st.get("status", "")).upper()
                if req.on_progress:
                    pct = min(80, 25 + attempt * 2)
                    await req.on_progress(pct, f"fal_{status.lower() or 'polling'}")
                if status == "COMPLETED":
                    res_resp = await fetch_result(client, response_url, headers={"Authorization": f"Key {fal_key}"})
                    if res_resp.status_code >= 400:
                        raise ProviderError(f"fal.ai 拉取结果失败 (HTTP {res_resp.status_code}): {res_resp.text[:300]}")
                    result_data = res_resp.json()
                    break
                if status in ("FAILED", "CANCELLED"):
                    raise ProviderError(f"fal.ai 任务失败: {str(st)[:300]}")

            if result_data is None:
                raise ProviderError(f"fal.ai 任务超时 (request_id={request_id})")

            images = result_data.get("images") or []
            if not images:
                single = result_data.get("image")
                images = [single] if isinstance(single, dict) else []
            if not images or not images[0].get("url"):
                raise ProviderError(f"fal.ai 返回缺少图片 URL: {str(result_data)[:300]}")

            img_url = images[0]["url"]
            img_resp = await fetch_result(client, img_url)
            img_resp.raise_for_status()
            img_bytes = img_resp.content

        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=endpoint_id,
            remote_task_id=request_id,
            cost_usd=QUALITY_COST_USD.get(req.quality, 0.05),
            metadata={"endpoint": endpoint_id, "aspect_ratio": req.aspect_ratio},
        )

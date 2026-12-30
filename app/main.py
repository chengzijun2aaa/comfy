from __future__ import annotations

import random
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .series import router as series_router
from .director import router as director_router
from .quick import router as quick_router
from .production import router as production_router
from .config import PROVIDER_LABELS, SETTING_DEFS, WEB_DIR, config, mask_secret
from .database import db, new_id
from .exporter import build_order_export_zip
from .models import (
    ExportRequest,
    GroupCreate,
    GroupUpdate,
    OrderCreate,
    PkRaceRequest,
    PricingEstimateRequest,
    ProfileCreate,
    ProfileUpdate,
    ReviewUpdate,
    RunOrderRequest,
    SettingsUpdate,
    TemplateRawUpdate,
    WorkflowBindRequest,
    WorkflowImportRequest,
)
from .postprocess import create_xhs_cover, inspect_image_size
from .providers import provider_status_list
from .templates import templates
from .worker import resolve_provider_for_group, worker
from .workflows import WORKFLOWS_DIR, delete_workflow, get_workflow_detail, list_workflows, save_workflow_json
from .xhs_copy import estimate_order_quote, generate_xhs_content_kit

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _safe_filename(name: str) -> str:
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        ext = ".png"
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+", "_", stem).strip("_")[:48] or "image"
    return f"{cleaned}{ext}"


def _verify_inside_data(target: Path) -> Path:
    resolved = target.resolve()
    try:
        resolved.relative_to(config.data_dir.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="非法文件路径")
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return resolved


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    config.ensure_dirs()
    templates.reload()
    await worker.start()
    yield
    await worker.stop()


app = FastAPI(title="AI Retouch Studio", version=__version__, lifespan=lifespan)
app.include_router(series_router)
app.include_router(director_router)
app.include_router(quick_router)
app.include_router(production_router)


@app.middleware("http")
async def disable_static_cache(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@app.get("/api/health")
async def health() -> dict:
    settings = db.get_effective_settings()
    return {
        "ok": True,
        "version": __version__,
        "templates_count": len(templates.list_all()),
        "providers": provider_status_list(settings),
        "default_provider": settings.get("default_provider", "mock"),
    }


@app.get("/api/dashboard")
async def dashboard() -> dict:
    settings = db.get_effective_settings()
    return {
        "stats": db.get_dashboard_stats(),
        "providers": provider_status_list(settings),
        "default_provider": settings.get("default_provider", "mock"),
        "templates_count": len(templates.list_all()),
    }


# ---------------- Settings ----------------
@app.get("/api/settings")
async def get_settings() -> dict:
    effective = db.get_effective_settings()
    items = []
    for key, meta in SETTING_DEFS.items():
        val = effective.get(key, "")
        is_secret = bool(meta["secret"])
        items.append(
            {
                "key": key,
                "label": meta["label"],
                "secret": is_secret,
                "configured": bool(val),
                "value": mask_secret(val) if is_secret else val,
            }
        )
    return {
        "items": items,
        "providers": provider_status_list(effective),
        "provider_labels": PROVIDER_LABELS,
    }


@app.put("/api/settings")
async def put_settings(body: SettingsUpdate) -> dict:
    db.update_settings(body.values)
    return await get_settings()


@app.delete("/api/settings/{key}")
async def delete_setting(key: str) -> dict:
    if key not in SETTING_DEFS:
        raise HTTPException(status_code=404, detail="未知配置项")
    db.clear_setting(key)
    return await get_settings()


# ---------------- Templates ----------------
@app.get("/api/templates")
async def list_templates(
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    q: Optional[str] = None,
) -> dict:
    items = [t.model_dump() for t in templates.list_all(category, subcategory, q)]
    return {"items": items, "tree": templates.category_tree(), "total": len(templates.list_all())}


@app.get("/api/templates/tree")
async def template_tree() -> dict:
    return {"tree": templates.category_tree(), "total": len(templates.list_all())}


@app.get("/api/templates/menu-text")
async def template_menu_text() -> dict:
    return {"text": templates.render_menu_text()}


@app.post("/api/templates/reload")
async def reload_templates() -> dict:
    items = [t.model_dump() for t in templates.reload()]
    return {"count": len(items), "items": items, "tree": templates.category_tree()}


@app.get("/api/templates/{template_id}")
async def get_template(template_id: str) -> dict:
    spec = templates.get(template_id)
    raw = templates.get_raw_yaml(template_id)
    if not spec or raw is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    return {"template": spec.model_dump(), "yaml_content": raw}


@app.post("/api/templates")
async def create_template(body: TemplateRawUpdate) -> dict:
    try:
        spec, _ = templates.save_raw_yaml(body.yaml_content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"模板 YAML 校验失败: {exc}")
    return {"template": spec.model_dump()}


@app.put("/api/templates/{template_id}")
async def update_template(template_id: str, body: TemplateRawUpdate) -> dict:
    if not templates.get(template_id):
        raise HTTPException(status_code=404, detail="模板不存在")
    try:
        spec, _ = templates.save_raw_yaml(body.yaml_content, expected_id=template_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"模板 YAML 校验失败: {exc}")
    return {"template": spec.model_dump()}


@app.delete("/api/templates/{template_id}")
async def delete_template(template_id: str) -> dict:
    if not templates.delete(template_id):
        raise HTTPException(status_code=404, detail="模板不存在")
    return {"deleted": True}


@app.post("/api/templates/{template_id}/bind-workflow")
async def bind_template_workflow(template_id: str, body: WorkflowBindRequest) -> dict:
    try:
        spec = templates.bind_workflow(
            template_id=template_id,
            workflow_ref=body.workflow_ref,
            runninghub_workflow_id=body.runninghub_workflow_id,
            bindings=[b.model_dump() for b in body.bindings],
            set_as_default_provider=body.set_as_default_provider,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"template": spec.model_dump()}


# ---------------- Workflows (ComfyUI JSON Blueprints & Node Graphs) ----------------
@app.get("/api/workflows")
async def api_list_workflows() -> dict:
    wfs = list_workflows()
    all_tpls = templates.list_all()
    for wf in wfs:
        matched = [t for t in all_tpls if t.workflow_ref == wf["id"]]
        wf["linked_templates_count"] = len(matched)
        wf["linked_template_codes"] = [f"{t.code} {t.name}" for t in matched[:8]]
    return {"items": wfs}


@app.get("/api/workflows/{wf_id}")
async def api_get_workflow(wf_id: str) -> dict:
    detail = get_workflow_detail(wf_id)
    if not detail:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return {"workflow": detail}


@app.get("/api/workflows/{wf_id}/download")
async def api_download_workflow(wf_id: str) -> FileResponse:
    detail = get_workflow_detail(wf_id)
    if not detail:
        raise HTTPException(status_code=404, detail="工作流不存在")
    target = (WORKFLOWS_DIR / detail["filename"]).resolve()
    target.relative_to(WORKFLOWS_DIR.resolve())
    return FileResponse(target, filename=detail["filename"], media_type="application/json")


@app.post("/api/workflows/import")
async def api_import_workflow(body: WorkflowImportRequest) -> dict:
    try:
        wf = save_workflow_json(body.id, body.raw_json)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"导入失败: {exc}")
    return {"workflow": wf}


@app.delete("/api/workflows/{wf_id}")
async def api_delete_workflow(wf_id: str) -> dict:
    if not delete_workflow(wf_id):
        raise HTTPException(status_code=404, detail="工作流不存在")
    return {"deleted": True}


# ---------------- Client / Character Profiles ----------------
@app.get("/api/profiles")
async def api_list_profiles() -> dict:
    return {"items": db.list_profiles()}


@app.post("/api/profiles")
async def api_create_profile(body: ProfileCreate) -> dict:
    return {"profile": db.create_profile(body.model_dump())}


@app.put("/api/profiles/{profile_id}")
async def api_update_profile(profile_id: str, body: ProfileUpdate) -> dict:
    updated = db.update_profile(profile_id, body.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="档案不存在")
    return {"profile": updated}


@app.delete("/api/profiles/{profile_id}")
async def api_delete_profile(profile_id: str) -> dict:
    if not db.delete_profile(profile_id):
        raise HTTPException(status_code=404, detail="档案不存在")
    return {"deleted": True}


# ---------------- Pricing Estimator ----------------
@app.post("/api/pricing/estimate")
async def api_pricing_estimate(body: PricingEstimateRequest) -> dict:
    spec = templates.get(body.template_id)
    if not spec:
        raise HTTPException(status_code=404, detail="模板不存在")
    settings = db.get_effective_settings()
    try:
        rate = float(settings.get("usd_to_cny") or config.usd_to_cny)
    except ValueError:
        rate = config.usd_to_cny
    try:
        flat_cny = float(settings.get("openai_flat_cost_cny") or 0.0)
    except ValueError:
        flat_cny = 0.0
    res = estimate_order_quote(
        image_count=body.image_count,
        unit_cost_usd=spec.est_cost_usd,
        quality=body.quality,
        variants=body.variants,
        suggested_unit_price_cny=spec.suggested_price_cny,
        usd_to_cny=rate,
        retry_factor=body.retry_factor,
        rush_multiplier=body.rush_multiplier,
        discount_rate=body.discount_rate,
        flat_cost_cny=flat_cny,
    )
    return {"template": {"id": spec.id, "code": spec.code, "name": spec.name}, **res}


# ---------------- Orders ----------------
@app.get("/api/orders")
async def list_orders() -> dict:
    return {"items": db.list_orders()}


@app.post("/api/orders")
async def create_order(body: OrderCreate) -> dict:
    return {
        "order": db.create_order(
            body.name,
            body.customer,
            body.quoted_price_cny,
            body.notes,
            profile_id=body.profile_id or "",
        )
    }


@app.get("/api/orders/{order_id}")
async def get_order(order_id: str) -> dict:
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    return {"order": order}


@app.delete("/api/orders/{order_id}")
async def delete_order(order_id: str) -> dict:
    if not db.delete_order(order_id):
        raise HTTPException(status_code=404, detail="订单不存在")
    return {"deleted": True}


# ---------------- Groups & Uploads ----------------
@app.post("/api/orders/{order_id}/groups")
async def create_group(order_id: str, body: GroupCreate) -> dict:
    if not db.get_order_summary(order_id):
        raise HTTPException(status_code=404, detail="订单不存在")
    spec = templates.get(body.template_id)
    if not spec:
        raise HTTPException(status_code=400, detail=f"模板不存在: {body.template_id}")
    group = db.create_group(
        order_id=order_id,
        name=body.name,
        template_id=body.template_id,
        provider_override=body.provider_override or "",
        preserve_notes=body.preserve_notes,
        extra_prompt=body.extra_prompt,
        fx_intensity=body.fx_intensity or spec.default_fx_intensity,
        variants_per_image=body.variants_per_image,
        quality=body.quality or spec.default_quality,
        aspect_ratio=body.aspect_ratio or spec.default_aspect_ratio,
    )
    return {"group": group}


@app.put("/api/groups/{group_id}")
async def update_group(group_id: str, body: GroupUpdate) -> dict:
    if group_id.startswith("arc_"):
        raise HTTPException(409, "已归档作品不可更换配方")
    if body.template_id and not templates.get(body.template_id):
        raise HTTPException(status_code=400, detail=f"模板不存在: {body.template_id}")
    fields = body.model_dump(exclude_unset=True)
    updated = db.update_group(group_id, fields)
    if not updated:
        raise HTTPException(status_code=404, detail="分组不存在")
    return {"group": updated}


@app.delete("/api/groups/{group_id}")
async def delete_group(group_id: str) -> dict:
    group = db.get_group(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    db.delete_group(group_id)
    db.refresh_order_status(group["order_id"])
    return {"deleted": True}


@app.post("/api/groups/{group_id}/items")
async def upload_items(group_id: str, files: List[UploadFile] = File(...)) -> dict:
    group = db.get_group(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    if group_id.startswith("arc_"):
        raise HTTPException(409, "请新建分组再上传原图")
    order_id = group["order_id"]
    created = []
    for upload in files:
        orig_name = upload.filename or "image.png"
        ext = Path(orig_name).suffix.lower()
        if ext and ext not in ALLOWED_IMAGE_EXTS:
            raise HTTPException(status_code=400, detail=f"不支持的图片格式: {orig_name}（仅支持 PNG/JPG/WEBP/BMP）")
        data = await upload.read()
        if not data:
            continue
        if len(data) > 30 * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"图片过大 (>30MB): {orig_name}")
        safe_name = _safe_filename(orig_name)
        dest = config.data_dir / "uploads" / f"{new_id('u')}_{safe_name}"
        dest.write_bytes(data)
        try:
            w, h = inspect_image_size(dest)
        except Exception:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=f"无法解析图片文件: {orig_name}")
        item = db.create_item(order_id, group_id, orig_name, str(dest), w, h)
        created.append(item)
    return {"items": created}


@app.post("/api/groups/{group_id}/reference")
async def upload_group_reference(group_id: str, file: UploadFile = File(...)) -> dict:
    group = db.get_group(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    orig_name = file.filename or "ref.png"
    ext = Path(orig_name).suffix.lower()
    if ext and ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail=f"不支持的参考图格式: {orig_name}")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="参考图为空")
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="参考图过大 (>30MB)")
    dest = config.data_dir / "uploads" / f"{new_id('ref')}_{_safe_filename(orig_name)}"
    dest.write_bytes(data)
    try:
        inspect_image_size(dest)
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"无法解析参考图: {orig_name}")
    updated = db.update_group(group_id, {"ref_image_path": str(dest), "ref_image_name": orig_name})
    return {"group": updated}


@app.delete("/api/groups/{group_id}/reference")
async def clear_group_reference(group_id: str) -> dict:
    group = db.get_group(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    updated = db.update_group(group_id, {"ref_image_path": "", "ref_image_name": ""})
    return {"group": updated}


@app.get("/api/media/group/{group_id}/reference")
async def media_group_reference(group_id: str) -> FileResponse:
    group = db.get_group(group_id)
    if not group or not group.get("ref_image_path"):
        raise HTTPException(status_code=404, detail="未上传参考图")
    return FileResponse(_verify_inside_data(Path(group["ref_image_path"])))


@app.delete("/api/items/{item_id}")
async def delete_item(item_id: str) -> dict:
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="原图不存在")
    db.delete_item(item_id)
    db.refresh_order_status(item["order_id"])
    return {"deleted": True}


# ---------------- Execution & Jobs ----------------
@app.post("/api/orders/{order_id}/run")
async def run_order(order_id: str, body: RunOrderRequest) -> dict:
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    settings = db.get_effective_settings()
    enqueued: List[str] = []

    target_groups = set(body.group_ids) if body.group_ids else None
    for group in order["groups"]:
        if group["id"].startswith("arc_"):
            continue
        if target_groups is not None and group["id"] not in target_groups:
            continue
        spec = templates.get(group["template_id"])
        if not spec:
            continue
        provider_name = resolve_provider_for_group(group, spec, settings, body.provider_override)
        variants = int(group.get("variants_per_image") or 1)
        fx_intensity = group.get("fx_intensity") or spec.default_fx_intensity
        has_ref = bool((group.get("ref_image_path") or "").strip() and Path(group["ref_image_path"]).is_file())
        prompt = templates.compose_prompt(
            spec,
            group.get("preserve_notes", ""),
            group.get("extra_prompt", ""),
            fx_intensity=fx_intensity,
            has_ref_image=has_ref,
        )

        for item in group["items"]:
            existing_jobs = item.get("jobs", [])
            if body.only_rejected:
                for ej in existing_jobs:
                    if ej["review_status"] == "rejected" or ej["status"] == "failed":
                        db.update_job(
                            ej["id"],
                            status="queued",
                            review_status="pending",
                            progress=5,
                            provider=provider_name,
                            prompt_used=prompt,
                            seed=random.randint(1, 2_000_000_000),
                            error="",
                        )
                        await worker.enqueue(ej["id"])
                        enqueued.append(ej["id"])
                continue

            if not existing_jobs or body.force_rerun:
                for v in range(1, variants + 1):
                    job = db.create_job(
                        order_id=order_id,
                        group_id=group["id"],
                        item_id=item["id"],
                        variant_index=v if not existing_jobs else len(existing_jobs) + v,
                        template_id=spec.id,
                        provider=provider_name,
                        model="",
                        prompt_used=prompt,
                        seed=random.randint(1, 2_000_000_000),
                    )
                    await worker.enqueue(job["id"])
                    enqueued.append(job["id"])
            else:
                for ej in existing_jobs:
                    if ej["status"] == "failed":
                        db.update_job(
                            ej["id"],
                            status="queued",
                            progress=5,
                            provider=provider_name,
                            prompt_used=prompt,
                            seed=random.randint(1, 2_000_000_000),
                            error="",
                        )
                        await worker.enqueue(ej["id"])
                        enqueued.append(ej["id"])

    db.refresh_order_status(order_id)
    if not enqueued:
        return JSONResponse({"enqueued": 0, "job_ids": [], "message": "没有需要执行或重试的新任务"})
    return {"enqueued": len(enqueued), "job_ids": enqueued}


@app.post("/api/jobs/{job_id}/retry")
async def retry_job(job_id: str) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job["group_id"].startswith("arc_"):
        raise HTTPException(409,"归档件请从原配方返修")
    if job["status"] in ("running","queued"):
        raise HTTPException(409,"任务已在队列中")
    updated = db.update_job(
        job_id,
        status="queued",
        review_status="pending",
        progress=5,
        seed=random.randint(1, 2_000_000_000),
        error="",
    )
    await worker.enqueue(job_id)
    db.refresh_order_status(job["order_id"])
    return {"job": updated}


@app.patch("/api/jobs/{job_id}/review")
async def review_job(job_id: str, body: ReviewUpdate) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job["status"] != "succeeded":
        raise HTTPException(409, "只能审核已完成的任务")
    updated = db.update_job(job_id, review_status=body.review_status)
    return {"job": updated}


@app.post("/api/orders/{order_id}/approve-all")
async def approve_all(order_id: str) -> dict:
    jobs = db.list_jobs_for_order(order_id)
    count = 0
    for j in jobs:
        if j["status"] == "succeeded" and j["review_status"] == "pending":
            db.update_job(j["id"], review_status="approved")
            count += 1
    return {"approved": count}


@app.post("/api/orders/{order_id}/pk")
async def run_pk_race(order_id: str, body: PkRaceRequest) -> dict:
    """多引擎赛马 PK：同一组原图同时发给多个引擎，方便用滑块对比选冠军."""
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if body.group_id.startswith("arc_"):
        raise HTTPException(409, "归档件请从原配方返修")
    group = next((g for g in order["groups"] if g["id"] == body.group_id), None)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    spec = templates.get(group["template_id"])
    if not spec:
        raise HTTPException(status_code=400, detail="模板不存在")

    fx_intensity = group.get("fx_intensity") or spec.default_fx_intensity
    has_ref = bool((group.get("ref_image_path") or "").strip() and Path(group["ref_image_path"]).is_file())
    prompt = templates.compose_prompt(
        spec,
        group.get("preserve_notes", ""),
        group.get("extra_prompt", ""),
        fx_intensity=fx_intensity,
        has_ref_image=has_ref,
    )
    target_items = set(body.item_ids) if body.item_ids else None
    enqueued: List[str] = []
    for item in group["items"]:
        if target_items is not None and item["id"] not in target_items:
            continue
        base_idx = len(item.get("jobs", []))
        shared_seed = random.randint(1, 2_000_000_000)
        for offset, prov_name in enumerate(body.providers, start=1):
            job = db.create_job(
                order_id=order_id,
                group_id=group["id"],
                item_id=item["id"],
                variant_index=base_idx + offset,
                template_id=spec.id,
                provider=prov_name,
                model="",
                prompt_used=prompt,
                seed=shared_seed,
                quality_override=body.quality or "",
            )
            await worker.enqueue(job["id"])
            enqueued.append(job["id"])
    db.refresh_order_status(order_id)
    return {"enqueued": len(enqueued), "job_ids": enqueued}


@app.post("/api/jobs/{job_id}/upgrade")
async def upgrade_job_to_hero(job_id: str) -> dict:
    """初稿 → 高定精修升级：用相同构图/seed 升级 high 档 + 电影强化，省掉大量高价试错."""
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job["group_id"].startswith("arc_"):
        raise HTTPException(409, "归档件请从原配方返修")
    group = db.get_group(job["group_id"])
    item = db.get_item(job["item_id"])
    spec = templates.get(job["template_id"])
    if not group or not item or not spec:
        raise HTTPException(status_code=400, detail="关联数据不完整")
    has_ref = bool((group.get("ref_image_path") or "").strip() and Path(group["ref_image_path"]).is_file())
    hero_prompt = templates.compose_prompt(
        spec,
        group.get("preserve_notes", ""),
        group.get("extra_prompt", ""),
        fx_intensity="电影强化",
        has_ref_image=has_ref,
    )
    existing = [j for j in db.list_jobs_for_order(job["order_id"]) if j["item_id"] == item["id"]]
    hero = db.create_job(
        order_id=job["order_id"],
        group_id=job["group_id"],
        item_id=item["id"],
        variant_index=len(existing) + 1,
        template_id=spec.id,
        provider=job["provider"],
        model="",
        prompt_used=hero_prompt,
        seed=int(job["seed"] or random.randint(1, 2_000_000_000)),
        is_hero=1,
        quality_override="high",
        fx_override="电影强化",
    )
    await worker.enqueue(hero["id"])
    db.refresh_order_status(job["order_id"])
    return {"job": hero}


@app.get("/api/orders/{order_id}/xhs-kit")
async def get_order_xhs_kit(order_id: str) -> dict:
    order = db.get_order_detail(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    seen: List[str] = []
    used = []
    sample_job_id = ""
    for g in order["groups"]:
        if g["template_id"] not in seen:
            seen.append(g["template_id"])
            sp = templates.get(g["template_id"])
            if sp:
                used.append(sp)
        for it in g["items"]:
            for jb in it["jobs"]:
                if jb["status"] == "succeeded" and (not sample_job_id or jb["review_status"] == "approved"):
                    sample_job_id = jb["id"]
    kit = generate_xhs_content_kit(order, used)
    kit["sample_cover_url"] = f"/api/media/job/{sample_job_id}/xhs_cover" if sample_job_id else ""
    return kit


# ---------------- Media & Exports ----------------
@app.get("/api/media/item/{item_id}")
async def media_item(item_id: str) -> FileResponse:
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="原图不存在")
    return FileResponse(_verify_inside_data(Path(item["original_path"])))


@app.get("/api/media/job/{job_id}/{kind}")
async def media_job(job_id: str, kind: str) -> FileResponse:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    if kind == "xhs_cover":
        item = db.get_item(job["item_id"])
        spec = templates.get(job["template_id"])
        if not item or not job.get("output_path"):
            raise HTTPException(status_code=404, detail="成片未生成")
        cover_path = config.data_dir / "compares" / f"xhs_{job_id}.jpg"
        headline = spec.viral_hook if (spec and spec.viral_hook) else (spec.name if spec else "前后对比")
        create_xhs_cover(Path(item["original_path"]), Path(job["output_path"]), cover_path, headline, spec.code if spec else "")
        return FileResponse(_verify_inside_data(cover_path))
    col = {"output": "output_path", "preview": "preview_path", "compare": "compare_path"}.get(kind)
    if not col or not job.get(col):
        raise HTTPException(status_code=404, detail="媒体文件未生成")
    return FileResponse(_verify_inside_data(Path(job[col])))


@app.post("/api/orders/{order_id}/export")
async def export_order(order_id: str, body: ExportRequest) -> FileResponse:
    try:
        zip_path = build_order_export_zip(
            order_id=order_id,
            mode=body.mode,
            watermark_text=body.watermark_text,
            include_manifest=body.include_manifest if body.include_manifest is not None else body.mode == "full_bundle",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return FileResponse(zip_path, filename=zip_path.name, media_type="application/zip")

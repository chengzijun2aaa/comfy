from __future__ import annotations

import secrets
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import WEB_DIR, config
from .database import db, now_iso
from .exporter import _safe_segment
from .templates import templates

router = APIRouter()


def release_selection(token, order_id):
    with db.connect() as conn:
        conn.execute("DELETE FROM delivery_allow WHERE token=?", (token,))
        count = conn.execute("""INSERT INTO delivery_allow SELECT ?,id FROM jobs
            WHERE order_id=? AND status='succeeded' AND review_status='approved'
            AND client_choice='selected'""", (token, order_id)).rowcount
        if not count:
            raise HTTPException(409, "请先审核通过作品并让客户选定，再解锁净片")


def allowed(share):
    if not share["unlocked"]:
        return set()
    with db.connect() as conn:
        return {r[0] for r in conn.execute("SELECT job_id FROM delivery_allow WHERE token=?", (share["token"],))}


class ShareCreateRequest(BaseModel):
    label: str = Field(default="客户选片链接", max_length=120)
    watermark_text: str = Field(default="", max_length=80)
    expire_days: int = Field(default=7, ge=1, le=90)
    unlocked: bool = False


class ShareUpdateRequest(BaseModel):
    label: Optional[str] = Field(default=None, max_length=120)
    watermark_text: Optional[str] = Field(default=None, max_length=80)
    unlocked: Optional[bool] = None
    extend_days: Optional[int] = Field(default=None, ge=1, le=90)


class ClientSelectItem(BaseModel):
    job_id: str
    choice: str = Field(..., pattern=r"^(|selected|revision)$")
    note: str = Field(default="", max_length=400)


class ClientConfirmRequest(BaseModel):
    client_note: str = Field(default="", max_length=800)


def _check_share_active(token: str) -> Dict[str, Any]:
    share = db.get_share_link(token)
    if not share:
        raise HTTPException(status_code=404, detail="选片链接不存在或已被撤销")
    exp_raw = (share.get("expires_at") or "").strip()
    if exp_raw:
        try:
            exp_dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
            if exp_dt < datetime.now(timezone.utc):
                raise HTTPException(status_code=410, detail="该选片链接已过期，请联系修图师重新发送")
        except ValueError:
            pass
    return share


# ---------------- Operator endpoints (auth-protected) ----------------
def preview_ready(job):
    return job["status"]=="succeeded" and Path(job.get("preview_path") or "").is_file()


@router.get("/api/orders/{order_id}/proof-sheet")
def proof_sheet(order_id: str):
    return [{"id":j["id"],"status":j["review_status"],"variant":j["variant_index"],
             "ready":preview_ready(j),"updated":j["updated_at"]}
            for j in db.list_jobs_for_order(order_id) if j["status"]=="succeeded"]


@router.post("/api/orders/{order_id}/publish-proofs")
def publish_proofs(order_id: str, versions: dict[str,str]):
    if not versions:
        raise HTTPException(422,"请勾选待审核样片")
    with db.connect() as conn:
        for key,stamp in versions.items():
            row=conn.execute("""UPDATE jobs SET review_status='approved',updated_at=?
                WHERE id=? AND order_id=? AND review_status='pending' AND status='succeeded'
                AND updated_at=? RETURNING *""",(now_iso(),key,order_id,stamp)).fetchone()
            if not row or not preview_ready(dict(row)):
                raise HTTPException(409,"作品已变化或预览缺失，请刷新后重新审核")
    return {"approved":len(versions)}


@router.post("/api/orders/{order_id}/share")
def create_share(order_id: str, body: ShareCreateRequest) -> Dict[str, Any]:
    order = db.get_order_summary(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if body.unlocked:
        raise HTTPException(409, "请先创建水印选片链接")
    if not any(j["status"]=="approved" and j["ready"] for j in proof_sheet(order_id)):
        raise HTTPException(409,"暂无可分享样片，请先审核通过至少一张有效预览")
    token = secrets.token_urlsafe(18)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=body.expire_days)).isoformat(timespec="seconds")
    settings = db.get_effective_settings()
    wm = body.watermark_text.strip() or settings.get("watermark_text") or config.default_watermark_text
    share = db.create_share_link(
        token=token,
        order_id=order_id,
        label=body.label.strip() or "客户选片链接",
        watermark_text=wm,
        unlocked=1 if body.unlocked else 0,
        expires_at=expires_at,
    )
    return {"share": share, "url_path": f"/share/{token}"}


@router.get("/api/orders/{order_id}/shares")
def list_shares(order_id: str) -> Dict[str, Any]:
    if not db.get_order_summary(order_id):
        raise HTTPException(status_code=404, detail="订单不存在")
    items = db.list_share_links_for_order(order_id)
    for it in items:
        it["url_path"] = f"/share/{it['token']}"
    return {"items": items}


@router.patch("/api/shares/{token}")
def update_share(token: str, body: ShareUpdateRequest) -> Dict[str, Any]:
    existing = db.get_share_link(token)
    if not existing:
        raise HTTPException(status_code=404, detail="链接不存在")
    updates: Dict[str, Any] = {}
    if body.label is not None:
        updates["label"] = body.label.strip()
    if body.watermark_text is not None:
        updates["watermark_text"] = body.watermark_text.strip()
    if body.unlocked is not None:
        if body.unlocked:
            release_selection(token, existing["order_id"])
        updates["unlocked"] = 1 if body.unlocked else 0
    if body.extend_days is not None:
        updates["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=body.extend_days)).isoformat(timespec="seconds")
    updated = db.update_share_link(token, updates)
    assert updated is not None
    updated["url_path"] = f"/share/{token}"
    return {"share": updated}


@router.delete("/api/shares/{token}")
def delete_share(token: str) -> Dict[str, Any]:
    if not db.delete_share_link(token):
        raise HTTPException(status_code=404, detail="链接不存在")
    return {"deleted": True}


# ---------------- Public client-facing endpoints (token-gated) ----------------
@router.get("/share/{token}")
def share_page(token: str) -> FileResponse:
    _check_share_active(token)
    return FileResponse(WEB_DIR / "share.html")


@router.get("/api/share/{token}")
def share_detail(token: str) -> Dict[str, Any]:
    share = _check_share_active(token)
    order = db.get_order_detail(share["order_id"])
    if not order:
        raise HTTPException(status_code=404, detail="关联订单不存在")
    unlocked = bool(share.get("unlocked"))

    released = allowed(share)
    groups_out: List[Dict[str, Any]] = []
    for g in order["groups"]:
        tpl = templates.get(g["template_id"])
        items_out: List[Dict[str, Any]] = []
        for it in g["items"]:
            jobs_out = []
            for jb in it["jobs"]:
                if not preview_ready(jb) or jb["review_status"] != "approved":
                    continue
                jobs_out.append(
                    {
                        "id": jb["id"],
                        "variant_index": jb["variant_index"],
                        "review_status": jb["review_status"],
                        "client_choice": jb.get("client_choice") or "",
                        "client_note": jb.get("client_note") or "",
                        "preview_url": f"/api/share/{token}/media/{jb['id']}/preview",
                        "output_url": f"/api/share/{token}/media/{jb['id']}/output" if jb["id"] in released else "",
                    }
                )
            if jobs_out:
                items_out.append(
                    {
                        "id": it["id"],
                        "filename": it["original_filename"],
                        "jobs": jobs_out,
                    }
                )
        if items_out:
            groups_out.append(
                {
                    "id": g["id"],
                    "name": g["name"],
                    "style_name": tpl.name if tpl else g["name"],
                    "items": items_out,
                }
            )

    return {
        "order_name": order["name"],
        "customer": order.get("customer") or "",
        "label": share["label"],
        "watermark_text": share["watermark_text"],
        "unlocked": unlocked,
        "expires_at": share["expires_at"],
        "confirmed_at": share.get("confirmed_at") or "",
        "client_note": share.get("client_note") or "",
        "groups": groups_out,
        "download_url": f"/api/share/{token}/download" if unlocked else "",
    }


@router.get("/api/share/{token}/media/{job_id}/{kind}")
def share_media(token: str, job_id: str, kind: str) -> FileResponse:
    share = _check_share_active(token)
    job = db.get_job(job_id)
    if not job or job["order_id"] != share["order_id"] or job["status"] != "succeeded" or job["review_status"] != "approved":
        raise HTTPException(status_code=404, detail="图片不存在")
    if kind == "output":
        if job_id not in allowed(share):
            raise HTTPException(status_code=403, detail="原图尚未解锁，请确认并联系修图师解锁")
        target = Path(job.get("output_path") or "")
    elif kind == "preview":
        target = Path(job.get("preview_path") or "")
    elif kind in ("compare", "original"):
        raise HTTPException(403, "底片仅供工作室查看")
    else:
        raise HTTPException(status_code=400, detail="不支持的图片类型")
    resolved = target.resolve()
    try:
        resolved.relative_to(config.data_dir.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="非法路径")
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="图片文件缺失")
    return FileResponse(resolved)


@router.post("/api/share/{token}/select")
def share_select(token: str, body: ClientSelectItem) -> Dict[str, Any]:
    share = _check_share_active(token)
    job = db.get_job(body.job_id)
    if not job or job["order_id"] != share["order_id"] or job["status"] != "succeeded" or job["review_status"] != "approved":
        raise HTTPException(status_code=404, detail="图片不存在")
    if share["unlocked"]:
        raise HTTPException(409, "已解锁，请联系工作室重新选片")
    updated = db.update_job(body.job_id, client_choice=body.choice, client_note=body.note.strip())
    assert updated is not None
    return {"ok": True, "job_id": updated["id"], "client_choice": updated.get("client_choice", ""), "client_note": updated.get("client_note", "")}


@router.post("/api/share/{token}/confirm")
def share_confirm(token: str, body: ClientConfirmRequest) -> Dict[str, Any]:
    _check_share_active(token)
    updated = db.update_share_link(token, {"confirmed_at": now_iso(), "client_note": body.client_note.strip()})
    assert updated is not None
    return {"ok": True, "confirmed_at": updated["confirmed_at"]}


@router.get("/api/share/{token}/download")
def share_download(token: str) -> FileResponse:
    share = _check_share_active(token)
    if not share.get("unlocked"):
        raise HTTPException(status_code=403, detail="原图尚未解锁，确认尾款后即可下载高清无水印成片")
    order = db.get_order_detail(share["order_id"])
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    released = allowed(share)
    all_jobs = []
    for g in order["groups"]:
        for it in g["items"]:
            for jb in it["jobs"]:
                if jb["id"] in released and jb["review_status"] == "approved" and jb["status"] == "succeeded" and jb.get("output_path") and Path(jb["output_path"]).is_file():
                    all_jobs.append((g, it, jb))
    chosen = all_jobs
    if not chosen:
        raise HTTPException(status_code=404, detail="暂无可下载成片")

    safe_order = _safe_segment(order["name"], order["id"])
    zip_path = config.data_dir / "exports" / f"delivery_{safe_order}_{uuid.uuid4().hex[:8]}.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    used_names = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for g, it, jb in chosen:
            folder = _safe_segment(g["name"], g["id"])
            stem = _safe_segment(Path(it["original_filename"]).stem, it["id"])
            name = f"{folder}/{stem}_v{jb['variant_index']}.png"
            if name in used_names:
                name = f"{folder}/{stem}_{jb['id'][-6:]}.png"
            used_names.add(name)
            zf.write(Path(jb["output_path"]), name)
    return FileResponse(zip_path, filename=f"{safe_order}_高清原图.zip", media_type="application/zip")

from __future__ import annotations

import csv
import uuid
import io
import json
import re
import zipfile
from pathlib import Path

from .config import config
from .database import db
from .postprocess import create_watermarked_preview, create_xhs_cover
from .templates import templates
from .xhs_copy import generate_xhs_content_kit


def _safe_segment(name: str, fallback: str = "item") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip()).strip("._")
    return cleaned[:48] or fallback


def build_order_export_zip(order_id: str, mode: str, watermark_text: str | None = None, include_manifest: bool = True) -> Path:
    order = db.get_order_detail(order_id)
    if not order:
        raise ValueError("订单不存在")

    settings = db.get_effective_settings()
    wm_text = watermark_text or settings.get("watermark_text") or config.default_watermark_text
    safe_order = _safe_segment(order["name"], order_id)
    zip_path = config.data_dir / "exports" / f"{safe_order}_{mode}_{uuid.uuid4().hex[:12]}.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    manifest_rows = []
    stems = set()
    added_files = 0

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for group in order["groups"]:
            g_folder = _safe_segment(f"{group['name']}_{group['template_id']}", group["id"])
            for item in group["items"]:
                stem = _safe_segment(Path(item["original_filename"]).stem, item["id"])
                for job in item["jobs"]:
                    if job["status"] != "succeeded":
                        continue
                    if mode == "approved_clean" and job["review_status"] != "approved":
                        continue

                    suffix = f"_v{job['variant_index']}" if len(item["jobs"]) > 1 else ""
                    if (g_folder+":"+stem+suffix).casefold() in stems:
                        suffix += "_" + job["id"][-10:]
                    stems.add((g_folder+":"+stem+suffix).casefold())
                    out_file = Path(job["output_path"]) if job.get("output_path") else None
                    prev_file = Path(job["preview_path"]) if job.get("preview_path") else None
                    cmp_file = Path(job["compare_path"]) if job.get("compare_path") else None

                    if mode == "approved_clean" and (not out_file or not out_file.is_file()):
                        raise ValueError("部分已通过的成片缺失，已中止交付，请先核对原文件")
                    if mode in ("approved_clean", "all_clean", "full_bundle") and out_file and out_file.is_file():
                        target_dir = f"成片/{g_folder}" if mode == "full_bundle" else g_folder
                        zf.write(out_file, f"{target_dir}/{stem}{suffix}_成片.png")
                        added_files += 1

                    if mode in ("watermarked_preview", "full_bundle"):
                        if watermark_text and out_file and out_file.is_file():
                            tmp_prev = config.data_dir / "exports" / f"_tmp_{uuid.uuid4().hex}.jpg"
                            create_watermarked_preview(out_file, tmp_prev, wm_text)
                            target_dir = f"水印预览/{g_folder}" if mode == "full_bundle" else g_folder
                            zf.write(tmp_prev, f"{target_dir}/{stem}{suffix}_预览.jpg")
                            tmp_prev.unlink(missing_ok=True)
                            added_files += 1
                        elif prev_file and prev_file.is_file():
                            target_dir = f"水印预览/{g_folder}" if mode == "full_bundle" else g_folder
                            zf.write(prev_file, f"{target_dir}/{stem}{suffix}_预览.jpg")
                            added_files += 1

                    if mode in ("compare_sheets", "full_bundle", "xhs_kit") and cmp_file and cmp_file.is_file():
                        target_dir = "前后对比" if mode == "xhs_kit" else (f"前后对比/{g_folder}" if mode == "full_bundle" else g_folder)
                        zf.write(cmp_file, f"{target_dir}/{stem}{suffix}_对比.jpg")
                        added_files += 1

                    if mode == "xhs_kit" and out_file and out_file.is_file():
                        orig_file = Path(item["original_path"])
                        spec = templates.get(job["template_id"])
                        headline = spec.viral_hook if (spec and spec.viral_hook) else (spec.name if spec else order["name"])
                        tmp_cover = config.data_dir / "exports" / f"_xhs_{uuid.uuid4().hex}.jpg"
                        create_xhs_cover(orig_file, out_file, tmp_cover, headline, spec.code if spec else "")
                        zf.write(tmp_cover, f"小红书3x4封面/{stem}{suffix}_封面.jpg")
                        tmp_cover.unlink(missing_ok=True)
                        added_files += 1

                    manifest_rows.append(
                        {
                            "group": group["name"],
                            "original_filename": item["original_filename"],
                            "template_id": job["template_id"],
                            "variant": job["variant_index"],
                            "provider": job["provider"],
                            "model": job["model"],
                            "review_status": job["review_status"],
                            "cost_usd": job["cost_usd"],
                            "cost_cny": job["cost_cny"],
                            "duration_ms": job["duration_ms"],
                        }
                    )

        if mode == "xhs_kit":
            seen_ids = []
            tpls_used = []
            for r in manifest_rows:
                tid = r["template_id"]
                if tid not in seen_ids:
                    seen_ids.append(tid)
                    sp = templates.get(tid)
                    if sp:
                        tpls_used.append(sp)
            kit = generate_xhs_content_kit(order, tpls_used)
            zf.writestr("小红书发布文案.txt", kit["full_text"].encode("utf-8-sig"))

        if include_manifest:
            csv_buf = io.StringIO()
            fieldnames = [
                "group",
                "original_filename",
                "template_id",
                "variant",
                "provider",
                "model",
                "review_status",
                "cost_usd",
                "cost_cny",
                "duration_ms",
            ]
            writer = csv.DictWriter(csv_buf, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(manifest_rows)
            zf.writestr("交付清单.csv", csv_buf.getvalue().encode("utf-8-sig"))
            zf.writestr(
                "order_summary.json",
                json.dumps(
                    {
                        "order_id": order["id"],
                        "name": order["name"],
                        "customer": order["customer"],
                        "quoted_price_cny": order["quoted_price_cny"],
                        "stats": order["stats"],
                        "export_mode": mode,
                        "files_exported": added_files,
                    },
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8"),
            )

    if added_files == 0:
        zip_path.unlink(missing_ok=True)
        if mode == "approved_clean":
            raise ValueError("当前订单没有“已通过”的成片，请先审图通过或选择“导出全部成片”")
        raise ValueError("当前订单没有可导出的成片文件")

    return zip_path

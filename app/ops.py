from __future__ import annotations

import json
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

from .config import SETTING_DEFS, TEMPLATES_DIR, config
from .database import db
from .providers.custom_api import parse_custom_channels


def _dir_stats(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"files": 0, "bytes": 0, "mb": 0.0}
    files = 0
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            files += 1
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return {"files": files, "bytes": total, "mb": round(total / (1024 * 1024), 2)}


def _referenced_files() -> Set[Path]:
    refs: Set[Path] = set()
    with db.connect() as conn:
        for row in conn.execute("SELECT original_path FROM items").fetchall():
            if row["original_path"]:
                refs.add(Path(row["original_path"]).resolve())
        for row in conn.execute("SELECT ref_image_path FROM groups").fetchall():
            if row["ref_image_path"]:
                refs.add(Path(row["ref_image_path"]).resolve())
        for row in conn.execute("SELECT output_path, preview_path, compare_path FROM jobs").fetchall():
            for col in ("output_path", "preview_path", "compare_path"):
                if row[col]:
                    refs.add(Path(row[col]).resolve())
    return refs


def system_status(active_renders: int = 0) -> Dict[str, Any]:
    data_dir = config.data_dir
    folders = {}
    total_bytes = 0
    for sub in ("uploads", "outputs", "previews", "compares", "exports", "series", "template_samples"):
        st = _dir_stats(data_dir / sub)
        folders[sub] = st
        total_bytes += st["bytes"]
    db_bytes = config.db_path.stat().st_size if config.db_path.exists() else 0
    total_bytes += db_bytes

    refs = _referenced_files()
    orphan_previews = 0
    orphan_preview_bytes = 0
    for sub in ("previews", "compares"):
        p = data_dir / sub
        if not p.exists():
            continue
        for f in p.iterdir():
            if f.is_file() and f.resolve() not in refs:
                orphan_previews += 1
                orphan_preview_bytes += f.stat().st_size

    exports = folders.get("exports", {"files": 0, "bytes": 0, "mb": 0.0})
    return {
        "data_dir": str(data_dir),
        "db_mb": round(db_bytes / (1024 * 1024), 2),
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "folders": folders,
        "active_renders": active_renders,
        "cleanup_preview": {
            "export_files": exports["files"],
            "export_mb": exports["mb"],
            "orphan_cache_files": orphan_previews,
            "orphan_cache_mb": round(orphan_preview_bytes / (1024 * 1024), 2),
        },
        "stats": db.get_dashboard_stats(),
    }


def create_backup_zip() -> Path:
    """Create a consistent backup ZIP (SQLite snapshot + templates + redacted settings summary)."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = config.data_dir / "exports" / f"studio_backup_{ts}_{uuid.uuid4().hex[:6]}.zip"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        snap_path = Path(tmp) / "studio.db"
        src = sqlite3.connect(str(config.db_path))
        dst = sqlite3.connect(str(snap_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        # Redact all secret values and custom channel API keys inside the backup DB copy
        redacted_conn = sqlite3.connect(str(snap_path))
        try:
            for key, meta in SETTING_DEFS.items():
                if meta["secret"]:
                    redacted_conn.execute("DELETE FROM settings WHERE key=?", (key,))
            row = redacted_conn.execute("SELECT value FROM settings WHERE key='custom_channels_json'").fetchone()
            if row and row[0]:
                channels = parse_custom_channels({"custom_channels_json": row[0]})
                for ch in channels:
                    ch["api_key"] = ""
                redacted_conn.execute(
                    "UPDATE settings SET value=? WHERE key='custom_channels_json'",
                    (json.dumps(channels, ensure_ascii=False),),
                )
            redacted_conn.commit()
        finally:
            redacted_conn.close()

        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(snap_path, "data/studio.db")
            if TEMPLATES_DIR.exists():
                for yml in TEMPLATES_DIR.rglob("*.y*ml"):
                    if yml.is_file():
                        zf.write(yml, f"templates/{yml.relative_to(TEMPLATES_DIR).as_posix()}")
            samples_meta = config.data_dir / "template_samples" / "index.json"
            if samples_meta.is_file():
                zf.write(samples_meta, "data/template_samples/index.json")
            zf.writestr(
                "backup_info.json",
                json.dumps(
                    {
                        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "secrets_included": False,
                        "note": "本备份已自动剔除 API Key 与访问密码。恢复后请重新填写密钥。",
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
    return out_path


def run_cleanup(dry_run: bool = True, clean_exports: bool = True, clean_orphan_cache: bool = True) -> Dict[str, Any]:
    data_dir = config.data_dir
    refs = _referenced_files()
    removed: List[str] = []
    freed_bytes = 0

    if clean_exports:
        exp_dir = data_dir / "exports"
        if exp_dir.exists():
            for f in exp_dir.iterdir():
                if f.is_file() and f.suffix.lower() == ".zip":
                    sz = f.stat().st_size
                    freed_bytes += sz
                    removed.append(f"exports/{f.name}")
                    if not dry_run:
                        f.unlink(missing_ok=True)

    if clean_orphan_cache:
        for sub in ("previews", "compares"):
            d = data_dir / sub
            if not d.exists():
                continue
            for f in d.iterdir():
                if f.is_file() and f.resolve() not in refs:
                    sz = f.stat().st_size
                    freed_bytes += sz
                    removed.append(f"{sub}/{f.name}")
                    if not dry_run:
                        f.unlink(missing_ok=True)

    return {
        "dry_run": dry_run,
        "count": len(removed),
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "items": removed[:50],
    }

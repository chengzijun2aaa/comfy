from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from .config import SETTING_DEFS, config


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}_{raw}" if prefix else raw


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    customer TEXT DEFAULT '',
    quoted_price_cny REAL DEFAULT 0,
    notes TEXT DEFAULT '',
    status TEXT DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS groups (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    name TEXT NOT NULL,
    template_id TEXT NOT NULL,
    provider_override TEXT DEFAULT '',
    preserve_notes TEXT DEFAULT '',
    extra_prompt TEXT DEFAULT '',
    variants_per_image INTEGER DEFAULT 1,
    quality TEXT DEFAULT '',
    aspect_ratio TEXT DEFAULT '',
    status TEXT DEFAULT 'ready',
    created_at TEXT NOT NULL,
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS studio_runs (id TEXT PRIMARY KEY, created TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS studio_reviews (id TEXT PRIMARY KEY, verdict TEXT NOT NULL, notes TEXT NOT NULL, updated TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    original_path TEXT NOT NULL,
    width INTEGER DEFAULT 0,
    height INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY(group_id) REFERENCES groups(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    variant_index INTEGER DEFAULT 1,
    template_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT DEFAULT '',
    prompt_used TEXT DEFAULT '',
    status TEXT DEFAULT 'queued',
    review_status TEXT DEFAULT 'pending',
    progress INTEGER DEFAULT 0,
    attempts INTEGER DEFAULT 0,
    seed INTEGER DEFAULT 0,
    remote_task_id TEXT DEFAULT '',
    output_path TEXT DEFAULT '',
    preview_path TEXT DEFAULT '',
    compare_path TEXT DEFAULT '',
    cost_usd REAL DEFAULT 0,
    cost_cny REAL DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    error TEXT DEFAULT '',
    metadata_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY(group_id) REFERENCES groups(id) ON DELETE CASCADE,
    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'cos_char',
    preserve_notes TEXT DEFAULT '',
    extra_prompt TEXT DEFAULT '',
    preferred_provider TEXT DEFAULT '',
    preferred_template_id TEXT DEFAULT '',
    watermark_text TEXT DEFAULT '',
    discount_rate REAL DEFAULT 1.0,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS diagnostic_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT DEFAULT '',
    stage TEXT DEFAULT 'render',
    ok INTEGER DEFAULT 0,
    http_status INTEGER DEFAULT 0,
    error_category TEXT DEFAULT '',
    latency_ms INTEGER DEFAULT 0,
    summary TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS share_links (
    token TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    label TEXT DEFAULT '客户选片链接',
    watermark_text TEXT DEFAULT '',
    unlocked INTEGER DEFAULT 0,
    expires_at TEXT DEFAULT '',
    client_note TEXT DEFAULT '',
    confirmed_at TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_groups_order ON groups(order_id);
CREATE INDEX IF NOT EXISTS idx_items_group ON items(group_id);
CREATE INDEX IF NOT EXISTS idx_jobs_order ON jobs(order_id);
CREATE INDEX IF NOT EXISTS idx_jobs_group ON jobs(group_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS delivery_allow (
 token TEXT REFERENCES share_links(token) ON DELETE CASCADE,
 job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE,
 PRIMARY KEY(token,job_id)
);
CREATE TRIGGER IF NOT EXISTS revoke_changed AFTER UPDATE OF status,review_status ON jobs
WHEN NEW.status!='succeeded' OR NEW.review_status!='approved'
BEGIN DELETE FROM delivery_allow WHERE job_id=NEW.id; END;
CREATE INDEX IF NOT EXISTS idx_shares_order ON share_links(order_id);
"""


class Database:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        config.ensure_dirs()
        conn = sqlite3.connect(str(config.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._lock, self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Lightweight safe migrations for upgraded group fields
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(groups)").fetchall()
            }
            for col_name, col_def in (
                ("fx_intensity", "TEXT DEFAULT '标准出片'"),
                ("ref_image_path", "TEXT DEFAULT ''"),
                ("ref_image_name", "TEXT DEFAULT ''"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE groups ADD COLUMN {col_name} {col_def}")

            order_cols = {row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
            if "profile_id" not in order_cols:
                conn.execute("ALTER TABLE orders ADD COLUMN profile_id TEXT DEFAULT ''")

            job_cols = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            for col_name, col_def in (
                ("qa_score", "INTEGER DEFAULT -1"),
                ("qa_summary", "TEXT DEFAULT ''"),
                ("is_hero", "INTEGER DEFAULT 0"),
                ("image_model_override", "TEXT DEFAULT ''"),
                ("quality_override", "TEXT DEFAULT ''"),
                ("fx_override", "TEXT DEFAULT ''"),
                ("client_choice", "TEXT DEFAULT ''"),
                ("client_note", "TEXT DEFAULT ''"),
            ):
                if col_name not in job_cols:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {col_name} {col_def}")

    def get_effective_settings(self) -> Dict[str, str]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        stored = {row["key"]: row["value"] for row in rows}
        effective: Dict[str, str] = {}
        for key, meta in SETTING_DEFS.items():
            env_name = str(meta["env"])
            default_val = str(meta["default"])
            if key in stored and stored[key] != "":
                effective[key] = stored[key]
            elif os.getenv(env_name):
                effective[key] = os.getenv(env_name, "")
            else:
                effective[key] = default_val
        return effective

    def update_settings(self, values: Dict[str, str]) -> None:
        from .auth import hash_password

        with self._lock, self.connect() as conn:
            for key, val in values.items():
                if key not in SETTING_DEFS:
                    continue
                if val is None:
                    continue
                stripped = val.strip()
                # Ignore placeholder mask values echoed back from UI
                if SETTING_DEFS[key]["secret"] and "****" in stripped:
                    continue
                if key == "studio_access_password" and stripped and not stripped.startswith("pbkdf2_sha256$"):
                    stripped = hash_password(stripped)
                if key == "custom_channels_json":
                    # Preserve existing api_key when UI sends back masked secrets
                    existing_row = conn.execute("SELECT value FROM settings WHERE key='custom_channels_json'").fetchone()
                    existing_keys: Dict[str, str] = {}
                    if existing_row and existing_row["value"]:
                        try:
                            for old_ch in json.loads(existing_row["value"]):
                                if isinstance(old_ch, dict) and old_ch.get("id"):
                                    existing_keys[str(old_ch["id"])] = str(old_ch.get("api_key") or "")
                        except ValueError:
                            pass
                    try:
                        parsed = json.loads(stripped or "[]")
                        if isinstance(parsed, list):
                            for ch in parsed:
                                if isinstance(ch, dict):
                                    ck = str(ch.get("api_key") or "")
                                    if ("****" in ck or ck == "") and str(ch.get("id")) in existing_keys and ck != "__CLEAR__":
                                        ch["api_key"] = existing_keys[str(ch["id"])]
                                    elif ck == "__CLEAR__":
                                        ch["api_key"] = ""
                            stripped = json.dumps(parsed, ensure_ascii=False)
                    except ValueError:
                        continue
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, stripped),
                )

    def clear_setting(self, key: str) -> None:
        with self._lock, self.connect() as conn:
            conn.execute("DELETE FROM settings WHERE key=?", (key,))

    # ---------------- Profiles (客户 / 角色 / 品牌档案) ----------------
    def create_profile(self, data: Dict[str, Any]) -> Dict[str, Any]:
        pid = new_id("prf")
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO profiles(
                    id, name, kind, preserve_notes, extra_prompt, preferred_provider,
                    preferred_template_id, watermark_text, discount_rate, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid, data["name"], data.get("kind", "cos_char"),
                    data.get("preserve_notes", ""), data.get("extra_prompt", ""),
                    data.get("preferred_provider", ""), data.get("preferred_template_id", ""),
                    data.get("watermark_text", ""), float(data.get("discount_rate", 1.0)),
                    data.get("notes", ""), ts,
                ),
            )
            row = conn.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
            return dict(row)

    def list_profiles(self) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT * FROM profiles ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
            return dict(row) if row else None

    def update_profile(self, profile_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "name", "kind", "preserve_notes", "extra_prompt", "preferred_provider",
            "preferred_template_id", "watermark_text", "discount_rate", "notes",
        }
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.get_profile(profile_id)
        set_sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE profiles SET {set_sql} WHERE id=?", list(updates.values()) + [profile_id])
            row = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
            return dict(row) if row else None

    def delete_profile(self, profile_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
            return cur.rowcount > 0

    # ---------------- Orders ----------------
    def create_order(
        self,
        name: str,
        customer: str,
        quoted_price_cny: float,
        notes: str,
        profile_id: str = "",
    ) -> Dict[str, Any]:
        oid = new_id("ord")
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO orders(id, name, customer, profile_id, quoted_price_cny, notes, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
                (oid, name, customer, profile_id or "", quoted_price_cny, notes, ts, ts),
            )
        return self.get_order_summary(oid)  # type: ignore[return-value]

    def list_orders(self) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            orders = conn.execute("SELECT * FROM orders ORDER BY created_at DESC").fetchall()
            out: List[Dict[str, Any]] = []
            for row in orders:
                out.append(self._enrich_order(conn, dict(row)))
            return out

    def get_order_summary(self, order_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not row:
                return None
            return self._enrich_order(conn, dict(row))

    def get_order_detail(self, order_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not row:
                return None
            order = self._enrich_order(conn, dict(row))
            groups = [dict(g) for g in conn.execute("SELECT * FROM groups WHERE order_id=? ORDER BY created_at ASC", (order_id,)).fetchall()]
            items = [dict(i) for i in conn.execute("SELECT * FROM items WHERE order_id=? ORDER BY created_at ASC", (order_id,)).fetchall()]
            jobs = [self._parse_job(dict(j)) for j in conn.execute("SELECT * FROM jobs WHERE order_id=? ORDER BY created_at ASC, variant_index ASC", (order_id,)).fetchall()]

            items_by_group: Dict[str, List[Dict[str, Any]]] = {}
            jobs_by_item: Dict[str, List[Dict[str, Any]]] = {}
            for job in jobs:
                jobs_by_item.setdefault(job["item_id"], []).append(job)
            for item in items:
                item["jobs"] = jobs_by_item.get(item["id"], [])
                items_by_group.setdefault(item["group_id"], []).append(item)
            for group in groups:
                group["items"] = items_by_group.get(group["id"], [])
            order["groups"] = groups
            return order

    def delete_order(self, order_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM orders WHERE id=?", (order_id,))
            return cur.rowcount > 0

    def _enrich_order(self, conn: sqlite3.Connection, order: Dict[str, Any]) -> Dict[str, Any]:
        oid = order["id"]
        group_count = conn.execute("SELECT COUNT(*) FROM groups WHERE order_id=?", (oid,)).fetchone()[0]
        item_count = conn.execute("SELECT COUNT(*) FROM items WHERE order_id=?", (oid,)).fetchone()[0]
        job_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END) AS queued,
                SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) AS running,
                SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS succeeded,
                SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN review_status='approved' THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN review_status='rejected' THEN 1 ELSE 0 END) AS rejected,
                COALESCE(SUM(cost_usd), 0) AS cost_usd,
                COALESCE(SUM(cost_cny), 0) AS cost_cny
            FROM jobs WHERE order_id=?
            """,
            (oid,),
        ).fetchone()
        stats = {k: (job_stats[k] or 0) for k in job_stats.keys()}
        quoted = float(order.get("quoted_price_cny") or 0.0)
        cost_cny = round(float(stats["cost_cny"]), 4)
        margin_cny = round(quoted - cost_cny, 2) if quoted > 0 else 0.0
        margin_pct = round((margin_cny / quoted) * 100, 1) if quoted > 0 else 0.0
        order["group_count"] = group_count
        order["item_count"] = item_count
        order["stats"] = {
            **stats,
            "cost_usd": round(float(stats["cost_usd"]), 4),
            "cost_cny": cost_cny,
            "margin_cny": margin_cny,
            "margin_pct": margin_pct,
        }
        return order

    def refresh_order_status(self, order_id: str) -> None:
        with self._lock, self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status IN ('queued','running') THEN 1 ELSE 0 END) AS active,
                    SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS succeeded
                FROM jobs WHERE order_id=?
                """,
                (order_id,),
            ).fetchone()
            total = row["total"] or 0
            active = row["active"] or 0
            failed = row["failed"] or 0
            succeeded = row["succeeded"] or 0
            if total == 0:
                status = "draft"
            elif active > 0:
                status = "running"
            elif failed > 0 and succeeded == 0:
                status = "failed"
            elif failed > 0:
                status = "partial"
            else:
                status = "completed"
            conn.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", (status, now_iso(), order_id))

    # ---------------- Groups ----------------
    def create_group(
        self,
        order_id: str,
        name: str,
        template_id: str,
        provider_override: str = "",
        preserve_notes: str = "",
        extra_prompt: str = "",
        fx_intensity: str = "标准出片",
        variants_per_image: int = 1,
        quality: str = "",
        aspect_ratio: str = "",
    ) -> Dict[str, Any]:
        gid = new_id("grp")
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO groups(
                    id, order_id, name, template_id, provider_override, preserve_notes,
                    extra_prompt, fx_intensity, variants_per_image, quality, aspect_ratio, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?)
                """,
                (
                    gid, order_id, name, template_id, provider_override or "",
                    preserve_notes or "", extra_prompt or "", fx_intensity or "标准出片",
                    variants_per_image, quality or "", aspect_ratio or "", ts,
                ),
            )
            conn.execute("UPDATE orders SET updated_at=? WHERE id=?", (ts, order_id))
            row = conn.execute("SELECT * FROM groups WHERE id=?", (gid,)).fetchone()
            return dict(row)

    def get_group(self, group_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM groups WHERE id=?", (group_id,)).fetchone()
            return dict(row) if row else None

    def update_group(self, group_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "name", "template_id", "provider_override", "preserve_notes", "extra_prompt",
            "fx_intensity", "ref_image_path", "ref_image_name",
            "variants_per_image", "quality", "aspect_ratio",
        }
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.get_group(group_id)
        set_sql = ", ".join(f"{k}=?" for k in updates)
        params = list(updates.values()) + [group_id]
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE groups SET {set_sql} WHERE id=?", params)
            row = conn.execute("SELECT * FROM groups WHERE id=?", (group_id,)).fetchone()
            return dict(row) if row else None

    def delete_group(self, group_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM groups WHERE id=?", (group_id,))
            return cur.rowcount > 0

    # ---------------- Items ----------------
    def create_item(
        self, order_id: str, group_id: str, original_filename: str, original_path: str, width: int, height: int
    ) -> Dict[str, Any]:
        iid = new_id("itm")
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO items(id, order_id, group_id, original_filename, original_path, width, height, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (iid, order_id, group_id, original_filename, original_path, width, height, ts),
            )
            conn.execute("UPDATE orders SET updated_at=? WHERE id=?", (ts, order_id))
            row = conn.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
            return dict(row)

    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            return dict(row) if row else None

    def delete_item(self, item_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM items WHERE id=?", (item_id,))
            return cur.rowcount > 0

    # ---------------- Jobs ----------------
    def create_job(
        self,
        order_id: str,
        group_id: str,
        item_id: str,
        variant_index: int,
        template_id: str,
        provider: str,
        model: str,
        prompt_used: str,
        seed: int,
        is_hero: int = 0,
        quality_override: str = "",
        fx_override: str = "",
        image_model_override: str = "",
    ) -> Dict[str, Any]:
        jid = new_id("job")
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs(
                    id, order_id, group_id, item_id, variant_index, template_id,
                    provider, model, prompt_used, status, review_status, progress,
                    attempts, seed, is_hero, quality_override, fx_override, image_model_override, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'pending', 5, 0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    jid, order_id, group_id, item_id, variant_index, template_id,
                    provider, model, prompt_used, seed, is_hero, quality_override or "",
                    fx_override or "", image_model_override, ts, ts,
                ),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            return self._parse_job(dict(row))

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return self._parse_job(dict(row)) if row else None

    def update_job(self, job_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        if "metadata" in fields:
            fields["metadata_json"] = json.dumps(fields.pop("metadata"), ensure_ascii=False)
        fields["updated_at"] = now_iso()
        set_sql = ", ".join(f"{k}=?" for k in fields)
        params = list(fields.values()) + [job_id]
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE jobs SET {set_sql} WHERE id=?", params)
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return self._parse_job(dict(row)) if row else None

    def list_jobs_for_order(self, order_id: str) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE order_id=? ORDER BY created_at ASC, variant_index ASC",
                (order_id,),
            ).fetchall()
            return [self._parse_job(dict(r)) for r in rows]

    def list_active_jobs(self) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status IN ('queued','running') ORDER BY created_at ASC"
            ).fetchall()
            return [self._parse_job(dict(r)) for r in rows]

    def get_dashboard_stats(self) -> Dict[str, Any]:
        with self._lock, self.connect() as conn:
            orders_total = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            quoted_total = conn.execute("SELECT COALESCE(SUM(quoted_price_cny), 0) FROM orders").fetchone()[0]
            j = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END) AS queued,
                    SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) AS running,
                    SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS succeeded,
                    SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN review_status='approved' THEN 1 ELSE 0 END) AS approved,
                    COALESCE(SUM(cost_usd), 0) AS cost_usd,
                    COALESCE(SUM(cost_cny), 0) AS cost_cny
                FROM jobs
                """
            ).fetchone()
        cost_cny = round(float(j["cost_cny"] or 0), 2)
        quoted = round(float(quoted_total or 0), 2)
        return {
            "orders_total": orders_total,
            "quoted_total_cny": quoted,
            "cost_total_usd": round(float(j["cost_usd"] or 0), 4),
            "cost_total_cny": cost_cny,
            "margin_total_cny": round(quoted - cost_cny, 2),
            "jobs_total": j["total"] or 0,
            "jobs_queued": j["queued"] or 0,
            "jobs_running": j["running"] or 0,
            "jobs_succeeded": j["succeeded"] or 0,
            "jobs_failed": j["failed"] or 0,
            "jobs_approved": j["approved"] or 0,
        }

    # ---------------- Diagnostics & Analytics ----------------
    def add_diagnostic_log(
        self,
        *,
        provider: str,
        model: str = "",
        stage: str = "render",
        ok: bool = False,
        http_status: int = 0,
        error_category: str = "",
        latency_ms: int = 0,
        summary: str = "",
    ) -> Dict[str, Any]:
        ts = now_iso()
        with self._lock, self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO diagnostic_logs(ts, provider, model, stage, ok, http_status, error_category, latency_ms, summary)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, provider, model, stage, 1 if ok else 0, http_status, error_category, latency_ms, summary),
            )
            # Trim to latest 200 entries to prevent unbounded growth
            conn.execute(
                "DELETE FROM diagnostic_logs WHERE id NOT IN (SELECT id FROM diagnostic_logs ORDER BY id DESC LIMIT 200)"
            )
            row = conn.execute("SELECT * FROM diagnostic_logs WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def list_diagnostic_logs(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM diagnostic_logs ORDER BY id DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["ok"] = bool(d["ok"])
                out.append(d)
            return out

    def get_provider_analytics(self) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    provider,
                    COUNT(*) AS total,
                    SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS succeeded,
                    SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN status='canceled' THEN 1 ELSE 0 END) AS canceled,
                    COALESCE(AVG(CASE WHEN status='succeeded' AND duration_ms > 0 THEN duration_ms END), 0) AS avg_ms,
                    COALESCE(AVG(CASE WHEN status='succeeded' THEN cost_cny END), 0) AS avg_cost_cny,
                    COALESCE(SUM(cost_cny), 0) AS total_cost_cny
                FROM jobs
                GROUP BY provider
                ORDER BY total DESC
                """
            ).fetchall()
            out = []
            for r in rows:
                total = int(r["total"] or 0)
                succ = int(r["succeeded"] or 0)
                fail = int(r["failed"] or 0)
                denom = max(1, succ + fail)
                out.append(
                    {
                        "provider": r["provider"],
                        "total": total,
                        "succeeded": succ,
                        "failed": fail,
                        "canceled": int(r["canceled"] or 0),
                        "success_rate_pct": round(100.0 * succ / denom, 1) if (succ + fail) else 0.0,
                        "avg_ms": int(round(float(r["avg_ms"] or 0))),
                        "avg_cost_cny": round(float(r["avg_cost_cny"] or 0), 3),
                        "total_cost_cny": round(float(r["total_cost_cny"] or 0), 2),
                    }
                )
            return out

    # ---------------- Share Links (Client Self-Service H5) ----------------
    def create_share_link(
        self,
        *,
        token: str,
        order_id: str,
        label: str,
        watermark_text: str,
        unlocked: int,
        expires_at: str,
    ) -> Dict[str, Any]:
        ts = now_iso()
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO share_links(token, order_id, label, watermark_text, unlocked, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (token, order_id, label, watermark_text, unlocked, expires_at, ts),
            )
            row = conn.execute("SELECT * FROM share_links WHERE token=?", (token,)).fetchone()
            d = dict(row)
            d["unlocked"] = bool(d["unlocked"])
            return d

    def get_share_link(self, token: str) -> Optional[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM share_links WHERE token=?", (token,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["unlocked"] = bool(d["unlocked"])
            return d

    def list_share_links_for_order(self, order_id: str) -> List[Dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM share_links WHERE order_id=? ORDER BY created_at DESC",
                (order_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["unlocked"] = bool(d["unlocked"])
                out.append(d)
            return out

    def update_share_link(self, token: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {"label", "watermark_text", "unlocked", "expires_at", "client_note", "confirmed_at"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.get_share_link(token)
        set_sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE share_links SET {set_sql} WHERE token=?", list(updates.values()) + [token])
        return self.get_share_link(token)

    def delete_share_link(self, token: str) -> bool:
        with self._lock, self.connect() as conn:
            cur = conn.execute("DELETE FROM share_links WHERE token=?", (token,))
            return cur.rowcount > 0

    @staticmethod
    def _parse_job(row: Dict[str, Any]) -> Dict[str, Any]:
        raw_meta = row.pop("metadata_json", "{}") or "{}"
        try:
            row["metadata"] = json.loads(raw_meta)
        except json.JSONDecodeError:
            row["metadata"] = {}
        return row


db = Database()

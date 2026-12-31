from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

_TMP_DIR = Path(tempfile.mkdtemp(prefix="ai_retouch_upgrade_"))
os.environ["STUDIO_DATA_DIR"] = str(_TMP_DIR)
os.environ["STUDIO_DEFAULT_PROVIDER"] = "mock"

from app.config import config  # noqa: E402
from app.database import db  # noqa: E402
from app.main import app  # noqa: E402
from app.providers import ProviderError, ProviderRequest, ProviderResult, get_provider  # noqa: E402
from app.qa import run_qa_check  # noqa: E402
from app.templates import FEATURED_CODES, templates  # noqa: E402
from app.xhs_copy import generate_xhs_content_kit  # noqa: E402


def _png_bytes(color=(110, 140, 190), size=(96, 96)) -> bytes:
    im = Image.new("RGB", size, color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class FakeAsyncClient:
    def __init__(self, handler, recorded, **_kwargs) -> None:
        self._handler = handler
        self._recorded = recorded

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def post(self, url, **kwargs):
        self._recorded.append(("POST", url, kwargs))
        resp = self._handler("POST", url, kwargs)
        resp.request = httpx.Request("POST", url)
        return resp

    async def get(self, url, **kwargs):
        self._recorded.append(("GET", url, kwargs))
        resp = self._handler("GET", url, kwargs)
        resp.request = httpx.Request("GET", url)
        return resp


class DeliveryUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        config.data_dir = _TMP_DIR.resolve()
        config.ensure_dirs()
        db.init_db()
        cls.tmp_files = _TMP_DIR / "_fixture"
        cls.tmp_files.mkdir(parents=True, exist_ok=True)
        cls.orig = cls.tmp_files / "orig.png"
        cls.ref = cls.tmp_files / "ref.png"
        cls.mask = cls.tmp_files / "mask.png"
        cls.sample_png = _png_bytes()
        cls.orig.write_bytes(cls.sample_png)
        cls.ref.write_bytes(_png_bytes((200, 90, 90)))
        Image.new("L", (96, 96), 255).save(cls.mask)
        cls.tpl = templates.get("studio_01_white_cyclorama")
        assert cls.tpl is not None
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        shutil.rmtree(_TMP_DIR, ignore_errors=True)

    def _run_http(self, provider_id: str, settings: dict, handler, **opts):
        recorded = []

        def factory(**kwargs):
            return FakeAsyncClient(handler, recorded, **kwargs)

        req = ProviderRequest(
            input_path=self.orig,
            prompt="natural studio retouch",
            template=self.tpl,
            quality=opts.pop("quality", "high"),
            aspect_ratio=opts.pop("aspect_ratio", "3:4"),
            seed=42,
            settings=settings,
            extra_image_paths=opts.pop("extra_image_paths", [self.ref]),
            **opts,
        )
        with patch("httpx.AsyncClient", side_effect=factory):
            res = asyncio.run(get_provider(provider_id).run(req))
        return res, recorded

    def test_01_gemini_provider_contract_and_safety_error(self) -> None:
        b64 = base64.b64encode(self.sample_png).decode("ascii")

        def ok_handler(method, url, kwargs):
            self.assertEqual(method, "POST")
            self.assertIn("models/gemini-3.1-flash-image:generateContent", url)
            self.assertEqual(kwargs["headers"]["x-goog-api-key"], "gm-secret")
            body = kwargs["json"]
            self.assertEqual(body["generationConfig"]["imageConfig"]["aspectRatio"], "3:4")
            self.assertEqual(body["generationConfig"]["imageConfig"]["imageSize"], "2K")
            # orig + ref + mask-note + mask + prompt = 5 parts
            self.assertEqual(len(body["contents"][0]["parts"]), 5)
            return httpx.Response(
                200,
                json={"responseId": "gm_1", "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": b64}}]}}]},
            )

        res, _ = self._run_http("gemini", {"gemini_api_key": "gm-secret"}, ok_handler, mask_path=self.mask)
        self.assertEqual(res.remote_task_id, "gm_1")
        self.assertEqual(res.ext, ".png")

        def safety_handler(_m, _u, _k):
            return httpx.Response(200, json={"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": []}}]})

        with self.assertRaises(ProviderError) as ctx:
            self._run_http("gemini", {"gemini_api_key": "gm-secret"}, safety_handler)
        self.assertIn("安全策略", str(ctx.exception))

    def test_02_qwen_wan_sync_and_async_contract(self) -> None:
        poll_n = {"n": 0}

        def async_handler(method, url, kwargs):
            if method == "POST":
                self.assertIn("multimodal-generation/generation", url)
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ds-key")
                self.assertEqual(kwargs["json"]["parameters"]["size"], "1152*1536")
                return httpx.Response(200, json={"output": {"task_id": "ds_t1"}})
            if url.endswith("/tasks/ds_t1"):
                poll_n["n"] += 1
                if poll_n["n"] == 1:
                    return httpx.Response(200, json={"output": {"task_status": "RUNNING"}})
                return httpx.Response(200, json={"output": {"task_status": "SUCCEEDED", "results": [{"url": "https://cdn.ds/out.png"}]}})
            return httpx.Response(200, content=self.sample_png)

        with patch("asyncio.sleep", return_value=None):
            res, _ = self._run_http("qwen_wan", {"dashscope_api_key": "ds-key"}, async_handler)
        self.assertEqual(res.remote_task_id, "ds_t1")
        self.assertEqual(poll_n["n"], 2)

    def test_03_seedream_defaults_4k_and_flux_params(self) -> None:
        def sr_handler(_m, _u, kwargs):
            if _m == "POST":
                self.assertEqual(kwargs["json"]["model"], "doubao-seedream-5-5-261028")
                self.assertEqual(kwargs["json"]["size"], "2688x3584")
                self.assertEqual(kwargs["json"]["seed"], 42)
                return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(self.sample_png).decode()}]})
            return httpx.Response(200, content=self.sample_png)

        self._run_http("seedream", {"ark_api_key": "ak", "seedream_resolution": "4k"}, sr_handler)

        def sr_bp_handler(_m, _u, kwargs):
            self.assertEqual(kwargs["json"]["model"], "dola-seedream-5-5-261028")
            return httpx.Response(200, json={"created": 2, "data": [{"b64_json": base64.b64encode(self.sample_png).decode()}]})

        self._run_http("seedream", {"ark_api_key": "ak", "ark_base_url": "https://ark.ap-southeast.bytepluses.com/api/v3"}, sr_bp_handler)

        def fl_handler(method, url, kwargs):
            if method == "POST":
                body = kwargs["json"]
                self.assertEqual(body["aspect_ratio"], "3:4")
                self.assertEqual(body["resolution"], "2k")
                self.assertEqual(body["safety_tolerance"], 3)
                self.assertTrue(body["mask_url"].startswith("data:image/"))
                return httpx.Response(200, json={"request_id": "fl1", "status_url": "https://q/s", "response_url": "https://q/r"})
            if url == "https://q/s":
                return httpx.Response(200, json={"status": "COMPLETED"})
            if url == "https://q/r":
                return httpx.Response(200, json={"images": [{"url": "https://cdn/f.png"}]})
            return httpx.Response(200, content=self.sample_png)

        with patch("asyncio.sleep", return_value=None):
            self._run_http("flux_fal", {"fal_key": "fk", "fal_safety_tolerance": "3"}, fl_handler, mask_path=self.mask)

    def test_04_custom_channels_crud_mask_and_chat_protocol(self) -> None:
        r = self.client.post(
            "/api/custom-channels",
            json={
                "id": "relay_test",
                "name": "测试聚合通道",
                "protocol": "openai_chat_image",
                "base_url": "https://relay.example.com/v1",
                "api_key": "sk-super-secret-value-1234",
                "model": "nano-banana-3",
                "flat_cost_cny": 0.12,
                "enabled": True,
            },
        )
        self.assertEqual(r.status_code, 200)
        ch = next(x for x in r.json()["items"] if x["id"] == "relay_test")
        self.assertNotIn("super-secret", ch["api_key"])
        self.assertIn("****", ch["api_key"])

        # Updating with masked value preserves real key
        r2 = self.client.post(
            "/api/custom-channels",
            json={
                "id": "relay_test",
                "name": "测试聚合通道-更新",
                "protocol": "openai_chat_image",
                "base_url": "https://relay.example.com/v1",
                "api_key": ch["api_key"],
                "model": "nano-banana-3",
                "flat_cost_cny": 0.15,
                "enabled": True,
            },
        )
        self.assertEqual(r2.status_code, 200)
        eff = db.get_effective_settings()
        raw_channels = json.loads(eff["custom_channels_json"])
        saved = next(x for x in raw_channels if x["id"] == "relay_test")
        self.assertEqual(saved["api_key"], "sk-super-secret-value-1234")

        # Chat image response parsing
        b64 = base64.b64encode(self.sample_png).decode("ascii")

        def chat_handler(_m, url, kwargs):
            self.assertTrue(url.endswith("/chat/completions"))
            self.assertIn("sk-super-secret-value-1234", kwargs["headers"]["Authorization"])
            return httpx.Response(
                200,
                json={"id": "chat_1", "choices": [{"message": {"content": f"![out](data:image/png;base64,{b64})"}}]},
            )

        res, _ = self._run_http("custom:relay_test", eff, chat_handler, extra_image_paths=[])
        self.assertEqual(res.remote_task_id, "chat_1")
        self.assertEqual(res.metadata["channel_id"], "relay_test")

        # Connectivity probe endpoint + analytics
        def probe_handler(_m, url, _k):
            self.assertTrue(url.endswith("/models"))
            return httpx.Response(200, json={"data": [{"id": "nano-banana-3"}]})

        with patch("httpx.AsyncClient", side_effect=lambda **kw: FakeAsyncClient(probe_handler, [], **kw)):
            pr = self.client.post("/api/custom-channels/relay_test/test")
        self.assertEqual(pr.status_code, 200)
        self.assertTrue(pr.json()["ok"])
        self.assertIn("nano-banana-3", pr.json()["message"])

        diag = self.client.get("/api/diagnostics").json()
        self.assertTrue(any(l["provider"] == "custom:relay_test" for l in diag["logs"]))
        self.client.delete("/api/custom-channels/relay_test")

    def test_05_templates_curated_pricing_taxonomy_and_sample_bind(self) -> None:
        self.assertEqual(len(FEATURED_CODES), 32)
        all_t = templates.list_all()
        self.assertEqual(len(all_t), 180)
        # All 180 templates have viral_hook & NO easy_* template left at ¥39 default
        for t in all_t:
            self.assertTrue(t.viral_hook.strip(), f"Missing viral_hook on {t.id}")
            if t.subcategory.startswith("easy_"):
                self.assertLessEqual(t.suggested_price_cny, 15.0, f"Easy template overpriced: {t.id}={t.suggested_price_cny}")

        # Macro tree separates pets from portraits
        res = self.client.get("/api/templates?macro=pet").json()
        self.assertEqual(len(res["items"]), 6)
        self.assertTrue(all(x["code"].startswith("U") for x in res["items"]))

        # Menu text concise by default
        feat_menu = self.client.get("/api/templates/menu-text?scope=featured").json()["text"]
        full_menu = self.client.get("/api/templates/menu-text?scope=all").json()["text"]
        self.assertIn("精选 32 款", feat_menu)
        self.assertGreater(len(full_menu), len(feat_menu) * 2)

        # xhs_copy no longer hardcodes 52
        kit = generate_xhs_content_kit({"id": "o1", "name": "test"}, [self.tpl])
        self.assertNotIn("52 套", kit["body"])
        self.assertIn("180", kit["body"])

        # Bind real template sample from series upload
        up = self.client.post("/api/series/upload", files={"file": ("s.png", self.sample_png)}).json()["id"]
        b = self.client.post("/api/templates/studio_01_white_cyclorama/sample", json={"source_type": "series", "source_id": up})
        self.assertEqual(b.status_code, 200)
        self.assertEqual(self.client.get("/api/templates/studio_01_white_cyclorama/sample").status_code, 200)
        qcat = self.client.get("/api/quick/catalog").json()
        s01 = next(x for x in qcat["items"] if x["code"] == "S01")
        self.assertEqual(s01["sample_url"], "/api/templates/studio_01_white_cyclorama/sample")
        self.client.delete("/api/templates/studio_01_white_cyclorama/sample")

    def test_06_vision_qa_fallback_reason_reported(self) -> None:
        qa_res = asyncio.run(
            run_qa_check(self.orig, self.orig, "保留五官", {"enable_vision_qa": "true", "vision_qa_provider": "auto"})
        )
        self.assertEqual(qa_res["mode"], "local_cpu")
        self.assertTrue(qa_res.get("fallback_reason"))

    def test_07_quick_accepts_mock_gemini_and_flux(self) -> None:
        src = self.client.post("/api/series/upload", files={"file": ("p.png", self.sample_png)}).json()["id"]
        # Mock runs with zero API keys
        r = self.client.post("/api/quick/run", json={"template_id": "studio_01_white_cyclorama", "source": src, "engine": "mock"})
        self.assertEqual(r.status_code, 200, r.text)
        # Catalog exposes full engine list including gemini, flux_fal, qwen_wan, mock
        eng_ids = {e["id"] for e in self.client.get("/api/quick/catalog").json()["engines"]}
        for expected in ("mock", "openai_gpt", "gemini", "flux_fal", "seedream", "qwen_wan"):
            self.assertIn(expected, eng_ids)

    def test_08_client_share_h5_lock_unlock_and_cancel(self) -> None:
        oid = self.client.post("/api/orders", json={"name": "选片H5测试单", "customer": "小林"}).json()["order"]["id"]
        gid = self.client.post(f"/api/orders/{oid}/groups", json={"name": "白棚组", "template_id": "studio_01_white_cyclorama"}).json()["group"]["id"]
        self.client.post(f"/api/groups/{gid}/items", files={"files": ("a.png", self.sample_png, "image/png")})
        self.client.post(f"/api/orders/{oid}/run", json={"provider_override": "mock"})
        import time
        job = None
        for _ in range(40):
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            jobs = detail["groups"][0]["items"][0]["jobs"]
            if jobs and jobs[0]["status"] == "succeeded":
                job = jobs[0]
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)

        root=f"/api/orders/{oid}"
        self.assertEqual(self.client.post(root+"/share",json={}).status_code,409)
        sheet=self.client.get(root+"/proof-sheet").json()
        row=next(r for r in sheet if r["id"]==job["id"])
        self.assertTrue(row["ready"])
        self.assertEqual(self.client.post(root+"/publish-proofs",json={job["id"]:"stale"}).status_code,409)
        self.assertEqual(self.client.post(root+"/publish-proofs",json={job["id"]:row["updated"]}).status_code,200)
        # Create share link (locked)
        sh = self.client.post(f"/api/orders/{oid}/share", json={"label": "初稿选片", "expire_days": 7}).json()
        token = sh["share"]["token"]
        self.assertEqual(self.client.get(f"/share/{token}").status_code, 200)
        pub = self.client.get(f"/api/share/{token}").json()
        self.assertFalse(pub["unlocked"])
        self.assertEqual(self.client.patch(f"/api/shares/{token}", json={"unlocked":True}).status_code,409)
        self.assertEqual(self.client.get(f"/api/share/{token}/media/{job['id']}/original").status_code,403)
        self.assertEqual(pub["groups"][0]["items"][0]["jobs"][0]["output_url"], "")

        # Preview allowed, clean output & download strictly 403 while locked
        self.assertEqual(self.client.get(f"/api/share/{token}/media/{job['id']}/preview").status_code, 200)
        self.assertEqual(self.client.get(f"/api/share/{token}/media/{job['id']}/output").status_code, 403)
        self.assertEqual(self.client.get(f"/api/share/{token}/download").status_code, 403)

        # Client selects & confirms
        self.assertEqual(
            self.client.post(f"/api/share/{token}/select", json={"job_id": job["id"], "choice": "selected", "note": "这张肤色很好"}).status_code,
            200,
        )
        self.assertEqual(self.client.post(f"/api/share/{token}/confirm", json={"client_note": "请发原图"}).status_code, 200)

        # Operator unlocks -> clean output & ZIP download succeed!
        self.assertEqual(self.client.patch(f"/api/shares/{token}", json={"unlocked": True}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/share/{token}/media/{job['id']}/output").status_code, 200)
        dl = self.client.get(f"/api/share/{token}/download")
        self.assertEqual(dl.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            self.assertEqual(len(zf.namelist()), 1)

        # Revoke link
        self.client.patch(f"/api/jobs/{job['id']}/review", json={"review_status":"rejected"})
        self.assertFalse(self.client.get(f"/api/share/{token}").json()["groups"])
        self.assertEqual(self.client.get(f"/api/share/{token}/download").status_code,404)
        self.assertEqual(self.client.delete(f"/api/shares/{token}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/share/{token}").status_code, 404)

    def test_09_backup_redacts_secrets_and_cleanup_dry_run(self) -> None:
        self.client.put("/api/settings", json={"values": {"openai_api_key": "sk-must-not-appear-in-backup"}})
        st = self.client.get("/api/system/status").json()
        self.assertIn("total_mb", st)

        bkp = self.client.post("/api/system/backup")
        self.assertEqual(bkp.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(bkp.content)) as zf:
            self.assertIn("data/studio.db", zf.namelist())
            self.assertIn("backup_info.json", zf.namelist())
            db_tmp = _TMP_DIR / "bkp_check.db"
            db_tmp.write_bytes(zf.read("data/studio.db"))
            conn = sqlite3.connect(db_tmp)
            vals = conn.execute("SELECT key, value FROM settings").fetchall()
            conn.close()
            self.assertNotIn("sk-must-not-appear-in-backup", str(vals))

        dry = self.client.post("/api/system/cleanup", json={"dry_run": True}).json()
        self.assertTrue(dry["dry_run"])
        self.assertGreaterEqual(dry["count"], 1)
        real = self.client.post("/api/system/cleanup", json={"dry_run": False}).json()
        self.assertFalse(real["dry_run"])
        self.client.delete("/api/settings/openai_api_key")

    def test_10_optional_access_password_protects_studio_not_share(self) -> None:
        # Enable password
        self.client.put("/api/settings", json={"values": {"studio_access_password": "studio-pw-99"}})
        try:
            # Stored hashed, never plaintext
            with db.connect() as conn:
                stored = conn.execute("SELECT value FROM settings WHERE key='studio_access_password'").fetchone()[0]
            self.assertTrue(stored.startswith("pbkdf2_sha256$"))
            self.assertNotIn("studio-pw-99", stored)

            # Unauthenticated API blocked, health & login open
            self.assertEqual(self.client.get("/api/orders").status_code, 401)
            self.assertEqual(self.client.get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/login").status_code, 200)

            # Wrong password rejected
            self.assertEqual(self.client.post("/api/auth/login", json={"password": "wrong"}).status_code, 401)
            # Correct password logs in
            ok = self.client.post("/api/auth/login", json={"password": "studio-pw-99"})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(self.client.get("/api/orders").status_code, 200)
            self.client.post("/api/auth/logout")
            self.assertEqual(self.client.get("/api/orders").status_code, 401)
        finally:
            db.clear_setting("studio_access_password")
        self.assertEqual(self.client.get("/api/orders").status_code, 200)

    def test_11_director_parallel_slots_and_duplicate_dedupe(self) -> None:
        src1 = self.client.post("/api/series/upload", files={"file": ("c1.png", self.sample_png)}).json()["id"]
        src2 = self.client.post("/api/series/upload", files={"file": ("c2.png", _png_bytes((90, 200, 120)))}).json()["id"]
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_run(req):
            started.set()
            await release.wait()
            return ProviderResult(self.sample_png, model="slow-mock")

        from app import director
        p1 = director.Plan(flow="portrait", mode="auto", engine="mock", source=src1, ratio="3:4")
        p2 = director.Plan(flow="portrait", mode="auto", engine="mock", source=src2, ratio="3:4")

        async def run_both():
            with patch.object(get_provider("mock"), "run", AsyncMock(side_effect=slow_run)):
                t1 = asyncio.create_task(director.render(p1))
                await asyncio.wait_for(started.wait(), timeout=2.0)
                # Duplicate identical request is rejected while active
                dup_blocked = False
                try:
                    await director.render(p1)
                except Exception as exc:
                    dup_blocked = getattr(exc, "status_code", 0) == 409
                # Different photo proceeds concurrently without hitting single-slot lock!
                t2 = asyncio.create_task(director.render(p2))
                await asyncio.sleep(0.05)
                release.set()
                r1, r2 = await asyncio.gather(t1, t2)
                return dup_blocked, r1, r2

        dup_blocked, r1, r2 = asyncio.run(run_both())
        self.assertTrue(dup_blocked)
        self.assertTrue(r1["id"])
        self.assertTrue(r2["id"])


if __name__ == "__main__":
    unittest.main()

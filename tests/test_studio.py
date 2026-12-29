from __future__ import annotations

import io
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

# Isolate test data directory before importing app modules
_TMP_DIR = Path(tempfile.mkdtemp(prefix="ai_retouch_test_"))
os.environ["STUDIO_DATA_DIR"] = str(_TMP_DIR)
os.environ["STUDIO_DEFAULT_PROVIDER"] = "mock"

from app.config import config  # noqa: E402
from app.database import db  # noqa: E402
from app.main import app  # noqa: E402
from app.providers import ProviderError, ProviderRequest, get_provider  # noqa: E402
from app.templates import templates  # noqa: E402


def _make_sample_png(color=(160, 140, 125), size=(320, 240)) -> bytes:
    im = Image.new("RGB", size, color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class StudioEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        config.data_dir = _TMP_DIR.resolve()
        config.ensure_dirs()
        db.init_db()
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        shutil.rmtree(_TMP_DIR, ignore_errors=True)

    def test_01_static_and_health(self) -> None:
        r_index = self.client.get("/")
        self.assertEqual(r_index.status_code, 200)
        self.assertIn("AI 修图工作台", r_index.text)

        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        data = r_health.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["templates_count"], 14)

    def test_02_templates_load_and_crud(self) -> None:
        r_list = self.client.get("/api/templates")
        self.assertEqual(r_list.status_code, 200)
        items = r_list.json()["items"]
        self.assertEqual(len(items), 14)
        ids = {t["id"] for t in items}
        self.assertIn("ecom_01_minimal_studio", ids)
        self.assertIn("portrait_01_film_editorial", ids)
        self.assertIn("food_01_michelin_mood", ids)
        self.assertIn("interior_01_daylight_homestay", ids)
        self.assertIn("rh_01_comfy_skin_relight", ids)

        # Create, edit, and remove custom YAML template
        sample_yaml = """
id: test_tmp_tpl
code: "T99"
name: "测试模板"
category: ecommerce
category_label: "电商商拍"
description: "临时单元测试模板"
default_provider: mock
prompt_template: "Clean studio lighting"
"""
        r_create = self.client.post("/api/templates", json={"yaml_content": sample_yaml})
        self.assertEqual(r_create.status_code, 200, r_create.text)
        r_get = self.client.get("/api/templates/test_tmp_tpl")
        self.assertEqual(r_get.status_code, 200)
        r_del = self.client.delete("/api/templates/test_tmp_tpl")
        self.assertEqual(r_del.status_code, 200)
        self.assertIsNone(templates.get("test_tmp_tpl"))

    def test_03_settings_masking(self) -> None:
        r_put = self.client.put(
            "/api/settings",
            json={"values": {"openai_api_key": "sk-test1234567890abcd"}},
        )
        self.assertEqual(r_put.status_code, 200)
        items = {x["key"]: x for x in r_put.json()["items"]}
        self.assertTrue(items["openai_api_key"]["configured"])
        self.assertIn("****", items["openai_api_key"]["value"])
        self.assertNotIn("1234567890", items["openai_api_key"]["value"])

        # Echoing masked value should not overwrite stored secret
        self.client.put("/api/settings", json={"values": {"openai_api_key": items["openai_api_key"]["value"]}})
        self.assertEqual(db.get_effective_settings()["openai_api_key"], "sk-test1234567890abcd")

        # Cleanup
        self.client.delete("/api/settings/openai_api_key")

    def test_04_full_batch_order_and_exports(self) -> None:
        # 1. Create order
        r_order = self.client.post(
            "/api/orders",
            json={"name": "测试综合单", "customer": "测试客户", "quoted_price_cny": 199, "notes": "多组联调"},
        )
        self.assertEqual(r_order.status_code, 200)
        oid = r_order.json()["order"]["id"]

        # 2. Create 2 groups
        g1 = self.client.post(
            f"/api/orders/{oid}/groups",
            json={"name": "商品主图组", "template_id": "ecom_01_minimal_studio", "variants_per_image": 1},
        ).json()["group"]
        g2 = self.client.post(
            f"/api/orders/{oid}/groups",
            json={"name": "人像精修组", "template_id": "portrait_01_film_editorial", "variants_per_image": 1},
        ).json()["group"]

        # 3. Upload sample images (including Chinese filename!)
        r_up1 = self.client.post(
            f"/api/groups/{g1['id']}/items",
            files=[("files", ("产品原图_01.png", _make_sample_png((180, 175, 165)), "image/png"))],
        )
        self.assertEqual(r_up1.status_code, 200, r_up1.text)
        r_up2 = self.client.post(
            f"/api/groups/{g2['id']}/items",
            files=[("files", ("portrait_01.png", _make_sample_png((195, 155, 140)), "image/png"))],
        )
        self.assertEqual(r_up2.status_code, 200, r_up2.text)

        # Reject invalid extension
        r_bad = self.client.post(
            f"/api/groups/{g1['id']}/items",
            files=[("files", ("malware.exe", b"nope", "application/octet-stream"))],
        )
        self.assertEqual(r_bad.status_code, 400)

        # 4. Run batch order
        r_run = self.client.post(f"/api/orders/{oid}/run", json={})
        self.assertEqual(r_run.status_code, 200)
        self.assertEqual(r_run.json()["enqueued"], 2)

        # 5. Wait for completion
        detail = None
        for _ in range(40):
            time.sleep(0.25)
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            if detail["status"] in ("completed", "failed", "partial"):
                break
        self.assertIsNotNone(detail)
        self.assertEqual(detail["status"], "completed", str(detail))
        self.assertEqual(detail["stats"]["succeeded"], 2)

        # 6. Check media endpoints (output, watermarked preview, compare sheet)
        all_jobs = [j for g in detail["groups"] for i in g["items"] for j in i["jobs"]]
        self.assertEqual(len(all_jobs), 2)
        for job in all_jobs:
            for kind in ("output", "preview", "compare"):
                rm = self.client.get(f"/api/media/job/{job['id']}/{kind}")
                self.assertEqual(rm.status_code, 200, f"missing {kind} for {job['id']}")
                self.assertGreater(len(rm.content), 1000)

        # 7. Exporting approved_clean before approving must return 400 cleanly
        r_empty_exp = self.client.post(f"/api/orders/{oid}/export", json={"mode": "approved_clean"})
        self.assertEqual(r_empty_exp.status_code, 400)

        # 8. Approve first job, reject second, rerun rejected, then approve all
        self.client.patch(f"/api/jobs/{all_jobs[0]['id']}/review", json={"review_status": "approved"})
        self.client.patch(f"/api/jobs/{all_jobs[1]['id']}/review", json={"review_status": "rejected"})

        r_rerun = self.client.post(f"/api/orders/{oid}/run", json={"only_rejected": True})
        self.assertEqual(r_rerun.json()["enqueued"], 1)
        for _ in range(40):
            time.sleep(0.25)
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            if detail["status"] == "completed":
                break
        self.assertEqual(detail["status"], "completed")

        r_approve_all = self.client.post(f"/api/orders/{oid}/approve-all")
        self.assertEqual(r_approve_all.status_code, 200)
        self.assertEqual(r_approve_all.json()["approved"], 1)

        # 9. Export full bundle ZIP and inspect structure
        r_zip = self.client.post(
            f"/api/orders/{oid}/export",
            json={"mode": "full_bundle", "watermark_text": "验收专用水印"},
        )
        self.assertEqual(r_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
            names = zf.namelist()
            self.assertIn("交付清单.csv", names)
            self.assertIn("order_summary.json", names)
            self.assertTrue(any(n.startswith("成片/") for n in names))
            self.assertTrue(any(n.startswith("水印预览/") for n in names))
            self.assertTrue(any(n.startswith("前后对比/") for n in names))

    def test_05_unconfigured_cloud_providers_fail_gracefully(self) -> None:
        sample = _TMP_DIR / "sample_check.png"
        sample.write_bytes(_make_sample_png())
        spec = templates.get("ecom_01_minimal_studio")
        assert spec is not None
        empty_settings = {
            "openai_api_key": "",
            "fal_key": "",
            "ark_api_key": "",
            "runninghub_api_key": "",
            "runninghub_default_workflow_id": "",
        }
        import asyncio

        for pid in ("openai_gpt", "flux_fal", "seedream", "runninghub"):
            provider = get_provider(pid)
            self.assertFalse(provider.is_configured(empty_settings, spec))
            req = ProviderRequest(
                input_path=sample,
                prompt="test",
                template=spec,
                quality="medium",
                aspect_ratio="1:1",
                seed=1,
                settings=empty_settings,
            )
            with self.assertRaises(ProviderError):
                asyncio.run(provider.run(req))


if __name__ == "__main__":
    unittest.main()

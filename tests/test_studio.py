from __future__ import annotations

import asyncio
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
        self.assertIn("AI 视觉工坊", r_index.text)

        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        data = r_health.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["templates_count"], 66)

    def test_02_category_tree_cascading_filters_and_menu(self) -> None:
        r_tree = self.client.get("/api/templates/tree")
        self.assertEqual(r_tree.status_code, 200)
        tree = r_tree.json()["tree"]
        self.assertEqual(len(tree), 8)
        self.assertEqual(tree[0]["id"], "pro_photo")
        cat_counts = {c["id"]: c["count"] for c in tree}
        self.assertEqual(cat_counts["pro_photo"], 14)
        self.assertEqual(cat_counts["cosplay"], 14)
        self.assertEqual(cat_counts["portrait"], 12)
        self.assertEqual(cat_counts["scene_vfx"], 10)
        self.assertEqual(cat_counts["commercial_portrait"], 4)
        self.assertEqual(cat_counts["ecommerce"], 5)
        self.assertEqual(cat_counts["local_biz"], 4)
        self.assertEqual(cat_counts["comfy"], 3)

        # Subcategory filter
        r_sub = self.client.get("/api/templates?category=cosplay&subcategory=guofeng_vfx")
        self.assertEqual(r_sub.status_code, 200)
        self.assertEqual(len(r_sub.json()["items"]), 5)

        # Keyword search (viral hook / VFX element / name)
        r_q = self.client.get("/api/templates?q=战损")
        self.assertGreaterEqual(len(r_q.json()["items"]), 1)
        r_q2 = self.client.get("/api/templates?q=极光")
        self.assertGreaterEqual(len(r_q2.json()["items"]), 1)

        # Menu text export
        r_menu = self.client.get("/api/templates/menu-text")
        self.assertEqual(r_menu.status_code, 200)
        text = r_menu.json()["text"]
        self.assertIn("COS与二次元", text)
        self.assertIn("C01 仙侠御剑云海流光", text)
        self.assertIn("P04 CCD 千禧闪光灯直出感", text)

        # Custom YAML template CRUD in categorized folder
        sample_yaml = """
id: test_tmp_tpl
code: "T99"
name: "测试仙侠模板"
category: cosplay
category_label: "COS与二次元"
subcategory: guofeng_vfx
subcategory_label: "国风仙侠特效"
description: "临时单元测试模板"
viral_hook: "测试爆款钩子"
vfx_elements: ["飞雪", "光环"]
difficulty: "高定爆款"
default_provider: mock
prompt_template: "Cinematic Xianxia mist"
"""
        r_create = self.client.post("/api/templates", json={"yaml_content": sample_yaml})
        self.assertEqual(r_create.status_code, 200, r_create.text)
        self.assertEqual(self.client.get("/api/templates/test_tmp_tpl").status_code, 200)
        self.assertEqual(self.client.delete("/api/templates/test_tmp_tpl").status_code, 200)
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

        self.client.put("/api/settings", json={"values": {"openai_api_key": items["openai_api_key"]["value"]}})
        self.assertEqual(db.get_effective_settings()["openai_api_key"], "sk-test1234567890abcd")
        self.client.delete("/api/settings/openai_api_key")

    def test_04_cosplay_ref_image_fx_intensity_and_export(self) -> None:
        r_order = self.client.post(
            "/api/orders",
            json={"name": "小红书COS仙侠大单", "customer": "@测试coser", "quoted_price_cny": 268, "notes": "保留剑身符文"},
        )
        oid = r_order.json()["order"]["id"]

        g1 = self.client.post(
            f"/api/orders/{oid}/groups",
            json={
                "name": "仙侠御剑正片组",
                "template_id": "cos_01_xianxia_cloud_sword",
                "fx_intensity": "电影强化",
                "variants_per_image": 1,
            },
        ).json()["group"]
        g2 = self.client.post(
            f"/api/orders/{oid}/groups",
            json={
                "name": "暴雪氛围组",
                "template_id": "vfx_01_snowstorm_cinema",
                "fx_intensity": "克制真实",
                "variants_per_image": 1,
            },
        ).json()["group"]

        # Upload target scene reference image to g1
        r_ref = self.client.post(
            f"/api/groups/{g1['id']}/reference",
            files={"file": ("云海参考.png", _make_sample_png((80, 130, 160)), "image/png")},
        )
        self.assertEqual(r_ref.status_code, 200, r_ref.text)
        self.assertEqual(self.client.get(f"/api/media/group/{g1['id']}/reference").status_code, 200)

        # Upload input images
        r_up1 = self.client.post(
            f"/api/groups/{g1['id']}/items",
            files=[("files", ("漫展原图_01.png", _make_sample_png((180, 175, 165)), "image/png"))],
        )
        self.assertEqual(r_up1.status_code, 200)
        r_up2 = self.client.post(
            f"/api/groups/{g2['id']}/items",
            files=[("files", ("winter_01.png", _make_sample_png((195, 185, 180)), "image/png"))],
        )
        self.assertEqual(r_up2.status_code, 200)

        # Reject invalid extension
        r_bad = self.client.post(
            f"/api/groups/{g1['id']}/items",
            files=[("files", ("malware.exe", b"nope", "application/octet-stream"))],
        )
        self.assertEqual(r_bad.status_code, 400)

        # Run batch order
        r_run = self.client.post(f"/api/orders/{oid}/run", json={})
        self.assertEqual(r_run.json()["enqueued"], 2)

        detail = None
        for _ in range(40):
            time.sleep(0.25)
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            if detail["status"] in ("completed", "failed", "partial"):
                break
        self.assertIsNotNone(detail)
        self.assertEqual(detail["status"], "completed", str(detail))

        jobs_by_tpl = {
            j["template_id"]: j for g in detail["groups"] for i in g["items"] for j in i["jobs"]
        }
        # Verify fx_intensity and reference-image integration lines were injected into prompts
        self.assertIn("CINEMATIC HERO SHOT", jobs_by_tpl["cos_01_xianxia_cloud_sword"]["prompt_used"])
        self.assertIn("second attached reference image", jobs_by_tpl["cos_01_xianxia_cloud_sword"]["prompt_used"])
        self.assertIn("SUBTLE & REALISTIC", jobs_by_tpl["vfx_01_snowstorm_cinema"]["prompt_used"])
        self.assertNotIn("second attached reference image", jobs_by_tpl["vfx_01_snowstorm_cinema"]["prompt_used"])

        # Clear reference image cleanly
        self.assertEqual(self.client.delete(f"/api/groups/{g1['id']}/reference").status_code, 200)
        self.assertEqual(self.client.get(f"/api/media/group/{g1['id']}/reference").status_code, 404)

        # Approve & export full bundle ZIP
        self.client.post(f"/api/orders/{oid}/approve-all")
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
        spec = templates.get("cos_01_xianxia_cloud_sword")
        assert spec is not None
        empty_settings = {
            "openai_api_key": "",
            "fal_key": "",
            "ark_api_key": "",
            "runninghub_api_key": "",
            "runninghub_default_workflow_id": "",
        }
        for pid in ("openai_gpt", "flux_fal", "seedream", "runninghub"):
            provider = get_provider(pid)
            self.assertFalse(provider.is_configured(empty_settings, spec))
            req = ProviderRequest(
                input_path=sample,
                prompt="test",
                template=spec,
                quality="medium",
                aspect_ratio="3:4",
                seed=1,
                settings=empty_settings,
            )
            with self.assertRaises(ProviderError):
                asyncio.run(provider.run(req))

    def test_06_workflows_list_parse_import_and_bind(self) -> None:
        r_list = self.client.get("/api/workflows")
        self.assertEqual(r_list.status_code, 200)
        wfs = r_list.json()["items"]
        self.assertGreaterEqual(len(wfs), 4)
        ids = {w["id"] for w in wfs}
        self.assertIn("wf_01_hybrid_portrait_relight", ids)
        self.assertIn("wf_02_cosplay_vfx_2stage", ids)
        self.assertIn("wf_03_ecom_logo_lock", ids)
        self.assertIn("wf_04_scene_atmosphere_vfx", ids)

        # Verify COS blueprint auto-detected LoadImage x2, Prompt, Negative, Seed
        cos_wf = next(w for w in wfs if w["id"] == "wf_02_cosplay_vfx_2stage")
        self.assertGreaterEqual(cos_wf["node_count"], 10)
        self.assertGreaterEqual(cos_wf["edge_count"], 10)
        self.assertGreater(cos_wf["linked_templates_count"], 10)
        binding_sources = {b["source"] for b in cos_wf["auto_bindings"]}
        self.assertIn("input_image", binding_sources)
        self.assertIn("ref_image", binding_sources)
        self.assertIn("prompt", binding_sources)
        self.assertIn("seed", binding_sources)

        # Download JSON endpoint
        r_dl = self.client.get("/api/workflows/wf_02_cosplay_vfx_2stage/download")
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn("LoadImage", r_dl.text)

        # Import custom ComfyUI API JSON, verify auto-parse, delete
        import json
        sample_graph = {
            "1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "test prompt"}},
            "3": {"class_type": "KSampler", "inputs": {"seed": 42, "positive": ["2", 0]}},
            "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}},
        }
        r_imp = self.client.post("/api/workflows/import", json={"id": "test_custom_wf", "raw_json": json.dumps(sample_graph)})
        self.assertEqual(r_imp.status_code, 200, r_imp.text)
        self.assertEqual(r_imp.json()["workflow"]["node_count"], 4)
        self.assertEqual(len(r_imp.json()["workflow"]["auto_bindings"]), 3)
        self.assertEqual(self.client.delete("/api/workflows/test_custom_wf").status_code, 200)

    def test_07_profiles_pk_upgrade_qa_xhs_kit_and_pricing(self) -> None:
        # 1. Profile CRUD
        r_prof = self.client.post(
            "/api/profiles",
            json={
                "name": "测试COS博主_芙宁娜",
                "kind": "cos_char",
                "preserve_notes": "右眼泪痣与蓝色双瞳美瞳",
                "preferred_provider": "mock",
                "preferred_template_id": "cos_07_ice_crystal_magic",
                "watermark_text": "仅供测试博主预览",
                "discount_rate": 0.9,
            },
        )
        self.assertEqual(r_prof.status_code, 200, r_prof.text)
        pid = r_prof.json()["profile"]["id"]
        self.assertTrue(any(p["id"] == pid for p in self.client.get("/api/profiles").json()["items"]))

        # 2. Pricing estimator
        r_est = self.client.post(
            "/api/pricing/estimate",
            json={
                "template_id": "cos_07_ice_crystal_magic",
                "image_count": 6,
                "quality": "medium",
                "variants": 2,
                "rush_multiplier": 1.3,
                "discount_rate": 0.9,
            },
        )
        self.assertEqual(r_est.status_code, 200, r_est.text)
        est = r_est.json()
        self.assertGreater(est["recommended_quote_cny"], est["hard_cost_cny"])
        self.assertIn("修图方案报价参考", est["quote_message"])

        # 3. Order bound to profile + group + image
        oid = self.client.post(
            "/api/orders",
            json={"name": "PK与宣发单", "customer": "测试博主", "profile_id": pid, "quoted_price_cny": 299},
        ).json()["order"]["id"]
        gid = self.client.post(
            f"/api/orders/{oid}/groups",
            json={"name": "冰晶法术组", "template_id": "cos_07_ice_crystal_magic", "preserve_notes": "右眼泪痣"},
        ).json()["group"]["id"]
        self.client.post(
            f"/api/groups/{gid}/items",
            files=[("files", ("furina.png", _make_sample_png((110, 145, 195), (480, 640)), "image/png"))],
        )

        # 4. Multi-engine PK race (2 mock runs racing side-by-side)
        r_pk = self.client.post(f"/api/orders/{oid}/pk", json={"group_id": gid, "providers": ["mock", "mock"], "quality": "low"})
        self.assertEqual(r_pk.status_code, 200)
        self.assertEqual(r_pk.json()["enqueued"], 2)

        detail = None
        for _ in range(40):
            time.sleep(0.25)
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            if detail["status"] == "completed":
                break
        self.assertEqual(detail["status"], "completed")
        jobs = detail["groups"][0]["items"][0]["jobs"]
        self.assertEqual(len(jobs), 2)
        # Verify Auto-QA ran automatically
        self.assertGreaterEqual(jobs[0]["qa_score"], 20)
        self.assertTrue(jobs[0]["qa_summary"])

        # 5. Draft → Hero upgrade
        r_up = self.client.post(f"/api/jobs/{jobs[0]['id']}/upgrade")
        self.assertEqual(r_up.status_code, 200)
        self.assertEqual(r_up.json()["job"]["is_hero"], 1)
        for _ in range(40):
            time.sleep(0.25)
            detail = self.client.get(f"/api/orders/{oid}").json()["order"]
            if detail["status"] == "completed" and len(detail["groups"][0]["items"][0]["jobs"]) == 3:
                break
        self.assertEqual(detail["status"], "completed")

        # 6. XHS Content Kit + 3:4 Cover + ZIP export
        r_kit = self.client.get(f"/api/orders/{oid}/xhs-kit")
        self.assertEqual(r_kit.status_code, 200)
        kit = r_kit.json()
        self.assertEqual(len(kit["titles"]), 5)
        self.assertTrue(kit["sample_cover_url"])
        r_cov = self.client.get(kit["sample_cover_url"])
        self.assertEqual(r_cov.status_code, 200)
        with Image.open(io.BytesIO(r_cov.content)) as cov_im:
            self.assertEqual(cov_im.size, (1080, 1440))

        r_zip = self.client.post(f"/api/orders/{oid}/export", json={"mode": "xhs_kit"})
        self.assertEqual(r_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
            names = zf.namelist()
            self.assertIn("小红书发布文案.txt", names)
            self.assertTrue(any(n.startswith("小红书3x4封面/") for n in names))

        self.assertEqual(self.client.delete(f"/api/profiles/{pid}").status_code, 200)


if __name__ == "__main__":
    unittest.main()

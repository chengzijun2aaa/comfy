from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

_TMP_DIR = Path(tempfile.mkdtemp(prefix="ai_retouch_wf_"))
os.environ["STUDIO_DATA_DIR"] = str(_TMP_DIR)
os.environ["STUDIO_DEFAULT_PROVIDER"] = "mock"

from app.config import config  # noqa: E402
from app.database import db  # noqa: E402
from app.main import app  # noqa: E402
from app.providers import ProviderRequest, get_provider  # noqa: E402
from app.templates import templates  # noqa: E402
from app.workflows import delete_workflow  # noqa: E402


def _png_bytes() -> bytes:
    im = Image.new("RGB", (64, 64), (120, 160, 200))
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


class WorkflowEditorTests(unittest.TestCase):
    TEST_WF_ID = "ut_editable_bp_99"
    TEST_TPL_ID = "ut_bp_bound_tpl_99"

    @classmethod
    def setUpClass(cls) -> None:
        config.data_dir = _TMP_DIR.resolve()
        config.ensure_dirs()
        db.init_db()
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        delete_workflow(cls.TEST_WF_ID)
        templates.delete(cls.TEST_TPL_ID)
        cls.client.__exit__(None, None, None)
        shutil.rmtree(_TMP_DIR, ignore_errors=True)

    def tearDown(self) -> None:
        delete_workflow(self.TEST_WF_ID)
        templates.delete(self.TEST_TPL_ID)

    def test_duplicate_protected_edit_cycle_check_preview_and_live_execution(self) -> None:
        # 1. Protected studio_* blueprint cannot be overwritten directly
        bad = self.client.put("/api/workflows/studio_portrait_edit", json={"raw_json": {"1": {"class_type": "SaveImage", "inputs": {}}}})
        self.assertEqual(bad.status_code, 400)

        # 2. Duplicate built-in blueprint into editable copy
        dup = self.client.post(
            "/api/workflows/wf_01_hybrid_portrait_relight/duplicate",
            json={"new_id": self.TEST_WF_ID, "name": "我的可改测试蓝图"},
        )
        self.assertEqual(dup.status_code, 200, dup.text)
        wf = dup.json()["workflow"]
        self.assertTrue(wf["editable"])
        raw = wf["raw_json"]

        # 3. Cycle validation blocks circular DAG edges
        cycled = {
            "1": {"class_type": "KSampler", "inputs": {"model": ["2", 0]}},
            "2": {"class_type": "KSampler", "inputs": {"model": ["1", 0]}},
        }
        cyc_res = self.client.put(f"/api/workflows/{self.TEST_WF_ID}", json={"raw_json": cycled})
        self.assertEqual(cyc_res.status_code, 400)
        self.assertIn("循环", cyc_res.json()["detail"])

        # 4. Edit node parameter + add explicit literal binding + dynamic binding
        first_node_id = next(iter(raw.keys()))
        raw[first_node_id]["_meta"] = {"title": "已修改节点标题"}
        raw["99"] = {"class_type": "KSampler", "inputs": {"steps": 33, "cfg": 5.2, "seed": 7}}
        bindings = [
            {"node_id": "99", "field_name": "steps", "source": "literal", "literal_value": 33},
            {"node_id": "99", "field_name": "cfg", "source": "literal", "literal_value": 5.2},
            {"node_id": "99", "field_name": "seed", "source": "seed"},
        ]
        upd = self.client.put(f"/api/workflows/{self.TEST_WF_ID}", json={"raw_json": raw, "bindings": bindings})
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertTrue(any(n["id"] == "99" for n in upd.json()["workflow"]["nodes"]))
        self.assertTrue(any(n["title"] == "已修改节点标题" for n in upd.json()["workflow"]["nodes"]))

        # 5. Preview exact RunningHub nodeInfoList
        prev = self.client.post(f"/api/workflows/{self.TEST_WF_ID}/preview-payload", json={"seed": 8888})
        self.assertEqual(prev.status_code, 200)
        info_map = {(x["nodeId"], x["fieldName"]): x["fieldValue"] for x in prev.json()["nodeInfoList"]}
        self.assertEqual(info_map[("99", "steps")], 33)
        self.assertEqual(info_map[("99", "cfg")], 5.2)
        self.assertEqual(info_map[("99", "seed")], 8888)

        # 6. Verify live execution merges blueprint overrides into RunningHub create payload!
        yaml_text = f"""id: {self.TEST_TPL_ID}
code: UT9
name: 测试蓝图联动模板
category: comfy
category_label: ComfyUI云流
subcategory: hybrid
subcategory_label: 测试
description: 用于测试蓝图参数实时下发
prompt_template: test portrait
default_provider: runninghub
workflow_ref: {self.TEST_WF_ID}
runninghub:
  workflow_id: "123456789"
  bindings: []
"""
        self.assertEqual(self.client.post("/api/templates", json={"yaml_content": yaml_text}).status_code, 200)
        spec = templates.get(self.TEST_TPL_ID)
        assert spec is not None

        img_path = _TMP_DIR / "ut_in.png"
        img_path.write_bytes(_png_bytes())
        captured_create = {}

        def handler(_method, url, kwargs):
            if url.endswith("/task/openapi/upload"):
                return httpx.Response(200, json={"code": 0, "data": {"fileName": "up.png"}})
            if url.endswith("/task/openapi/create"):
                captured_create["body"] = kwargs["json"]
                return httpx.Response(200, json={"code": 0, "data": {"taskId": "t_bp"}})
            if url.endswith("/task/openapi/outputs"):
                return httpx.Response(200, json={"code": 0, "data": [{"fileUrl": "https://cdn/out.png", "taskCostTime": "1s"}]})
            return httpx.Response(200, content=_png_bytes())

        req = ProviderRequest(
            input_path=img_path,
            prompt="hello",
            template=spec,
            quality="medium",
            aspect_ratio="3:4",
            seed=777,
            settings={"runninghub_api_key": "rh-key", "runninghub_base_url": "https://www.runninghub.cn"},
        )
        with patch("httpx.AsyncClient", side_effect=lambda **kw: FakeAsyncClient(handler, [], **kw)), patch("asyncio.sleep", return_value=None):
            asyncio.run(get_provider("runninghub").run(req))

        sent = {(x["nodeId"], x["fieldName"]): x["fieldValue"] for x in captured_create["body"]["nodeInfoList"]}
        self.assertEqual(sent[("99", "steps")], 33)
        self.assertEqual(sent[("99", "cfg")], 5.2)
        self.assertEqual(sent[("99", "seed")], 777)

        # 7. Sync endpoint propagates bindings to linked template YAML
        sync_res = self.client.post(f"/api/workflows/{self.TEST_WF_ID}/sync-templates", json={"runninghub_workflow_id": "999888"})
        self.assertEqual(sync_res.status_code, 200)
        self.assertEqual(sync_res.json()["synced_count"], 1)
        reloaded = templates.get(self.TEST_TPL_ID)
        assert reloaded is not None
        self.assertEqual(reloaded.runninghub.workflow_id, "999888")
        self.assertEqual(len(reloaded.runninghub.bindings), 3)

    def test_eight_scene_master_blueprints_and_template_focus_preview(self) -> None:
        from app.workflows import list_workflows, validate_comfy_graph, get_workflow_detail
        wfs = {w["id"]: w for w in list_workflows()}
        for expected in (
            "wf_01_hybrid_portrait_relight",
            "wf_02_cosplay_vfx_2stage",
            "wf_03_ecom_logo_lock",
            "wf_04_scene_atmosphere_vfx",
            "wf_05_white_studio_clean",
            "wf_06_film_editorial_grade",
            "wf_07_pet_fur_detail",
            "wf_08_food_interior_polish",
        ):
            self.assertIn(expected, wfs)
            detail = get_workflow_detail(expected)
            assert detail is not None
            errors, _ = validate_comfy_graph(detail["raw_json"])
            self.assertEqual(errors, [], f"Graph errors on {expected}: {errors}")

        by_code = {t.code: t for t in templates.list_all()}
        self.assertEqual(len(by_code), 180)
        for t in by_code.values():
            self.assertIn(t.workflow_ref, wfs)
        # Pets MUST NOT use human face-parsing blueprint
        for pcode in ("U01", "U02", "U03", "U04", "U05", "U06"):
            self.assertEqual(by_code[pcode].workflow_ref, "wf_07_pet_fur_detail")
        self.assertEqual(by_code["S01"].workflow_ref, "wf_05_white_studio_clean")
        self.assertEqual(by_code["J07"].workflow_ref, "wf_05_white_studio_clean")
        self.assertEqual(by_code["P01"].workflow_ref, "wf_06_film_editorial_grade")
        self.assertEqual(by_code["L01"].workflow_ref, "wf_08_food_interior_polish")
        self.assertEqual(by_code["I01"].workflow_ref, "wf_08_food_interior_polish")

        # Preview with template_id injects that template's real composed prompt
        s01 = by_code["S01"]
        prev = self.client.post(
            f"/api/workflows/{s01.workflow_ref}/preview-payload",
            json={"template_id": s01.id, "seed": 9001},
        )
        self.assertEqual(prev.status_code, 200)
        items = {(x["nodeId"], x["fieldName"]): x["fieldValue"] for x in prev.json()["nodeInfoList"]}
        self.assertIn("6", {k[0] for k in items})
        self.assertIn(s01.prompt_template[:20], str(items[("6", "text")]))
        self.assertEqual(items[("3", "seed")], 9001)


if __name__ == "__main__":
    unittest.main()

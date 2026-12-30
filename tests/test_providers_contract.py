from __future__ import annotations

import asyncio
import base64
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

from app.providers import ProviderError, ProviderRequest, get_provider
from app.templates import templates


def _png_bytes(color=(120, 150, 180)) -> bytes:
    im = Image.new("RGB", (64, 64), color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class FakeAsyncClient:
    """Drop-in replacement for httpx.AsyncClient routing through a handler function."""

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


class ProviderContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="provider_contract_"))
        self.orig = self.tmp / "orig.png"
        self.ref = self.tmp / "ref.png"
        self.sample_png = _png_bytes()
        self.orig.write_bytes(self.sample_png)
        self.ref.write_bytes(_png_bytes((200, 100, 80)))
        self.tpl = templates.get("cos_01_xianxia_cloud_sword")
        assert self.tpl is not None

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_transient_download_failures_do_not_repeat_generation(self):
        for engine in ("openai_gpt", "seedream"):
            attempts = iter([httpx.ReadTimeout("read"), httpx.Response(503),
                             httpx.Response(200, content=self.sample_png)])

            def handler(method, url, kwargs):
                if method == "POST":
                    return httpx.Response(200, json={"data": [{"url": "https://test.invalid/image"}]})
                response = next(attempts)
                if isinstance(response, Exception):
                    raise response
                return response

            with patch("asyncio.sleep") as sleep:
                res, calls = self._run_with_mock_http(engine, {"openai_api_key":"test","ark_api_key":"test"}, handler)
                self.assertEqual(res.image_bytes, self.sample_png)
                self.assertEqual([call[0] for call in calls], ["POST", "GET", "GET", "GET"])
                self.assertEqual(sleep.await_count, 2)

    def test_read_retry_bounds(self):
        from app.providers.base import fetch_result
        for status, wait, count in [(403, "", 1), (429, "60", 1), (429, "1", 3), (503, "", 3)]:
            calls = []
            client = FakeAsyncClient(lambda *_: httpx.Response(status, headers={"Retry-After":wait}), calls)
            with patch("asyncio.sleep"):
                response = asyncio.run(fetch_result(client, "https://test.invalid/image"))
            self.assertEqual(len(calls), count)
            self.assertEqual(response.status_code, status)

    def test_series_requests(self):
        def response(method, url, kwargs):
            if url.endswith("/images/generations"):
                self.assertNotIn("image", kwargs["json"])
                self.assertNotIn("files", kwargs)
            else:
                self.assertEqual(kwargs["files"][1][0], "mask")
                with Image.open(io.BytesIO(kwargs["files"][1][1][1])) as mask:
                    self.assertEqual(mask.getpixel((0,0))[3], 0)
                    self.assertEqual(mask.getpixel((63,63))[3], 255)
            return httpx.Response(200, json={"data":[{"b64_json":base64.b64encode(self.sample_png).decode()}]})

        settings = {"openai_api_key":"test", "ark_api_key":"test"}
        for provider in ("openai_gpt", "seedream"):
            self._run_with_mock_http(provider, settings, response, use_ref=False, text_only=True)
        mask = Image.new("L", (64,64))
        mask.putpixel((0,0), 255)
        mask.save(self.ref)
        self._run_with_mock_http("openai_gpt", settings, response, use_ref=False, mask_path=self.ref)

    def _run_with_mock_http(self, provider_id: str, settings: dict, handler, use_ref=True, **options):
        recorded = []

        def factory(**kwargs):
            return FakeAsyncClient(handler, recorded, **kwargs)

        req = ProviderRequest(
            input_path=self.orig,
            prompt="test prompt",
            template=self.tpl,
            quality="medium",
            aspect_ratio="3:4",
            seed=12345,
            settings=settings,
            extra_image_paths=[self.ref] if use_ref else [],
            **options,
        )
        with patch("httpx.AsyncClient", side_effect=factory):
            res = asyncio.run(get_provider(provider_id).run(req))
        return res, recorded

    def test_openai_gpt_image_2_contract(self) -> None:
        b64_out = base64.b64encode(self.sample_png).decode("ascii")

        def handler(method, url, kwargs):
            self.assertEqual(method, "POST")
            self.assertTrue(url.endswith("/images/edits"))
            self.assertIn("Bearer sk-fake", kwargs["headers"]["Authorization"])
            data = kwargs["data"]
            self.assertEqual(data["model"], "gpt-image-2")
            self.assertNotIn("input_fidelity", data)  # gpt-image-2+ must omit legacy param
            self.assertEqual(len(kwargs["files"]), 2)  # orig + ref
            self.assertEqual(kwargs["files"][0][0], "image[]")
            return httpx.Response(200, json={"created": 999, "data": [{"b64_json": b64_out}]})

        res, _ = self._run_with_mock_http(
            "openai_gpt",
            {"openai_api_key": "sk-fake", "openai_base_url": "https://api.openai.com/v1", "openai_image_model": "gpt-image-2"},
            handler,
        )
        self.assertEqual(res.model, "gpt-image-2")
        self.assertEqual(res.ext, ".png")
        self.assertGreater(res.cost_usd, 0)

    def test_flux_fal_queue_contract(self) -> None:
        poll_count = {"n": 0}

        def handler(method, url, kwargs):
            if method == "POST":
                self.assertIn("Key fal-fake", kwargs["headers"]["Authorization"])
                self.assertEqual(len(kwargs["json"]["image_urls"]), 2)
                return httpx.Response(
                    200,
                    json={
                        "request_id": "req_abc",
                        "status_url": "https://queue.fal.run/status/req_abc",
                        "response_url": "https://queue.fal.run/result/req_abc",
                    },
                )
            if "status/" in url:
                poll_count["n"] += 1
                st = "IN_PROGRESS" if poll_count["n"] == 1 else "COMPLETED"
                return httpx.Response(200, json={"status": st})
            if "result/" in url:
                return httpx.Response(200, json={"images": [{"url": "https://cdn.fal.test/out.png"}]})
            return httpx.Response(200, content=self.sample_png)

        with patch("asyncio.sleep", return_value=None):
            res, _ = self._run_with_mock_http(
                "flux_fal",
                {"fal_key": "fal-fake", "fal_flux_endpoint": "blackforestlabs/flux-3.1/edit-image"},
                handler,
            )
        self.assertEqual(res.remote_task_id, "req_abc")
        self.assertEqual(res.ext, ".png")
        self.assertEqual(poll_count["n"], 2)

    def test_seedream_ark_contract(self) -> None:
        def handler(method, url, kwargs):
            if method == "POST":
                self.assertTrue(url.endswith("/api/v3/images/generations"))
                self.assertIn("Bearer ark-fake", kwargs["headers"]["Authorization"])
                self.assertEqual(len(kwargs["json"]["image"]), 2)
                return httpx.Response(200, json={"created": 888, "data": [{"url": "https://ark.test/out.png"}]})
            return httpx.Response(200, content=self.sample_png)

        res, _ = self._run_with_mock_http(
            "seedream",
            {"ark_api_key": "ark-fake", "ark_base_url": "https://ark.cn-beijing.volces.com/api/v3"},
            handler,
        )
        self.assertEqual(res.remote_task_id, "888")
        self.assertEqual(res.ext, ".png")

    def test_runninghub_3step_contract_and_cost_parsing(self) -> None:
        self.tpl = templates.get("rh_02_cos_hair_vfx_pipeline")
        assert self.tpl is not None
        upload_n = {"n": 0}
        poll_n = {"n": 0}

        def handler(method, url, kwargs):
            if url.endswith("/task/openapi/upload"):
                upload_n["n"] += 1
                return httpx.Response(200, json={"code": 0, "msg": "success", "data": {"fileName": f"up_{upload_n['n']}.png"}})
            if url.endswith("/task/openapi/create"):
                body = kwargs["json"]
                self.assertEqual(body["workflowId"], "1904136902449209346")
                mapping = {(n["nodeId"], n["fieldName"]): n["fieldValue"] for n in body["nodeInfoList"]}
                self.assertEqual(mapping[("10", "image")], "up_1.png")
                self.assertEqual(mapping[("11", "image")], "up_2.png")
                self.assertEqual(mapping[("6", "text")], "test prompt")
                self.assertEqual(mapping[("3", "seed")], 12345)
                return httpx.Response(200, json={"code": 0, "msg": "success", "data": {"taskId": "rh_task_1"}})
            if url.endswith("/task/openapi/outputs"):
                poll_n["n"] += 1
                if poll_n["n"] == 1:
                    return httpx.Response(200, json={"code": 813, "msg": "queued", "data": None})
                # Intentionally test "12.5s" string format!
                return httpx.Response(
                    200,
                    json={"code": 0, "msg": "success", "data": [{"fileUrl": "https://rh.test/out.png", "taskCostTime": "12.5s"}]},
                )
            return httpx.Response(200, content=self.sample_png)

        with patch("asyncio.sleep", return_value=None):
            res, _ = self._run_with_mock_http(
                "runninghub",
                {
                    "runninghub_api_key": "rh-fake",
                    "runninghub_base_url": "https://www.runninghub.cn",
                    "runninghub_default_workflow_id": "1904136902449209346",
                },
                handler,
            )
        self.assertEqual(res.remote_task_id, "rh_task_1")
        self.assertEqual(res.metadata["task_cost_time_ms"], 12500)
        self.assertEqual(upload_n["n"], 2)

    def test_runninghub_805_failure_raises_clean_error(self) -> None:
        self.tpl = templates.get("rh_01_comfy_skin_relight")
        assert self.tpl is not None

        def handler(_method, url, _kwargs):
            if url.endswith("/task/openapi/upload"):
                return httpx.Response(200, json={"code": 0, "data": {"fileName": "a.png"}})
            if url.endswith("/task/openapi/create"):
                return httpx.Response(200, json={"code": 0, "data": {"taskId": "bad_1"}})
            return httpx.Response(200, json={"code": 805, "msg": "node error"})

        with patch("asyncio.sleep", return_value=None):
            with self.assertRaises(ProviderError) as ctx:
                self._run_with_mock_http(
                    "runninghub",
                    {
                        "runninghub_api_key": "rh-fake",
                        "runninghub_base_url": "https://www.runninghub.cn",
                        "runninghub_default_workflow_id": "wf_err",
                    },
                    handler,
                    use_ref=False,
                )
        self.assertIn("node error", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

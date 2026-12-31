"""Offline integration checks. No live provider or production database."""
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

_boot = tempfile.TemporaryDirectory()
os.environ["STUDIO_DATA_DIR"] = _boot.name
from app.config import config
from app.database import db
from app.main import app
from app.providers import ProviderResult, get_provider
from app import series
from app.templates import templates


def png(color):
    out = io.BytesIO()
    Image.new("RGB",(160,160),color).save(out,"PNG")
    return out.getvalue()


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr,config,"data_dir",config.data_dir)
        config.data_dir = Path(tmp.name)
        db.init_db()
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.source = series.save(Image.new("RGB",(160,160),(80,60,40)),action="source")["id"]
        self.plan = dict(flow="daily",mode="auto",engine="openai_gpt",source=self.source,ratio="1:1",
                         template_id=next(t.id for t in templates.list_all() if t.code=="Q01"))
        self.local = [dict(id="base",kind="tone",amount=1.5,inputs=["source"]),
                      dict(id="merge",kind="blend",amount=.5,inputs=["source","base"])]

    def test_local_batch_partial_failure_and_limits(self):
        endpoint="/api/director/full-batch"
        valid=("files",("../same.png",png("red")))
        invalid=("files",("bad.jpg",b"unreadable"))
        delivery={"delivery":"true"}
        self.assertEqual(self.client.post(endpoint,files=[valid,invalid],data=delivery).status_code,422)
        clean=self.client.post(endpoint,files=[valid,valid],data=delivery)
        with zipfile.ZipFile(io.BytesIO(clean.content)) as z:
            self.assertEqual(z.namelist(),["001.png","002.png"])
            self.assertNotIn(b"same.png",clean.content)
        self.assertEqual(self.client.post(endpoint,files=[invalid]).status_code,422)
        self.assertEqual(self.client.post(endpoint,files=[valid]*11).status_code,413)
        res=self.client.post(endpoint,files=[valid,invalid,valid],data={"skin":.5,"color":0})
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.headers["x-completed"],"2")
        with zipfile.ZipFile(io.BytesIO(res.content)) as archive:
            self.assertEqual(archive.namelist(),["001.png","003.png","report.json"])
            self.assertEqual(archive.read("001.png"),archive.read("003.png"))
            report=json.loads(archive.read("report.json"))
            self.assertEqual(report["失败"],1)
            self.assertEqual(report["明细"][0]["原文件"],"same.png")
            self.assertIn("已跳过",report["明细"][0]["肤质"])
            self.assertIn("失败原因",report["明细"][1])
            with Image.open(io.BytesIO(archive.read("001.png"))) as im:
                self.assertEqual(len(set(im.getpixel((10,10)))),1)

    def test_full_size_is_private_and_preserves_original_dimensions(self):
        buf = io.BytesIO()
        image = Image.new("RGB", (4100,240), (80,130,180))
        exif = image.getexif()
        exif[274] = 6
        exif[315] = "test-only"
        image.save(buf, "JPEG", exif=exif)
        files={"file":("source.jpg",buf.getvalue())}
        path="/api/director/full-size"
        preview=series.decode(buf.getvalue())
        self.assertEqual(preview.height,3072)
        previous=set(config.data_dir.rglob("*"))
        res=self.client.post(path,files=files,data={"color":0,"skin":.4})
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.headers["x-skin"],"skipped")
        self.assertEqual(res.headers["cache-control"],"no-store")
        with Image.open(io.BytesIO(res.content)) as out:
            self.assertEqual(out.size,(240,4100))
            self.assertFalse(out.getexif())
            self.assertEqual(len(set(out.getpixel((120,3000)))),1)
        self.assertEqual(set(config.data_dir.rglob("*")),previous)
        self.assertEqual(self.client.post(path,files=files,data={"skin":2}).status_code,422)
        self.assertEqual(self.client.post(path,files={"file":("bad.png",b"invalid")}).status_code,422)

    def post(self,path,**kw):
        return self.client.post("/api/studio/"+path,json=kw)

    def execute(self,nodes=None,**opts):
        response = self.post("runs",plan=self.plan,nodes=nodes or self.local,**opts)
        self.assertEqual(response.status_code,200,response.text)
        for _ in range(200):
            run = self.client.get("/api/studio/runs/"+response.json()["id"]).json()
            if run["status"]!="running":
                return run
            time.sleep(.02)
        self.fail("run timed out")

    def test_invalid_graph_and_no_cloud_without_confirmation(self):
        for nodes in ([dict(id="bad",kind="detail",inputs=["bad"])],
                      [self.local[0],dict(id="skip",kind="tone",inputs=["source"])],
                      [dict(id="bad",kind="blend",inputs=["source","source"])]):
            self.assertEqual(self.post("runs",plan=self.plan,nodes=nodes).status_code,422)
        provider=get_provider("openai_gpt")
        with patch.object(provider,"run",AsyncMock()) as call,patch.object(provider,"is_configured",return_value=True):
            response=self.post("runs",plan=self.plan,nodes=[dict(id="main",kind="ai",inputs=["source"])])
            self.assertEqual(response.status_code,409)
            call.assert_not_awaited()

    def test_dag_step_resume_mask_backup_and_export(self):
        first=self.execute(stop_after="base")
        self.assertEqual(first["status"],"paused")
        full=self.execute(resume=first["id"])
        self.assertEqual(full["steps"][0]["status"],"cached")
        self.assertEqual(full["steps"][1]["inputs"][1],first["steps"][0]["output"])
        with Image.open(series.path(full["result"]["id"])) as im:
            self.assertEqual(im.getpixel((0,0)),(100,75,50))
        for mode in ("side_by_side","xhs_cover"):
            r=self.client.get("/api/director/result/"+full["result"]["id"]+"/compare?mode="+mode)
            self.assertEqual(r.status_code,200)
        rerun=self.execute(resume=full["id"],rerun="base")
        self.assertTrue(all(s["status"]=="done" for s in rerun["steps"]))
        mask=Image.new("L",(160,160),0)
        mask.paste(255,(40,40,120,120))
        self.plan.update(mode="edit",mask=series.save(mask,action="mask")["id"])
        masked=self.execute()
        self.assertEqual(masked["qa"]["changed_protected"],0)
        with Image.open(series.path(masked["result"]["id"])) as im:
            self.assertEqual(im.getpixel((0,0)),(80,60,40))
            self.assertEqual(im.getpixel((60,60)),(100,75,50))
        backup=self.post("pack",plan=self.plan,nodes=self.local)
        imported=self.client.post("/api/studio/unpack",files={"file":("recipe.zip",backup.content)}).json()
        self.assertNotEqual(imported["plan"]["source"],self.source)
        self.assertEqual(imported["nodes"][1]["inputs"],["source","base"])

    def test_invalid_result_is_not_published_or_logged_as_success(self):
        provider = get_provider("openai_gpt")
        for content in [b"bad", png("white"), png("black")]:
            with patch.object(provider, "is_configured", return_value=True), patch.object(
                provider, "run", AsyncMock(return_value=ProviderResult(content, model="test"))
            ) as call, patch("app.director.record_event") as log:
                response = self.client.post("/api/director/render", json=self.plan)
                self.assertEqual(response.status_code, 502)
                self.assertFalse(log.call_args.kwargs["ok"])
                call.assert_awaited_once()
                self.assertEqual(self.client.get("/api/director/history").json()["items"], [])

    def test_batch_keeps_receipt_on_bad_image(self):
        import asyncio
        from app.worker import JobQueueWorker
        provider = get_provider("openai_gpt")
        job = dict(id="j", order_id="o", item_id="i", group_id="g", status="queued",
                   template_id=self.plan["template_id"], provider="openai_gpt",
                   prompt_used="test", seed=1)
        result = ProviderResult(b"broken", model="test", remote_task_id="remote123", cost_usd=.04)
        with patch("app.worker.db") as store, patch("app.worker.record_event") as log, patch.object(
            provider, "run", AsyncMock(return_value=result)
        ) as call:
            store.get_job.return_value = job
            store.get_item.return_value = dict(original_path=str(series.path(self.source)))
            store.get_group.return_value = dict(quality="high")
            store.get_order_summary.return_value = {}
            store.get_effective_settings.return_value = {}
            store.update_job.side_effect = lambda key, **kw: job.update(kw)
            asyncio.run(JobQueueWorker()._process_job("j"))
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["remote_task_id"], "remote123")
            self.assertEqual(job["cost_usd"], .04)
            self.assertFalse(log.call_args.kwargs["ok"])
            call.assert_awaited_once()

    def test_one_click(self):
        path="/api/assistant/auto"
        def ask(text,**extra):
            return self.client.post(path,json=dict(source=self.source,text=text,**extra))
        r=ask("日系，提亮10%，清晰一点")
        self.assertEqual(r.status_code,200,r.text)
        graph=r.json()["graph"]
        self.assertTrue(r.json()["title"].startswith("F02"))
        self.assertEqual(graph["nodes"][0]["amount"],1.1)
        self.assertEqual(self.post("estimate",**graph).json()["calls"],[])
        self.assertEqual(ask("提亮500%").status_code,422)
        self.assertEqual(ask("背景换成海边").status_code,409)
        from app.assistant import RecipeAdvice
        from app.director import catalog
        info=catalog()
        info["engines"]["openai_gpt"]=True
        with patch("app.director.catalog",return_value=info),patch("app.assistant.reason",AsyncMock(
                return_value=RecipeAdvice(code="Q01",prompt="窗边写真",detail=.1))):
            r=ask("窗边写真",cloud=True)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual([n["kind"] for n in r.json()["graph"]["nodes"]],["ai","detail"])
            self.assertEqual(r.json()["graph"]["plan"]["engine"],"openai_gpt")

    def test_photo_assistant(self):
        def ask(text):
            return self.client.post("/api/assistant/plan",json=dict(plan=self.plan,text=text))
        with patch("app.assistant.reason",AsyncMock()) as cloud:
            reply=ask("提亮10%，暖一点，不要锐化，背景换成海边").json()
            self.assertEqual(reply["values"]["light"],1.1)
            self.assertEqual(reply["values"]["detail"],1)
            self.assertEqual(reply["prompt"],"背景换成海边")
            self.assertEqual(ask("提亮500%").status_code,422)
            cloud.assert_not_awaited()

    def test_photo_assistant_cloud_limits(self):
        import httpx
        body=dict(plan=self.plan,text="日系暖色",cloud=True)
        for content,status in [('{"warmth":0.1}',200),('{"engine":"mock"}',502),('{"light":999}',502)]:
            response=httpx.Response(200,request=httpx.Request("POST","https://test.invalid"),
                json={"choices":[{"message":{"content":content}}]})
            with patch.object(db,"get_effective_settings",return_value={"openai_api_key":"placeholder"}),patch(
                    "app.assistant.httpx.AsyncClient.post",AsyncMock(return_value=response)) as call:
                result=self.client.post("/api/assistant/plan",json=body)
                self.assertEqual(result.status_code,status)
                sent=str(call.await_args.kwargs["json"])
                self.assertNotIn(self.source,sent)
                self.assertNotIn("image_url",sent)
                call.assert_awaited_once()

    def test_recover_without_provider(self):
        import asyncio
        from app.worker import JobQueueWorker
        job=dict(id="recovery",order_id="o",group_id="g",item_id="i",status="queued",
                 provider="openai_gpt",template_id=self.plan["template_id"],seed=10,prompt_used="test")
        with patch("app.worker.db") as store, patch("app.worker.record_event"), patch("app.worker.get_provider") as provider:
            store.get_job.return_value=job
            store.get_item.return_value=dict(original_path=str(series.path(self.source)))
            store.get_group.return_value=dict(quality="high")
            store.get_order_summary.return_value={}
            store.get_effective_settings.return_value={}
            store.update_job.side_effect=lambda key,**kw: job.update(kw)
            call=AsyncMock(return_value=ProviderResult(png("blue"),model="test",cost_usd=.04))
            provider.return_value.run=call
            worker=JobQueueWorker()
            with patch("app.worker.create_watermarked_preview",side_effect=OSError()):
                asyncio.run(worker._process_job(job["id"]))
            self.assertEqual(job["status"],"failed")
            asyncio.run(worker._process_job(job["id"]))
            self.assertEqual(job["status"],"succeeded")
            self.assertFalse((config.data_dir/"outputs/recovery.raw").exists())
            call.assert_awaited_once()

    def test_failed_metadata_write_removes_unpublished_frame(self):
        directory = series.path(self.source).parent
        before = set(directory.iterdir())
        with patch.object(Path, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            series.save(Image.new("RGB", (50, 50)), action="source")
        self.assertEqual(before, set(directory.iterdir()))

    def test_provider_errors_keep_diagnostics_private(self):
        from contextlib import redirect_stdout, redirect_stderr
        provider = get_provider("openai_gpt")
        for reason, expected in (("HTTP 401", "鉴权"), ("HTTP 429", "限流"), ("timeout", "生成请求未完成")):
            log = io.StringIO()
            error = RuntimeError(reason + " PRIVATE_VALUE")
            with self.subTest(reason=reason), redirect_stdout(log), redirect_stderr(log), patch.object(
                provider, "is_configured", return_value=True
            ), patch.object(provider, "run", AsyncMock(side_effect=error)) as call:
                response = self.client.post("/api/director/render", json=self.plan)
                self.assertEqual(response.status_code, 502)
                self.assertIn(expected, response.json()["detail"])
                self.assertNotIn("PRIVATE_VALUE", response.text + log.getvalue())
                call.assert_awaited_once()

    def test_two_real_node_contracts_and_failure_resume(self):
        self.plan.update(style="main-only",mix=dict(template_id="easy_u03",reference="secondary-only",aspects=["color"]))
        nodes=[dict(id="main",kind="ai",inputs=["source"]),
               dict(id="extra",kind="style",inputs=["main"],engine="seedream"),
               dict(id="polish",kind="detail",inputs=["extra"])]
        one,two=map(get_provider,("openai_gpt","seedream"))
        call1=AsyncMock(return_value=ProviderResult(png("yellow"),model="gpt",cost_usd=.05))
        call2=AsyncMock(side_effect=[RuntimeError("AuthenticationError PRIVATE_VALUE"),
                                     ProviderResult(png("blue"),model="sd",cost_usd=.03)])
        with patch.object(one,"is_configured",return_value=True),patch.object(two,"is_configured",return_value=True), \
             patch.object(one,"run",call1),patch.object(two,"run",call2):
            failed=self.execute(nodes,confirmed_calls=2)
            self.assertEqual(failed["status"],"failed")
            self.assertNotIn("PRIVATE_VALUE",str(failed))
            self.assertEqual(call2.await_count,1)
            run=self.execute(nodes,resume=failed["id"],confirmed_calls=1)
            self.assertEqual(run["status"],"done",run.get("error"))
            self.assertEqual(run["result"]["cost_usd"],.08)
            self.assertEqual(run["cost_usd"],.03)
            self.assertNotIn("secondary-only",call1.await_args.args[0].prompt)
            self.assertIn("secondary-only",call2.await_args.args[0].prompt)
            with Image.open(call2.await_args.args[0].input_path) as im:
                self.assertEqual(im.getpixel((2,2)),(255,255,0))
            nodes[-1]["amount"]=1.24
            rerun=self.execute(nodes,resume=run["id"],rerun="polish")
            self.assertEqual(rerun["calls"],[])
            call1.assert_awaited_once()
            self.assertEqual(call2.await_count,2)
            self.assertEqual(self.client.get("/api/director/history").json()["items"][0]["id"],rerun["result"]["id"])

    def test_order_archive_is_idempotent_and_client_delivery_excludes_rejected(self):
        oid=db.create_order("客户测试","客户",100,"")["id"]
        path=f"orders/{oid}/archive"
        ids=[self.execute()["result"]["id"] for _ in range(2)]
        self.assertEqual(self.post(path,ids=ids).json()["added"],2)
        self.assertEqual(self.post(path,ids=ids).json()["added"],0)
        other=db.create_order("同名","",0,"")["id"]
        self.assertEqual(self.post(f"orders/{other}/archive",ids=ids).status_code,409)
        order="/api/orders/"+oid
        report=self.client.post(order+"/proofs?faces=true")
        self.assertEqual(len(report.json()["rows"]),2)
        self.assertFalse(any(r.get("best") for r in report.json()["rows"]))
        tone = self.client.get(f"/api/jobs/art_{ids[0]}/match-tone?reference=art_{ids[0]}")
        self.assertEqual(tone.headers["content-type"],"image/png")
        pack = order+"/tone-pack?reference=art_"+ids[0]
        with zipfile.ZipFile(io.BytesIO(self.client.get(pack).content)) as files:
            self.assertEqual(files.namelist(),["0001.png","0002.png","report.json"])
        self.assertEqual(self.client.get(pack+"&portrait=true").status_code,422)
        approved = pack+"&approved_only=true"
        self.assertEqual(self.client.get(approved).status_code,409)
        self.client.patch("/api/jobs/art_"+ids[-1]+"/review",json={"review_status":"approved"})
        clean=self.client.get(pack+"&delivery=true&approved_only=false")
        with zipfile.ZipFile(io.BytesIO(clean.content)) as z:
            self.assertEqual(z.namelist(),["0001.png"])
            with Image.open(io.BytesIO(z.read("0001.png"))) as photo:
                self.assertFalse(photo.getexif())
        response = self.client.get(approved)
        self.assertIn("approved.zip",response.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as files:
            self.assertEqual(files.namelist(),["0001.png","report.json"])
            self.assertNotIn("基准",files.read("report.json").decode())
        self.client.patch("/api/jobs/art_"+ids[-1]+"/review",json={"review_status":"rejected"})
        self.assertEqual(self.client.get(approved).status_code,409)
        job="/api/jobs/art_"+ids[-1]
        self.assertEqual(self.client.post(job+"/retry").status_code,409)
        self.assertEqual(self.client.post(order+"/run",json={"force_rerun":True}).json()["enqueued"],0)
        self.assertEqual(self.client.post(order+"/export",json={}).status_code,400)
        self.client.patch(job+"/review",json={"review_status":"rejected"})
        self.assertEqual(self.client.post(order+"/approve-all").json()["approved"],1)
        with zipfile.ZipFile(io.BytesIO(self.client.post(order+"/export",json={}).content)) as archive:
            self.assertEqual(len(archive.namelist()),1)
            self.assertEqual(archive.read(archive.namelist()[0]),series.path(ids[0]).read_bytes())

    def test_batch_provider_timeout_is_not_retried(self):
        oid=db.create_order("timeout","",0,"")["id"]
        group=self.client.post(f"/api/orders/{oid}/groups",json={"name":"x","template_id":self.plan["template_id"]}).json()["group"]
        self.client.post("/api/groups/"+group["id"]+"/items",files={"files":("a.png",png("red"))})
        with patch.object(get_provider("openai_gpt"),"run",AsyncMock(side_effect=TimeoutError("private"))) as call:
            self.client.post(f"/api/orders/{oid}/run",json={"provider_override":"openai_gpt"})
            for _ in range(150):
                job=db.list_jobs_for_order(oid)[0]
                if job["status"]=="failed":
                    break
                time.sleep(.02)
            call.assert_awaited_once()
            self.assertEqual(job["status"],"failed")
            self.assertNotIn("private",job["error"])

    def test_sample_feedback(self):
        route="/api/studio/samples"
        key=self.client.get(route).json()["items"][0]["id"]
        self.assertEqual(self.client.put(route+"/"+key,json={"verdict":"fail"}).status_code,422)
        self.client.put(route+"/"+key,json={"verdict":"fail","notes":"核对眼睛"})
        self.assertEqual(self.client.get(route).json()["items"][0]["review"]["verdict"],"fail")

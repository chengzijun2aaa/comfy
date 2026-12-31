from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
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
from app.providers import ProviderResult
from app.control_graphs import META, build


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

    def test_quick_catalog(self):
        from app.quick import QuickRun,make_plan
        catalog=self.client.get("/api/quick/catalog").json()
        items=catalog["items"]
        self.assertEqual(len({t["code"] for t in items}),180)
        self.assertEqual(sum(t["new"] for t in items),84)
        self.assertEqual(set(catalog["groups"]),{t["group"] for t in items})
        self.assertTrue(set(catalog["featured"]).issubset({t["code"] for t in items}))
        source=self.client.post("/api/series/upload", files={"file":("test.png",_make_sample_png())}).json()["id"]
        for t in items:
            p=make_plan(QuickRun(source=source,template_id=t["id"],engine="openai_gpt"))
            self.assertTrue(p.quick)
            self.assertFalse(p.pose_image)
            if t["group"] in ("U","G","Y","I"):
                self.assertNotIn("成年女性写真",p.prompt())
        portrait_tpl=next(t for t in items if t["code"]=="S01")
        p_polished=make_plan(QuickRun(source=source,template_id=portrait_tpl["id"],engine="openai_gpt",
                                      retouch_level="polished",retouch_tags=["brighten","slim_face","slim_body"]))
        self.assertIn("去黄",p_polished.prompt())
        self.assertIn("瘦脸",p_polished.prompt())
        self.assertIn("显瘦",p_polished.prompt())
        p_raw=make_plan(QuickRun(source=source,template_id=portrait_tpl["id"],engine="openai_gpt",retouch_level="none"))
        self.assertNotIn("重点精修项",p_raw.prompt())

    def test_apparel_studio_provider_payload(self):
        import base64
        import httpx
        from app import series
        sample=_make_sample_png((48,80,161),(360,480))
        src=self.client.post("/api/series/upload",files={"file":("test.png",sample)}).json()["id"]
        settings=dict(openai_image_model="gpt-image-2.6-flare-c",openai_api_key="test-only",
                      openai_base_url="https://offline.invalid/v1")
        payload=dict(template_id="ecom_04_apparel_model_swap",source=src,engine="openai_gpt",
                     extra="保留蓝白刺绣。",retouch_level="glam",retouch_tags=["slim_face"])
        response=httpx.Response(200,json={"data":[{"b64_json":base64.b64encode(sample).decode()}]})
        with patch.object(db,"get_effective_settings",return_value=settings), \
                patch.object(httpx.AsyncClient,"post",new=AsyncMock(return_value=response)) as send:
            classic=self.client.post("/api/quick/run",json=payload)
            self.assertEqual(classic.status_code,200,classic.text)
            self.assertIn("Neutral city street",send.await_args.kwargs["data"]["prompt"])
            studio=dict(payload,apparel_mode="studio")
            result=self.client.post("/api/quick/run",json=studio)
            self.assertEqual(result.status_code,200,result.text)
            self.assertNotEqual(classic.json()["id"],result.json()["id"])
            self.assertEqual(send.await_args.args[0],"https://offline.invalid/v1/images/edits")
            data=send.await_args.kwargs["data"]
            self.assertEqual((data["model"],data["quality"],data["size"],data["n"]),
                             ("gpt-image-2.6-flare-c","medium","1024x1536","1"))
            files=send.await_args.kwargs["files"]
            self.assertEqual([name for name,_ in files],["image[]"])
            self.assertEqual(files[0][1][1],series.path(src).read_bytes())
            for text in ("保留蓝白刺绣","五金","版型","手套","裙摆","70mm","10%","adult model",
                         "fine pores","flyaways","gravity","contact shadows","CGI","一张完整照片"):
                self.assertIn(text,data["prompt"])
            for text in ("Neutral city street","Do not alter facial identity","瘦脸","保留人数"):
                self.assertNotIn(text,data["prompt"])
            self.assertTrue(self.client.post("/api/quick/run",json=studio).json()["reused"])
            bad=dict(studio,template_id="easy_g01")
            self.assertEqual(self.client.post("/api/quick/run",json=bad).status_code,422)
            self.assertEqual(send.await_count,2)
            for focus, keyword in (("face","细碎胎毛"),("fabric","黑色暗部"),("fit","膝踝"),("product","扣件数量")):
                option=dict(studio,apparel_focus=focus)
                self.assertEqual(self.client.post("/api/quick/run",json=option).status_code,200)
                self.assertIn(keyword,send.await_args.kwargs["data"]["prompt"])
                self.assertIn("保留蓝白刺绣",send.await_args.kwargs["data"]["prompt"])
                self.assertEqual(send.await_args.kwargs["files"],files)
            self.assertEqual(send.await_count,6)

    def test_quick_single_source(self):
        provider=get_provider("openai_gpt")
        im=Image.new("RGB",(192,192),"white")
        im.paste((80,15,50),(50,40,140,150))
        original=io.BytesIO()
        im.save(original,"PNG")
        source=self.client.post("/api/series/upload",files={"file":("source.png",original.getvalue())}).json()["id"]
        settings={"openai_image_model":"test-model","openai_api_key":"test-only"}
        mock=AsyncMock(return_value=ProviderResult(_make_sample_png(),model="test-model"))
        with patch.object(provider,"run",mock), patch.object(db,"get_effective_settings",return_value=settings):
            for letter in ("q","d","u","w","n","g","i"):
                with self.subTest(letter=letter):
                    payload=dict(template_id="easy_"+letter+"01",source=source,engine="openai_gpt")
                    before=mock.await_count
                    result=self.client.post("/api/quick/run",json=payload)
                    self.assertEqual(result.status_code,200,result.text)
                    req=mock.await_args.args[0]
                    self.assertFalse(req.extra_image_paths)
                    self.assertEqual(bool(req.mask_path),letter=="g")
                    if letter=="g":
                        qa=self.client.get("/api/director/result/"+result.json()["id"]).json()["qa"]
                        self.assertGreater(qa["protected"],0)
                        self.assertEqual(qa["changed_protected"],0)
                    same=self.client.post("/api/quick/run",json=payload)
                    self.assertTrue(same.json()["reused"])
                    self.assertEqual(mock.await_count,before+1)
                    self.assertEqual(self.client.post("/api/quick/run",json={**payload,"n":2}).status_code,422)

    def test_director_templates_and_graphs(self):
        catalog=self.client.get("/api/director/catalog").json()
        self.assertEqual(len(catalog["templates"]),len(templates.list_all()))
        by_code={t["code"]:t for t in catalog["templates"]}
        self.assertEqual(by_code["K01"]["flow"],"daily")
        self.assertNotIn("cardigan",by_code["K01"]["style"])
        self.assertEqual(by_code["E01"]["flow"],"product")
        self.assertEqual(by_code["P05"]["mode"],"edit")
        self.assertEqual(by_code["G01"]["keep"],[])
        self.assertIn("pose",by_code["P05"]["keep"])
        self.assertTrue(catalog["natural"])
        for g in META:
            _,flow,mode=g.split("_")
            graph=self.client.get("/api/workflows/"+g).json()["workflow"]["raw_json"]
            self.assertEqual(graph,build(flow,mode))
            self.assertEqual(sum(n["class_type"]=="SaveImage" for n in graph.values()),1)
            for n in graph.values():
                for value in n["inputs"].values():
                    if isinstance(value,list):
                        self.assertIn(value[0],graph)

    def test_free_creation_without_notes_and_local_review(self):
        photo=_make_sample_png((3,3,3),(320,240))
        source=self.client.post("/api/series/upload",files={"file":("dark.png",photo)}).json()["id"]
        body=dict(source=source,mode="auto",flow="portrait",engine="openai_gpt",ratio="4:3",
                  keep=["face","pose"])
        provider=get_provider("openai_gpt")
        mock=AsyncMock(return_value=ProviderResult(_make_sample_png(),model="free-test"))
        settings={"openai_image_model":"free-test","openai_api_key":"unused"}
        with patch.object(provider,"run",mock),patch.object(db,"get_effective_settings",return_value=settings):
            report=self.client.get("/api/director/source/"+source).json()
            self.assertEqual(report["ratio"],"4:3")
            self.assertEqual(report["metrics"]["clipped_low_pct"],100)
            self.assertIn("暗部",report["suggestion"])
            self.assertEqual(self.client.post("/api/director/draft",json=body).status_code,200)
            for invalid in ({"mask":source},{"quick":True},{"engine":"runninghub"},{"keep":["unknown"]}):
                self.assertEqual(self.client.post("/api/director/render",json={**body,**invalid}).status_code,422)
            mock.assert_not_awaited()
            result=self.client.post("/api/director/render",json=body)
            self.assertEqual(result.status_code,200,result.text)
            request=mock.await_args.args[0]
            self.assertIn("自然优化",request.prompt)
            self.assertIn("五官",request.prompt)
            self.assertNotIn("成年女性",request.prompt)
            self.assertFalse(request.extra_image_paths)
            self.assertIsNone(request.mask_path)
            detail=self.client.get("/api/director/result/"+result.json()["id"]).json()
            qa=detail["qa"]
            self.assertIn("亮度提高",qa["effects"][0])
            self.assertTrue(qa["tips"])
            self.assertEqual(qa["protected"],0)
            self.assertEqual(qa["metrics"]["sharpness"],0)
            self.assertEqual(self.client.get("/api/director/history").json()["items"][0]["source_id"],source)
            self.assertTrue(self.client.post("/api/director/render",json=detail["plan"]).json()["reused"])
            self.assertEqual(self.client.get("/api/director/progress").status_code,200)
            for wm_style in ("diagonal","corner","frame"):
                wm_res=self.client.get(f"/api/director/result/{result.json()['id']}/watermark?style={wm_style}&text=TestWM&opacity=0.35")
                self.assertEqual(wm_res.status_code,200)
                self.assertGreater(len(wm_res.content),500)
            for cmp_mode in ("side_by_side","xhs_cover"):
                cmp_res=self.client.get(f"/api/director/result/{result.json()['id']}/compare?mode={cmp_mode}")
                self.assertEqual(cmp_res.status_code,200)
                self.assertGreater(len(cmp_res.content),500)
            mock.assert_awaited_once()

    def test_free_references_and_restore(self):
        def upload():
            return self.client.post("/api/series/upload",files={"file":("sample.png",_make_sample_png())}).json()["id"]
        source,pose,outfit,scene=[upload() for _ in range(4)]
        provider=get_provider("seedream")
        mock=AsyncMock(return_value=ProviderResult(_make_sample_png()))
        with patch.object(provider,"run",mock),patch.object(provider,"is_configured",return_value=True):
            for refs in (dict(scene_image=scene),dict(outfit_image=outfit,scene_image=scene),
                         dict(pose_image=pose,outfit_image=outfit,scene_image=scene)):
                body=dict(flow="daily",mode="auto",engine="seedream",source=source,style="海边日落",
                          keep=["background","pose"],**refs)
                res=self.client.post("/api/director/render",json=body)
                self.assertEqual(res.status_code,200,res.text)
                req=mock.await_args.args[0]
                self.assertEqual([f.stem for f in req.extra_image_paths],list(refs.values()))
                self.assertIn(f"第{len(refs)+1}张只参考背景",req.prompt)
                self.assertNotIn("原背景",req.prompt)
                self.assertIn("海边日落",req.prompt)
                self.assertEqual("姿势与身体朝向" in req.prompt,"pose_image" not in refs)
            archive=self.client.post("/api/director/pack",json=body)
            restored=self.client.post("/api/director/unpack",files={"file":("recipe.zip",archive.content)}).json()
            self.assertEqual(restored["mode"],"auto")
            self.assertEqual(restored["keep"],body["keep"])
            for role in ["source",*refs]:
                self.assertNotEqual(restored[role],body[role])
            self.assertEqual(mock.await_count,3)

    def test_two_preset_workflow_preview_render_and_pack(self):
        items={t["code"]:t for t in self.client.get("/api/director/catalog").json()["templates"]}
        self.assertTrue(all(t["reference"] for t in items.values()))
        main,other=items["Q01"],items["F06"]
        mix=dict(template_id=other["id"],reference=other["reference"],strength="strong",aspects=["color"])
        body=dict(flow="portrait",mode="auto",engine="seedream",template_id=main["id"],
                  style=main["style"],ratio="3:4",keep=["face"],mix=mix)
        mock=AsyncMock(return_value=ProviderResult(_make_sample_png(),model="mixed-test"))
        provider=get_provider("seedream")
        with patch.object(provider,"run",mock),patch.object(provider,"is_configured",return_value=True):
            preview=self.client.post("/api/director/preview-plan",json=body).json()["prompt"]
            self.assertIn(main["style"],preview)
            self.assertIn(other["reference"],preview)
            self.assertIn("仅借用第二套的色调",preview)
            self.assertIn("以第二套为主",preview)
            for params in (dict(template_id=main["id"]),dict(aspects=[]),dict(aspects=["face"]),dict(aspects=["scene"])):
                invalid={**body,"keep":["background"],"mix":{**mix,**params}}
                self.assertEqual(self.client.post("/api/director/preview-plan",json=invalid).status_code,422)
            graph={**body,"engine":"runninghub","mode":"compose","seed":789,"steps":31}
            info=self.client.post("/api/director/preview-plan",json=graph).json()
            self.assertEqual(info["nodes"]["11"]["inputs"]["text"],info["prompt"])
            self.assertEqual(info["nodes"]["40"]["inputs"]["seed"],789)
            self.assertEqual(info["nodes"]["40"]["inputs"]["steps"],31)
            source=self.client.post("/api/series/upload",files={"file":("test.png",_make_sample_png())}).json()["id"]
            body["source"]=source
            archive=self.client.post("/api/director/pack",json=body)
            restored=self.client.post("/api/director/unpack",files={"file":("mix.zip",archive.content)}).json()
            self.assertEqual(restored["mix"],mix)
            mock.assert_not_awaited()
            result=self.client.post("/api/director/render",json=restored)
            self.assertEqual(result.status_code,200,result.text)
            mock.assert_awaited_once()
            self.assertEqual(mock.await_args.args[0].prompt,preview)
            detail=self.client.get("/api/director/result/"+result.json()["id"]).json()
            self.assertEqual(detail["plan"]["mix"],mix)
            self.assertEqual(detail["qa"]["mix"]["aspects"],["色调"])
            self.assertEqual(self.client.get("/api/director/history").json()["items"][0]["mix_id"],other["id"])

    def test_director_six_routes_use_one_api_call_and_protect_pixels(self):
        def upload(data,mask=False):
            return self.client.post("/api/series/upload?mask="+str(mask).lower(),
                                    files={"file":("test.png",data)}).json()["id"]
        original=upload(_make_sample_png())
        selection=Image.new("L",(320,240))
        selection.paste(255,(0,0,160,240))
        buf=io.BytesIO()
        selection.save(buf,"PNG")
        mask=upload(buf.getvalue(),True)
        for name in META:
            _,flow,mode=name.split("_")
            human=mode=="compose" and flow!="product"
            body=dict(flow=flow,mode=mode,source=original,engine="openai_gpt",edge=3,light=1.1)
            provider=get_provider("openai_gpt")
            mocked=AsyncMock(return_value=ProviderResult(_make_sample_png((50,100,200)),model="offline-test"))
            with self.subTest(name=name), patch.object(provider,"run",mocked), patch.object(provider,"is_configured",return_value=True):
                self.assertEqual(self.client.post("/api/director/render",json=body).status_code,422)
                body.update({"pose_image":original,"outfit_image":original} if human else {"mask":mask})
                self.assertEqual(self.client.post("/api/director/draft",json=body).status_code,200)
                package=self.client.post("/api/director/pack",json=body)
                with zipfile.ZipFile(io.BytesIO(package.content)) as z:
                    self.assertIn("recipe.json",z.namelist())
                    self.assertNotIn(b"api_key",z.read("recipe.json"))
                restored=self.client.post("/api/director/unpack",files={"file":("backup.zip",package.content)})
                self.assertEqual(restored.status_code,200,restored.text)
                self.assertNotEqual(restored.json()["source"],original)
                self.assertEqual(restored.json()["mode"],mode)
                self.assertEqual(self.client.post("/api/director/draft",json=restored.json()).status_code,200)
                mocked.assert_not_awaited()
                result=self.client.post("/api/director/render",json=body)
                self.assertEqual(result.status_code,200,result.text)
                mocked.assert_awaited_once()
                request=mocked.await_args.args[0]
                if human:
                    self.assertEqual(len(request.extra_image_paths),2)
                else:
                    self.assertIsNotNone(request.mask_path)
                    qa=self.client.get("/api/director/result/"+result.json()["id"]).json()["qa"]
                    self.assertEqual(qa["protected"],160*240)
                    self.assertEqual(qa["changed_protected"],0)
                    self.assertGreater(qa["changed_total"],0)

    def test_director_runninghub_bindings(self):
        originals=[self.client.post("/api/series/upload",files={"file":("test.png",_make_sample_png())}).json()["id"] for i in range(4)]
        body=dict(flow="portrait",mode="compose",engine="runninghub",source=originals[0],pose_image=originals[1],
                  outfit_image=originals[2],scene_image=originals[3],workflow_id="1234",seed=4242,face=.75,pose=.83)
        provider=get_provider("runninghub")
        mocked=AsyncMock(return_value=ProviderResult(_make_sample_png()))
        with patch.object(provider,"run",mocked),patch.object(provider,"is_configured",return_value=True):
            self.assertEqual(self.client.post("/api/director/render",json=body).status_code,200)
            req=mocked.await_args.args[0]
            self.assertEqual(len(set(req.graph_images.values())),4)
            bindings={(b.node_id,b.field_name):b.literal_value for b in req.template.runninghub.bindings}
            self.assertEqual(bindings["40","seed"],4242)
            self.assertEqual(bindings["21","weight"],.75)
            self.assertEqual(bindings["28","strength"],.83)
            same=self.client.post("/api/director/render",json=body)
            self.assertTrue(same.json()["reused"])
            mocked.assert_awaited_once()

    def test_series(self):
        def upload(data, suffix=""):
            res = self.client.post("/api/series/upload"+suffix, files={"file": ("test.png", data)})
            self.assertEqual(res.status_code, 200, res.text)
            return res.json()["id"]

        def frame(action, parent, **args):
            res = self.client.post("/api/series/frame", json=dict(action=action, parent=parent, **args))
            self.assertEqual(res.status_code, 200, res.text)
            return res.json()

        def image(key):
            return Image.open(io.BytesIO(self.client.get("/api/series/image/"+key).content))

        source = upload(_make_sample_png())
        mask = Image.new("L", (100, 100))
        mask.paste(255, (0, 0, 50, 50))
        buf = io.BytesIO()
        mask.save(buf, "PNG")
        mask_id = upload(buf.getvalue(), "?mask=true")
        for flow in ("portrait", "daily", "product"):
            with self.subTest(flow=flow):
                recipe = dict(flow=flow, style="测试", scene="窗边", framing="近景", outfit="无")
                base = frame("preview", source, recipe=recipe)
                shot = frame("shot", base["id"], direction="侧面", recipe={**recipe, "style":"覆盖"})
                self.assertEqual(shot["recipe"]["style"], "测试")
                self.assertEqual(shot["source"], source)
                repaired = frame("repair", shot["id"], direction="提亮", mask=mask_id)
                before, after = image(shot["id"]), image(repaired["id"])
                self.assertEqual(before.getpixel((-1,-1)), after.getpixel((-1,-1)))
                self.assertNotEqual(before.getpixel((0,0)), after.getpixel((0,0)))
                large = frame("upscale", repaired["id"])
                self.assertEqual(large["width"], after.width*2)
                res = self.client.post("/api/series/export", json={"ids":[large["id"], base["id"]]})
                with zipfile.ZipFile(io.BytesIO(res.content)) as archive:
                    history = json.loads(archive.read("parameters.json"))["history"]
                    self.assertEqual(history[shot["id"]]["parent"], base["id"])
                    self.assertIn("masks/"+mask_id+".png", archive.namelist())
        self.assertEqual(self.client.post("/api/series/frame", json={"action":"shot","parent":source}).status_code,422)

    def test_01_static_and_health(self) -> None:
        r_index = self.client.get("/")
        self.assertEqual(r_index.status_code, 200)
        self.assertIn("AI 视觉工坊", r_index.text)
        self.assertIn('rel="icon"', r_index.text)
        self.assertEqual(self.client.get("/favicon.ico").status_code, 204)

        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        data = r_health.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["templates_count"], 180)

    def test_02_category_tree_cascading_filters_and_menu(self) -> None:
        r_tree = self.client.get("/api/templates/tree")
        self.assertEqual(r_tree.status_code, 200)
        tree = r_tree.json()["tree"]
        self.assertEqual(len(tree), 8)
        self.assertEqual(tree[0]["id"], "pro_photo")
        cat_counts = {c["id"]: c["count"] for c in tree}
        self.assertEqual(cat_counts["pro_photo"], 46)
        self.assertEqual(cat_counts["cosplay"], 16)
        self.assertEqual(cat_counts["portrait"], 46)
        self.assertEqual(cat_counts["scene_vfx"], 16)
        self.assertEqual(cat_counts["commercial_portrait"], 24)
        self.assertEqual(cat_counts["ecommerce"], 13)
        self.assertEqual(cat_counts["local_biz"], 16)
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

        # Menu text export (featured concise by default, full catalog via ?scope=all)
        r_menu = self.client.get("/api/templates/menu-text")
        self.assertEqual(r_menu.status_code, 200)
        feat_text = r_menu.json()["text"]
        self.assertIn("精选 32 款", feat_text)
        self.assertIn("C01 仙侠御剑云海流光", feat_text)
        r_menu_all = self.client.get("/api/templates/menu-text?scope=all")
        self.assertEqual(r_menu_all.status_code, 200)
        text = r_menu_all.json()["text"]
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
            json={"values": {"openai_api_key": "stub-only-1234567890-for-tests"}},
        )
        self.assertEqual(r_put.status_code, 200)
        items = {x["key"]: x for x in r_put.json()["items"]}
        self.assertTrue(items["openai_api_key"]["configured"])
        self.assertIn("****", items["openai_api_key"]["value"])
        self.assertNotIn("1234567890", items["openai_api_key"]["value"])

        self.client.put("/api/settings", json={"values": {"openai_api_key": items["openai_api_key"]["value"]}})
        self.assertEqual(db.get_effective_settings()["openai_api_key"], "stub-only-1234567890-for-tests")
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

        endpoint=f"/api/orders/{oid}/pk"
        request=dict(group_id=gid,providers=["mock","openai_gpt"],quality="medium")
        with patch.object(db,"get_effective_settings",return_value={"openai_api_key":"test","openai_flat_cost_cny":"1.25"}):
            quote=self.client.post(endpoint+"/estimate",json=request).json()
            self.assertEqual(quote["total"],1.25)
            models=["gpt-image-2.6-sunburst","gpt-image-2.5-flare"]
            pair={**request,"providers":["openai_gpt@"+m for m in models]}
            data=self.client.post(endpoint+"/estimate",json=pair).json()
            self.assertEqual([line["model"] for line in data["lines"]],models)
            self.assertEqual(data["total"],2.50)
            self.assertEqual(self.client.post(endpoint,json={**pair,"budget_cny":5,"quote_id":quote["quote_id"]}).status_code,409)
            quote=self.client.post(endpoint+"/estimate",json=request).json()
            self.assertEqual(self.client.post(endpoint,json={**request,"budget_cny":1,"quote_id":quote["quote_id"]}).status_code,409)
            self.assertEqual(self.client.post(endpoint,json={**request,"budget_cny":2,"quote_id":quote["quote_id"]}).status_code,409)
            self.assertEqual(self.client.post(endpoint,json=request).status_code,409)
            self.assertEqual(self.client.post(endpoint+"/estimate",json={**request,"item_ids":[]}).status_code,422)
            self.assertEqual(db.list_jobs_for_order(oid),[])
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

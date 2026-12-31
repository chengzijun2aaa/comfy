"""Optional browser smoke test. Run from repository root with Playwright installed."""
import os

import socket
import subprocess
import sys
import tempfile
import time
import httpx
from playwright.sync_api import sync_playwright, expect


def smoke(board=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        process = subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--port",str(port),"--log-level","error"],
                                   env=dict(os.environ, STUDIO_DATA_DIR=tmp))
        try:
            for _ in range(50):
                try:
                    if httpx.get(url+"/api/health", trust_env=False).is_success:
                        break
                except httpx.HTTPError:
                    time.sleep(.2)
            browser = pw.chromium.launch(args=["--disable-gpu","--renderer-process-limit=2"],channel=os.getenv("TEST_BROWSER","chrome"))
            page = browser.new_context().new_page()
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: print("PAGE",e))
            page.on("response",lambda r: print(r.status,r.url) if r.status>=400 else None)
            if "--race" in sys.argv:
                from race_flow import check_race
                check_race(page,url)
                browser.close()
                return
            page.goto(url+"/#director",wait_until="domcontentloaded",timeout=30000)
            field = page.locator("#dc-request")
            expect(field).to_be_enabled()
            if "--apparel" in sys.argv:
                page.locator('[data-view="quick"]').click()
                page.locator("#q-search").fill("E04")
                page.locator('[data-id="ecom_04_apparel_model_swap"] .pick').click()
                calls=[]
                page.on("request",lambda r:calls.append(r) if r.url.endswith("/api/quick/run") else None)
                mode=page.locator("#q-apparelMode")
                expect(mode).to_be_visible()
                expect(mode).to_have_value("studio")
                expect(page.locator("#q-person")).to_be_hidden()
                page.locator("#q-engine").select_option("mock")
                page.locator("#q-file").set_input_files("web/samples/coffee.png")
                expect(page.locator("#q-generate")).to_be_enabled()
                with page.expect_response("**/api/quick/run") as sent:
                    page.locator("#q-generate").click()
                assert sent.value.request.post_data_json["apparel_mode"]=="studio"
                assert sent.value.request.post_data_json["engine"]=="mock"
                expect(page.locator("#q-modal")).to_be_visible()
                expect(page.locator("#q-fitReview")).to_be_visible()
                expect(page.locator(".rs-sbs-grid")).to_be_visible()
                page.locator('[data-rsmode="loupe"]').click()
                page.locator('#rs-stage [data-zoom="3.5"]').click()
                panes=page.locator("[data-loupe]")
                images=panes.locator("img")
                expect(images.first).to_be_visible()
                page.wait_for_function("Array.from(document.querySelectorAll('[data-loupe] img')).every(i=>i.naturalWidth)")
                def origins():
                    return images.evaluate_all("items=>items.map(i=>i.style.transformOrigin)")
                start=origins()
                box=panes.first.bounding_box()
                x,y=box["x"]+box["width"]/2,box["y"]+box["height"]/2
                page.mouse.move(x,y)
                page.mouse.down()
                page.mouse.move(x,y+28,steps=4)
                page.mouse.up()
                moved=origins()
                assert moved[0]!=start[0] and moved[1]==start[1]
                panes.last.press("ArrowUp")
                assert origins()[0]==moved[0] and origins()[1]!=moved[1]
                page.locator("[data-center]").click()
                assert origins()==start
                assert len(calls)==1
                page.locator('[data-fix="face"]').click()
                expect(mode).to_have_value("studio")
                expect(page.locator("#q-apparelFocus")).to_have_value("face")
                expect(page.locator("#q-status")).to_contain_text("尚未生成")
                assert len(calls)==1
                with page.expect_response("**/api/quick/run") as retry:
                    page.locator("#q-generate").click()
                assert retry.value.request.post_data_json["apparel_focus"]=="face"
                assert retry.value.request.post_data_json["source"]==sent.value.request.post_data_json["source"]
                page.locator("#q-reuse").click()
                expect(page.locator("#q-apparelFocus")).to_have_value("face")
                assert len(calls)==2
                mode.select_option("classic")
                expect(page.locator("#q-apparelHint")).to_contain_text("原版")
                page.locator("#q-search").fill("S01")
                page.locator("#q-list .pick").first.click()
                expect(mode).to_be_hidden()
                # Only simulate a configured channel. Block all generation requests.
                catalog=page.request.get(url+"/api/quick/catalog").json()
                catalog["engines"].append(dict(id="offline-demo",configured=True,label="离线确认测试"))
                page.route("**/api/quick/catalog",lambda route:route.fulfill(json=catalog))
                page.route("**/api/quick/run",lambda route:route.abort())
                page.locator('[data-view="quick"]').click()
                page.locator("#q-engine").select_option("offline-demo")
                page.locator("#q-search").fill("E04")
                page.locator('[data-id="ecom_04_apparel_model_swap"] .pick').click()
                mode.select_option("studio")
                page.locator("#q-apparelFocus").select_option("fabric")
                page.locator("#q-generate").click()
                expect(page.locator("#sc-message")).to_contain_text("面料、手套与光线")
                expect(page.locator("#sc-message")).to_contain_text("仅发送一张服装原图")
                page.keyboard.press("Escape")
                expect(page.locator("#q-generate")).to_be_enabled()
                assert len(calls)==2
                print("Apparel studio OK")
                browser.close()
                return
            if "--batch" in sys.argv:
                import zipfile,io,json
                from PIL import Image
                page.locator("#dc-board").click()
                page.locator("[data-look=mono]").click()
                page.locator("#eb-original summary").click()
                page.locator("#eb-batchFiles").set_input_files(["web/samples/coffee.png","web/samples/camera.png"])
                expect(page.locator("#eb-batchInfo")).to_contain_text("已选 2 张")
                page.once("dialog",lambda d:d.accept())
                with page.expect_download() as event:
                    page.locator("#eb-batch").click()
                expect(page.locator("#eb-batchInfo")).to_contain_text("已导出 2 张，失败 0 张")
                expect(page.locator("#eb-batch")).to_be_disabled()
                with zipfile.ZipFile(event.value.path()) as archive:
                    assert archive.namelist()==["001.png","002.png"]
                    with Image.open(io.BytesIO(archive.read("001.png"))) as image:
                        assert len(set(image.getpixel((40,40))))==1
                print("Local batch OK")
                browser.close()
                return
            if "--full" in sys.argv:
                from PIL import Image
                from pathlib import Path
                file=Path(tmp)/"wide.png"
                wide=Image.new("RGB",(4096,384),(120,60,40))
                wide.paste("white",(0,0,1024,384))
                wide.paste("black",(1024,0,2048,384))
                wide.save(file)
                page.locator("#dc-board").click()
                page.locator("#eb-file").set_input_files(file)
                expect(page.locator("#eb-full")).to_be_enabled()
                expect(page.locator("#eb-size")).to_contain_text("3072 × 288")
                page.locator("#eb-warn").check()
                expect(page.locator("#eb-stats")).to_contain_text("红色近白 25.0%")
                expect(page.locator("#eb-stats")).to_contain_text("蓝色近黑 25.0%")
                page.locator('[data-zoom="4"]').click()
                assert page.locator("#eb-beforeMask").bounding_box()==page.locator("#eb-before").bounding_box()
                page.locator("[data-look=mono]").click()
                expect(page.locator("#eb-full")).to_be_enabled()
                with page.expect_download() as event:
                    page.locator("#eb-full").click()
                with Image.open(event.value.path()) as out:
                    assert out.size==(4096,384)
                    assert out.getpixel((100,100))==(255,255,255)
                    assert len(set(out.getpixel((1200,100))))==1
                    assert len(set(out.getpixel((3000,100))))==1
                page.locator("#eb-exit").click()
                page.locator("#dc-board").click()
                expect(page.locator("#eb-save")).to_be_enabled()
                expect(page.locator("#eb-full")).to_be_disabled()
                print("Original resolution OK")
                browser.close()
                return
            if "--pack" in sys.argv:
                import re, zipfile
                with httpx.Client(base_url=url+"/api/",trust_env=False) as client:
                    with open("web/samples/coffee.png","rb") as sample:
                        source=client.post("series/upload",files={"file":sample}).raise_for_status().json()["id"]
                    order=client.post("orders",json={"name":"离线试片"}).raise_for_status().json()["order"]["id"]
                    ids=[client.post("director/local",json=dict(source=source,mode="edit",
                        flow="daily",engine="mock",light=level)).raise_for_status().json()["id"] for level in (1,1.05)]
                    client.post(f"studio/orders/{order}/archive",json={"ids":ids}).raise_for_status()
                    other=client.post("orders",json={"name":"延迟订单"}).raise_for_status().json()["order"]["id"]
                    detail=client.get("orders/"+other).raise_for_status().json()
                    delayed=[]
                    page.route(url+"/api/orders/"+other,lambda route:delayed.append(route))
                    page.locator('[data-view="orders"]').click()
                    with page.expect_request(url+"/api/orders/"+other):
                        page.locator(f'[data-oid="{other}"]').click()
                    expect(page.locator("#order-workspace")).to_contain_text("正在读取订单")
                    page.locator(f'[data-oid="{order}"]').click()
                    title=page.locator("#order-workspace h1")
                    expect(title).to_contain_text("离线试片")
                    with page.expect_response(url+"/api/orders/"+other):
                        delayed[0].fulfill(json=detail)
                    page.wait_for_load_state("networkidle")
                    expect(title).to_contain_text("离线试片")
                    page.locator(f'[data-oid="{order}"]').click()
                    page.locator("#proof-order").click()
                    page.locator("[data-base]").first.click()
                    expect(page.locator("[data-count]")).to_contain_text("暂无已通过")
                    expect(page.locator("[data-tone]")).to_be_hidden()
                    page.locator("[data-approved]").uncheck()
                    expect(page.locator("[data-count]")).to_contain_text("含待审 2 张")
                    expect(page.locator("[data-portrait]")).to_have_attribute("href",re.compile("approved_only=false&delivery=false&portrait=true"))
                    expect(page.locator("[data-clean]")).to_be_disabled()
                    page.locator("[data-approved]").check()
                    expect(page.locator("[data-clean]")).to_be_checked()
                    client.patch("jobs/art_"+ids[1]+"/review",json={"review_status":"approved"}).raise_for_status()
                    page.locator("[data-run]").click()
                    expect(page.locator("[data-count]")).to_contain_text("本组导出 1 张")
                    with page.expect_download() as event:
                        page.locator("[data-tone]").click()
                    assert event.value.suggested_filename=="studio-delivery.zip"
                    with zipfile.ZipFile(event.value.path()) as z:
                        assert z.namelist()==["0001.png"]
                print("Approved pack OK")
                browser.close()
                return
            if "--compute" in sys.argv:
                page.locator('[data-view="settings"]').click()
                device=page.locator("#se-device")
                expect(device).to_be_visible()
                if device.locator("option").count()>1:
                    expect(page.locator("#se-check")).to_be_disabled()
                    device.select_option(index=1)
                    page.locator("#se-check").click()
                    expect(page.locator("#se-result")).to_contain_text("三项自检通过")
                    expect(page.locator("#se-checks li")).to_have_count(3)
                    assert httpx.get(url+"/api/compute",trust_env=False).json()["device"]=="cpu"
                    page.locator("#se-apply").click()
                    expect(page.locator("#se-result")).to_contain_text("自检通过")
                page.locator('[data-view="director"]').click()
                page.locator("#dc-board").click()
                page.locator("#eb-file").set_input_files("web/samples/camera.png")
                expect(page.locator("#eb-save")).to_be_enabled()
                page.locator("#eb-skin").press("End")
                expect(page.locator("#eb-status")).to_contain_text("已局部柔化")
                with page.expect_response("**/api/director/local") as saved:
                    page.locator("#eb-save").click()
                assert saved.value.json()["plan"]["skin"]==1
                print("Compute OK",httpx.get(url+"/api/compute",trust_env=False).json()["last"])
                browser.close()
                return
            if "--auto" in sys.argv:
                page.locator("#dc-board").click()
                page.locator("#eb-wish").fill("日系，提亮10%，清晰一点")
                page.locator("#eb-example").click()
                expect(page.locator("#eb-auto")).to_be_enabled()
                with page.expect_response(lambda r:r.url.endswith("/studio/runs") and r.request.method=="POST") as started:
                    page.locator("#eb-auto").click()
                graph=started.value.request.post_data_json
                assert graph["confirmed_calls"]==0
                assert [n["kind"] for n in graph["nodes"]]==["tone","detail"]
                expect(page.locator("#easy-board")).to_be_hidden()
                expect(page.locator("#pipe-status")).to_contain_text("完成")
                print("Auto OK")
                browser.close()
                return
            if "--easy" in sys.argv:
                page.locator("#dc-board").click()
                page.locator("#eb-example").click()
                expect(page.locator("#eb-save")).to_be_enabled()
                viewport = page.locator("#eb-window")
                result = page.locator("#eb-result")
                before = page.locator("#eb-before")
                def zoom(mode):
                    page.locator(f'[data-zoom="{mode}"]').click()
                zoom("pixel")
                expect(page.locator("#eb-scale")).to_have_text("100%")
                assert result.bounding_box()["width"] == result.evaluate("img => img.naturalWidth")
                zoom("4")
                area = viewport.bounding_box()
                x,y = area["x"]+area["width"]/2,area["y"]+area["height"]/2
                left = result.bounding_box()["x"]
                page.mouse.move(x,y)
                page.mouse.down()
                page.mouse.move(x+60,y+30,steps=5)
                page.mouse.up()
                assert abs(result.bounding_box()["x"]-left-60)<1
                assert result.bounding_box()==before.bounding_box()
                viewport.press("ArrowRight")
                position = result.bounding_box()["x"]
                assert abs(position-left-28)<1
                page.locator("[data-look=mono]").click()
                expect(page.locator("#eb-save")).to_be_enabled()
                assert abs(result.bounding_box()["x"]-position)<1
                assert result.bounding_box()==before.bounding_box()
                viewport.dblclick()
                expect(page.locator('[data-zoom="fit"]')).to_have_attribute("aria-pressed","true")
                page.set_viewport_size({"width":390,"height":844})
                zoom("2")
                assert result.bounding_box()==before.bounding_box()
                assert page.locator("#eb-zoom").bounding_box()["width"]<=390
                page.set_viewport_size({"width":1280,"height":720})
                expect(page.locator("#eb-save")).to_be_enabled()
                page.locator("#eb-strength").press("Home")
                expect(page.locator("#eb-power")).to_have_text("0%")
                page.locator("#eb-reset").click()
                expect(page.locator("#eb-strength")).to_have_value("100")
                expect(page.locator("#eb-save")).to_be_enabled()
                page.locator("#eb-light").press("ArrowRight")
                page.locator("#eb-light").press("ArrowRight")
                expect(page.locator("#eb-save")).to_be_enabled()
                import json
                page.locator("#eb-styles summary").click()
                with page.expect_download() as style:
                    page.locator("#eb-exportStyle").click()
                data=style.value.path().read_bytes()
                assert json.loads(data)==dict(format="studio-local-style-v1",look="mono",strength=100,brightness=2,skin=0)
                page.locator("#eb-reset").click()
                page.locator("[data-look=film]").click()
                picker=page.locator("#eb-styleFile")
                picker.set_input_files(dict(name="style.json",mimeType="application/json",buffer=data))
                expect(page.locator("#eb-styleInfo")).to_contain_text("已套用")
                expect(page.locator("#eb-light")).to_have_value("2")
                expect(page.locator("[data-look=mono]")).to_have_attribute("aria-pressed","true")
                picker.set_input_files(dict(name="invalid.json",mimeType="application/json",buffer=b"{}"))
                expect(page.locator("#eb-styleInfo")).to_contain_text("当前参数未变")
                for split in ("100","0","50"):
                    page.locator(f'[data-split="{split}"]').click()
                    expect(page.locator("#eb-slider input")).to_have_value(split)
                page.locator("#eb-slider input").press("ArrowLeft")
                with page.expect_response("**/api/director/local") as saved:
                    page.locator("#eb-save").click()
                assert saved.value.ok and saved.value.json()["plan"]["color"]==0
                assert saved.value.json()["plan"]["light"]==1.04
                assert "zoom" not in saved.value.request.post_data_json
                print("Easy board OK")
                browser.close()
                return
            page.locator("#dc-file-source").set_input_files("web/samples/coffee.png")
            expect(page.locator("#dc-review")).to_be_visible()
            expect(field).to_be_enabled()
            if board:
                from board_flow import check_board
                check_board(page,tmp)
                browser.close()
                return
            for sentence in ("提亮10%，稍微暖一点","再降低饱和度5%","背景换成日落海边"):
                field.fill(sentence)
                page.locator("#dc-ask").click()
                expect(field).to_have_value("")
            expect(page.locator("#dc-helpPreview")).to_be_visible()
            page.locator("#dc-sendHelp").click()
            expect(page.locator("#dc-notes")).to_have_value("背景换成日落海边")
            page.locator("#dc-backHelp").click()
            expect(page.locator("#dc-sendHelp")).to_be_hidden()
            with page.expect_response("**/api/director/local") as saved:
                page.locator("#dc-saveHelp").click()
            assert saved.value.ok, saved.value.text()
            recipe = saved.value.json()["plan"]
            assert recipe["light"]==1.1 and recipe["color"]==.95 and recipe["warmth"]==.04,recipe
            print("Assistant browser smoke OK")
            browser.close()
        finally:
            process.terminate()
            process.wait()


if __name__=="__main__":
    smoke("--board" in sys.argv)

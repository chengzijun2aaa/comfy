"""Run with python tests/smoke_assistant.py --board."""
import os
from pathlib import Path
from playwright.sync_api import expect


def check_board(page, tmp):
    at = page.locator
    def act(name):
        at(f'#studio-board [data-act="{name}"]').click()

    def drag(start, end):
        a, b = start.bounding_box(), end.bounding_box()
        page.mouse.move(a['x']+a['width']/2,a['y']+a['height']/2)
        page.mouse.down()
        page.mouse.move(b['x']+b['width']/2,b['y']+b['height']/2,steps=10)
        page.mouse.up()

    at('#dc-board').click()
    at('#eb-pro').click()
    at('[data-grade=mono]').click()
    expect(at('[data-id=tone] input[data-key=color]')).to_have_value('0')
    at('[data-id=source] header').click()
    at('#bd-open-styles').click()
    at('#bd-search').fill('Q01')
    at('#bd-matches button').first.click()
    expect(at('.bd-style').last).to_contain_text('Q01')
    at('#bd-templates').select_option("local")
    base=at('[data-id="base"]')
    fine=at('[data-id="fine"]')
    start=base.bounding_box()
    page.mouse.move(start['x']+60,start['y']+15)
    page.mouse.down()
    page.mouse.move(start['x']+90,start['y']+55,steps=5)
    page.mouse.up()
    assert base.bounding_box()['y'] > start['y']+20
    act('undo')
    act('redo')
    drag(fine.locator('[data-out]'),base.locator('[data-in]'))
    expect(at('#bd-status')).to_contain_text('循环')
    drag(at('[data-id=source] [data-out]'),fine.locator('[data-in]'))
    expect(at('#bd-status')).to_contain_text('1 细节锐化')
    act('undo')
    fine.locator('header').click()
    at('[data-add=blend]').click()
    act('fit')
    blend=at('#bd-cards article').last
    drag(base.locator('[data-out]'),blend.locator('[data-in="1"]'))
    expect(at('#bd-status')).to_contain_text('3 双路融合')
    at('[data-add=ai]').click()
    act('fit')
    at('#bd-cards article').nth(3).locator('header').click()
    act('minus')
    at('[data-id="base"] input[data-key=amount]').fill("1.12")
    at('[data-id="base"] input[data-key=amount]').press("Tab")
    at('#bd-cards article').nth(3).locator('header').click()
    act('layout')
    if os.getenv('BOARD_SCREEN'):
        page.screenshot(path=os.environ['BOARD_SCREEN'])
    with page.expect_download() as download:
        act('export')
    path=Path(tmp)/'board.json'
    download.value.save_as(path)
    at('#bd-templates').select_option('local')
    at('#bd-file').set_input_files(path)
    expect(at('#bd-cards article')).to_have_count(5)
    page.once("dialog",lambda d:d.accept("自然精修"))
    act("store")
    expect(at("#bd-library option").last).to_have_text("自然精修")
    page.reload()
    at('#dc-board').click()
    at('#eb-pro').click()
    expect(at('#bd-cards article')).to_have_count(5)
    at('#bd-photo').set_input_files("web/samples/coffee.png")
    expect(at('#bd-status')).to_contain_text("主图已载入")
    at('#bd-library').select_option("0")
    expect(at('#bd-cards article')).to_have_count(5)
    with page.expect_response(lambda r: r.url.endswith("/api/studio/runs") and r.request.method=="POST",timeout=7000) as run:
        act('run')

    req=run.value.request.post_data_json
    assert [n['kind'] for n in req['nodes']]==['tone','detail','blend'],req
    assert req['nodes'][0]['amount']==1.12
    assert req['confirmed_calls']==0 and run.value.ok
    expect(at('#pipe-status')).to_contain_text('完成',timeout=20000)
    print('Canvas browser smoke OK')

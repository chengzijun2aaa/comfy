"""Run with python tests/smoke_assistant.py --race in an isolated workspace."""
from pathlib import Path
import httpx
from playwright.sync_api import expect


def check_race(page,url):
    with httpx.Client(base_url=url,trust_env=False) as client:
        oid=client.post('/api/orders',json=dict(name='Test race')).json()['order']['id']
        gid=client.post(f'/api/orders/{oid}/groups',json=dict(name='Test',template_id='cos_07_ice_crystal_magic')).json()['group']['id']
        pic=Path('web/samples/coffee.png').read_bytes()
        client.post(f'/api/groups/{gid}/items',files=[('files',(f'{n}.png',pic,'image/png')) for n in (1,2)]).raise_for_status()
    page.goto(url+'/#orders',wait_until="domcontentloaded")
    at=page.locator
    at('[data-view="orders"]').first.click()
    at('[data-pk-group]').first.click()
    for box in at('#race-form input[value=mock]').all():
        box.check()
    expect(at('#race-detail')).to_contain_text('共 2 次')
    at('#race-budget').fill('0')
    page.once('dialog',lambda d:d.accept())
    with page.expect_response(lambda r:r.url.endswith('/pk')) as response:
        at('#modal-footer button:last-child').click()
    assert response.value.json()['enqueued']==2
    expect(at('[data-compare-item]')).to_have_count(1,timeout=20000)
    at('[data-compare-item]').click()
    expect(at('[data-side] img')).to_have_count(2)
    page.once('dialog',lambda d:d.accept())
    at('[data-side="1"] button').click()
    expect(at('#modal-backdrop')).to_be_hidden()
    at('#btn-share-order').click()
    expect(at('[data-proof]')).to_have_count(1)
    with httpx.Client(base_url=url,trust_env=False) as client:
        token=client.post(f"/api/orders/{oid}/share",json={}).json()["share"]["token"]
    proof=page.context.new_page()
    proof.goto(url+'/share/'+token)
    expect(proof.locator('.card img')).to_have_count(1)
    at('[data-proof]').check()
    page.once('dialog',lambda d:d.accept())
    at('#publish-proofs').click()
    expect(at('#modal-body')).to_contain_text("客户可见 2 张")
    proof.reload()
    expect(proof.locator('.card img')).to_have_count(2)
    proof.wait_for_function("Array.from(document.querySelectorAll('.card img')).every(i=>i.naturalWidth>0)")
    print("Race and share smoke OK")

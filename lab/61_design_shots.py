"""디자인 시안용 화면 찍기 (devserver2 8773, 파일 scene4·5·6): 알림 띠 · 확인표 · 편집 화면(이음매 패널).
python3 lab/61_design_shots.py 저장폴더"""
import os, sys
from playwright.sync_api import sync_playwright
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1)
    page.goto("http://127.0.0.1:8773/ui2/index.html?dev"); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    import base64
    FR = "data:image/jpeg;base64," + base64.b64encode(open("/tmp/mock_frame.jpg", "rb").read()).decode()
    def frame():   # 시험 서버에는 재생기가 없어 가운데 화면에 정지 화면을 깔아 둔다 (시안 보기용)
        page.evaluate("u => { const v = document.getElementById('vbox'); v.style.background = `#000 url(${u}) center/contain no-repeat`; const w = document.getElementById('welcome'); if (w) w.style.display = 'none'; }", FR)
    page.keyboard.press("Control+i")
    page.wait_for_selector("#seamBanner:not([hidden])", timeout=120000); page.wait_for_timeout(2500); frame()
    page.screenshot(path=f"{OUT}/1_banner.png")
    page.wait_for_selector("table.seamTable", timeout=900000); page.wait_for_timeout(800)
    page.screenshot(path=f"{OUT}/2_table.png")
    page.locator("#modal button:has-text('나중에')").click(); page.wait_for_timeout(800); frame()
    page.screenshot(path=f"{OUT}/1_banner.png")
    page.locator("#sbOpen").click(); page.wait_for_selector("table.seamTable", timeout=20000); page.wait_for_timeout(500)
    page.locator("#modal button:has-text('이대로 작업')").click()
    page.wait_for_function("document.querySelectorAll('.nfcb.done').length === 2 && !document.querySelector('.nfcb.busy')", timeout=900000)
    page.wait_for_timeout(1500)
    page.locator(".nfcb.done").first.click(); page.wait_for_timeout(1500); frame()
    page.screenshot(path=f"{OUT}/3_editor.png")
    b.close()

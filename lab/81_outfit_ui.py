"""중간본 43: 옷 색만 맞추기 창을 처음부터 끝까지 눌러 본다 (진짜 서버·진짜 영상).
    NFC_DEV_FILES="09|11|12" NFC_DEV_IMAGE=기준.png python lab/devserver2.py 8781 자료폴더 &
    python lab/81_outfit_ui.py http://127.0.0.1:8781 [그림 폴더]"""
import os, sys, time
from playwright.sync_api import sync_playwright
U = sys.argv[1]; OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc81"; os.makedirs(OUT, exist_ok=True)
bad = []


def ck(n, ok, info=""):
    print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1440, "height": 900}); er = []
    pg.on("pageerror", lambda e: er.append(str(e)))
    pg.goto(U + "/ui2/index.html?dev&noparts&nodiag"); pg.wait_for_function("window.__nfcState && window.__nfcState.v"); time.sleep(.5)
    if not pg.locator(".clip.v").count(): pg.keyboard.press("Control+i")
    pg.wait_for_selector(".clip.v", timeout=60000); time.sleep(3)
    if pg.locator("#modal").is_visible(): pg.locator("#mBtns button").last.click(); time.sleep(.3)
    pg.evaluate("document.querySelectorAll('#toasts .toast').forEach(x=>x.remove())")
    v = pg.locator(".clip.v"); ck("클립 셋", v.count() == 3)
    v.nth(1).click(position={"x": 20, "y": 40}); v.nth(2).click(position={"x": 20, "y": 40}, modifiers=["Control"])
    v.nth(2).click(position={"x": 25, "y": 40}, button="right"); time.sleep(.2)
    m = pg.locator("#ctxmenu"); ck("메뉴", "옷 색만 맞추기… (고른 클립 2개)" in m.inner_text(), m.inner_text().replace("\n", " / "))
    pg.screenshot(path=f"{OUT}/1_menu.png"); m.locator("button:has-text('옷 색만')").click()
    pg.wait_for_selector("#ofRefI img", timeout=60000); pg.wait_for_selector("#ofTgtI img", timeout=60000)
    ck("고르기 전 미리보기 잠김", pg.locator("#mBtns .primary").is_disabled()); ck("고르지 않은 앞 컷이 기준으로", pg.locator("#ofRef").evaluate("e=>e.options[e.selectedIndex].text").startswith("09"))
    pg.click("#ofFile"); pg.wait_for_function("document.querySelector('#ofRef').value===''"); time.sleep(.6)

    def hit(sel, x, y):
        q = pg.locator(sel).bounding_box(); pg.mouse.click(q["x"] + q["width"] * x, q["y"] + q["height"] * y)
    hit("#ofRefI", .6, .745); pg.wait_for_selector("#ofDst em", timeout=30000)
    hit("#ofTgtI", .3, .93); pg.wait_for_selector("#ofSrc em", timeout=30000); time.sleep(.3)
    ck("고른 색 이름", "카키" in pg.inner_text("#ofDst") and "갈색" in pg.inner_text("#ofSrc"), pg.inner_text("#ofDst") + " / " + pg.inner_text("#ofSrc"))
    pg.screenshot(path=f"{OUT}/2_pick.png"); pg.locator("#mBtns .primary").click()
    pg.wait_for_selector(".ofrow", timeout=5000)
    ck("준비 중에는 적용 잠김", pg.evaluate("document.querySelector('#mBtns .primary').disabled || document.querySelectorAll('.ofn small.ok').length===2"))
    try: pg.wait_for_function("/Preparing/.test((document.querySelector('#bubble')||{}).textContent||'')", timeout=15000, polling=30); ck("노캣 말풍선", True)
    except Exception: ck("노캣 말풍선", False)
    pg.wait_for_function("document.querySelectorAll('.ofn small.ok').length===2 && !document.querySelector('.ofi i')", timeout=90000)
    pg.screenshot(path=f"{OUT}/3_preview.png"); ck("적용 글", "2개 클립에 적용" in pg.inner_text("#mBtns"))
    a = pg.locator(".ofrow").first.locator("[data-side=b] img").get_attribute("src")
    pg.locator("#ofMult").evaluate("e=>{e.value=140;e.dispatchEvent(new Event('input'))}"); time.sleep(.5)
    pg.wait_for_function("!document.querySelector('.ofi i')", timeout=30000); ck("진하기가 바뀜", a != pg.locator(".ofrow").first.locator("[data-side=b] img").get_attribute("src"))
    pg.click("#ofMid"); time.sleep(.5); pg.wait_for_function("!document.querySelector('.ofi i')", timeout=30000)
    pg.click("[data-oft=skip]"); time.sleep(.1); q = pg.locator(".ofrow").first.locator("[data-side=b]").bounding_box()
    pg.mouse.click(q["x"] + q["width"] * .1, q["y"] + q["height"] * .97) if False else pg.mouse.click(q["x"] + q["width"] * .38, q["y"] + q["height"] * .15)
    pg.wait_for_selector("[data-ofu]", timeout=30000); pg.wait_for_function("!document.querySelector('.ofi i')", timeout=30000); pg.screenshot(path=f"{OUT}/4_skip.png")
    pg.click("[data-ofu]"); pg.wait_for_function("!document.querySelector('[data-ofu]') && !document.querySelector('.ofi i')", timeout=30000); ck("고친 곳 되돌리기", True)
    pg.locator(".ofrow").nth(1).locator("[data-ofp='0.92']").click(); time.sleep(.3); pg.wait_for_function("document.querySelectorAll('.ofi img').length===4 && !document.querySelector('.ofi i')", timeout=60000)
    pg.locator("#mBtns .primary").click(); pg.wait_for_selector("#modal", state="hidden", timeout=20000); time.sleep(1.2)
    ck("표시", pg.locator(".obadge").count() == 2, str(pg.locator(".obadge").all_inner_texts()))
    pg.wait_for_function("(document.querySelector('.tct')||{}).textContent && document.querySelector('.tct').textContent.includes('옷 색')", timeout=20000)
    ck("말풍선", "Matching outfits" in pg.inner_text("#bubble"), pg.inner_text("#bubble")); pg.wait_for_selector(".obadge.busy", timeout=20000); time.sleep(8); pg.screenshot(path=f"{OUT}/5_working.png")
    pg.wait_for_function("document.querySelectorAll('.obadge.done').length===2", timeout=300000); time.sleep(.5); pg.screenshot(path=f"{OUT}/6_done_card.png")
    v = pg.locator(".clip.v"); v.nth(0).click(position={"x": 20, "y": 40}); time.sleep(.3); v.nth(1).click(position={"x": 20, "y": 40}); time.sleep(.5); ck("오른쪽 칸", "옷 색만 맞추기" in pg.inner_text("#inspector")); time.sleep(2); pg.screenshot(path=f"{OUT}/7_inspector.png")
    pg.click("[data-ofedit]"); pg.wait_for_selector(".ofn small.ok", timeout=60000); ck("다시 고치기는 미리보기부터", pg.locator(".ofrow").count() == 1); pg.keyboard.press("Escape"); time.sleep(.3); ck("Esc로 닫힘", not pg.locator("#modal").is_visible())
    pg.click("[data-ofdel]"); time.sleep(.6); ck("지우기", pg.locator(".obadge").count() == 1)
    pg.keyboard.press("Control+z"); time.sleep(.6); ck("되돌리기", pg.locator(".obadge.done").count() == 2)
    ck("화면 오류 없음", not er, str(er))
print("모두 통과" if not bad else f"실패 {bad}")

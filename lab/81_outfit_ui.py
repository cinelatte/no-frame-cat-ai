"""중간본 43·44: 옷 색만 맞추기 창을 처음부터 끝까지 눌러 본다 (진짜 서버·진짜 영상·가짜 AI).
    NFC_DEV_FAKE_AI=1 NFC_DEV_AI_CHECK='{"mistakes":[…]}' NFC_DEV_FILES="09|11|12" NFC_DEV_IMAGE=기준.png python lab/devserver2.py 8781 자료폴더 &
    python lab/81_outfit_ui.py http://127.0.0.1:8781 [그림 폴더]"""
import os, sys, time
from playwright.sync_api import sync_playwright
U = sys.argv[1]; OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc81"; os.makedirs(OUT, exist_ok=True)
bad = []
AISET = bool(os.environ.get("NFC_DEV_FAKE_AI"))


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
    ck("고른 색 이름", "고른 색" in pg.inner_text("#ofDst") and "갈색" in pg.inner_text("#ofSrc"), pg.inner_text("#ofDst") + " / " + pg.inner_text("#ofSrc"))
    pg.screenshot(path=f"{OUT}/2_pick.png"); pg.locator("#mBtns .primary").click()
    pg.wait_for_selector("#ofNew .ofi", timeout=5000)
    try: pg.wait_for_function("/Preparing/.test((document.querySelector('#bubble')||{}).textContent||'')", timeout=15000, polling=30); ck("노캣 말풍선", True)
    except Exception: ck("노캣 말풍선", False)
    pg.set_default_timeout(20000)
    ready = lambda n=2: pg.wait_for_function(f"document.querySelectorAll('.oft small.ok').length==={n} && document.querySelectorAll('#of4 img').length===4 && !document.querySelector('.ofi i')", timeout=90000)      # noqa: E731
    ready(); time.sleep(.3); pg.screenshot(path=f"{OUT}/3_preview.png"); ck("적용 글", "2개 클립에 적용" in pg.inner_text("#mBtns"))
    new = lambda: pg.locator("#ofNew img").get_attribute("src")                            # noqa: E731
    thumb = lambda i: pg.locator(".oft").nth(i).locator("img").get_attribute("src")        # noqa: E731
    bar = lambda k: pg.locator(f"[data-ofbar={k}]")                                        # noqa: E731
    def slide(k, n): bar(k).evaluate(f"e=>{{e.value={n};e.dispatchEvent(new Event('input'))}}"); time.sleep(.6); ready()
    ck("기준 화면이 위에", pg.locator("#ofBase img").count() == 1); ck("처음 값", [bar(k).input_value() for k in ("keep", "bright")] == ["0", "70"], str([bar(k).input_value() for k in ("keep", "bright", "mult")]))
    ck("0% 칸에 표시", pg.locator("#of4 .on").get_attribute("data-keep") == "0"); slide("mult", 100); slide("keep", 35)
    a, t = new(), thumb(1); pg.locator("#of4 [data-keep='0']").click(); time.sleep(.6); ready(); ck("칸을 누르면 바뀜", new() != a and thumb(1) != t and bar("keep").input_value() == "0")
    a = new(); f4 = pg.locator("#of4 img").first.get_attribute("src"); slide("bright", 0); pg.wait_for_function("f=>document.querySelector('#of4 img').src!==f", arg=f4, timeout=15000); ck("옷 밝기 (네 칸도 같이)", new() != a); pg.screenshot(path=f"{OUT}/3b_dark.png")
    a = new(); slide("mult", 0); ck("색 진하기 0", new() != a); slide("mult", 100); slide("bright", 70); slide("keep", 35)
    # 한 클립만 다르게
    pg.locator(".oft").nth(1).click(); time.sleep(.3); ready(); pg.click("#ofOwn"); time.sleep(.4); t = thumb(0); slide("keep", 80); ck("이 클립만", thumb(0) == t and pg.locator(".oft u").count() == 1); pg.screenshot(path=f"{OUT}/3c_own.png")
    pg.locator(".oft").nth(0).click(); time.sleep(.3); ready(); ck("다른 클립은 그대로", bar("keep").input_value() == "35" and not pg.is_checked("#ofOwn"))
    pg.locator(".oft").nth(1).click(); time.sleep(.3); ready(); ck("따로 둔 값 기억", bar("keep").input_value() == "80"); pg.click("#ofOwn"); time.sleep(.6); ready(); ck("다시 모두와 같게", bar("keep").input_value() == "35" and not pg.locator(".oft u").count())
    pg.locator(".oft").nth(0).click(); time.sleep(.3); ready()
    a = new(); pg.click("[data-ofpeek]"); time.sleep(.2); ck("원본 보기", new() != a and "원본" in pg.inner_text("#ofNew")); pg.click("[data-ofpeek]")
    # 빼기 · 되돌리기
    pg.click("[data-oft=skip]"); time.sleep(.1); q = pg.locator("#ofNew .ofi").bounding_box(); pg.mouse.click(q["x"] + q["width"] * .38, q["y"] + q["height"] * .15)
    pg.wait_for_selector("[data-ofu]", timeout=30000); ready(); pg.screenshot(path=f"{OUT}/4_skip.png")
    pg.click("[data-ofu]"); pg.wait_for_function("!document.querySelector('[data-ofu]') && !document.querySelector('.ofi i')", timeout=30000); ready(); ck("고친 곳 되돌리기", True)
    # AI: 꺼져 있으면 못 누르고 이유가 나온다
    ck("AI 꺼짐", pg.is_disabled("#ofAiPick") and pg.is_disabled("#ofAiCheck") and len(pg.inner_text("#ofAiTxt")) > 5, pg.inner_text("#ofAiTxt"))
    pg.evaluate("""async()=>{const A=window.__nfcTest.api; await A.ai_key('claude','sk-ant-fake-0123456789abcdefTEST',false); await A.ai_set('claude',{on:true,notice:true})}""") if AISET else None
    if AISET:
        pg.click("#mBtns button:first-child"); time.sleep(.3); pg.keyboard.press("Escape"); time.sleep(.3)
        v = pg.locator(".clip.v"); v.nth(2).click(position={"x": 25, "y": 40}, button="right"); pg.locator("#ctxmenu button:has-text('옷 색만')").click()
        pg.wait_for_selector("#ofTgtI img", timeout=60000); pg.click("#ofFile"); pg.wait_for_function("document.querySelector('#ofRef').value===''"); time.sleep(.6)
        hit("#ofRefI", .6, .745); pg.wait_for_selector("#ofDst em", timeout=30000); hit("#ofTgtI", .3, .93); pg.wait_for_selector("#ofSrc em", timeout=30000); time.sleep(.3); pg.locator("#mBtns .primary").click(); ready()
        ck("AI 켜짐", not pg.is_disabled("#ofAiPick") and "$" in pg.inner_text("#ofAiTxt"), pg.inner_text("#ofAiTxt"))
        a = new(); pg.click("#ofAiPick"); pg.wait_for_selector(".ofcards.pick .ofcard", timeout=60000); ck("추천 표시만 (값은 그대로)", pg.locator(".ofcards.pick .ofcard").count() == 4 and new() == a and pg.locator(".ofcards.pick u").count() == 1, pg.inner_text("#ofAiOut").replace("\n", " / "))
        pg.click("#ofAiCheck"); pg.wait_for_selector("[data-ofyes]", timeout=60000); time.sleep(.3); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/4b_ai.png"); n = pg.locator("[data-ofyes]").count(); ck("검사 카드", n >= 1 and new() == a, pg.inner_text("#ofAiOut").replace("\n", " / "))
        if n > 1: pg.locator("[data-ofno]").last.click(); time.sleep(.2); ck("그대로 두기", new() == a and pg.locator(".ofcard.no").count() == 1)
        pg.locator("[data-ofyes]").first.click(); time.sleep(.4); pg.wait_for_selector("[data-ofu]", timeout=30000); ready(); ck("받아들이기", new() != a and pg.locator(".ofcard.yes").count() == 1); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/4c_yes.png")
        pg.click("[data-ofu]"); pg.wait_for_function("!document.querySelector('[data-ofu]')", timeout=30000); ready()
        # 중간본 49: 자동 미세 조정 · 세 장면
        slide("keep", 35); slide("mult", 100)          # 일부러 멀어지게: 이미 기준과 같으면 AI가 고른 걸음도 재어 보고 버린다
        a = new(); pg.click("#ofAiTune"); pg.wait_for_selector("[data-oftune]", timeout=60000); time.sleep(.3); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/4d_tune.png")
        ck("미세 조정: 진하기부터 재어 맞춤, 고르기 전에는 그대로", pg.locator("[data-oftune]").count() >= 2 and new() == a and bar("tone").input_value() == "0" and "재어 맞춤" in pg.inner_text("#ofAiOut"), pg.inner_text("#ofAiOut").replace("\n", " / ")[-500:])
        m = bar("mult").input_value(); pg.locator("[data-oftune='1']").click(); time.sleep(.6); ready(); ck("1번을 고르면 막대도 함께", new() != a and bar("mult").input_value() != m, bar("mult").input_value())
        pg.locator("[data-oftune='0']").click(); time.sleep(.6); ready(); ck("지금 색으로 돌아가기", bar("tone").input_value() == "0" and bar("mult").input_value() == m)
        pg.click("#ofAiMany"); pg.wait_for_selector(".ofcard [data-ofyes]", timeout=90000); time.sleep(.3); t = pg.inner_text("#ofAiOut").replace("\n", " / "); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/4e_many.png"); ck("세 장면 검사: 어느 장면인지", "끝 장면" in t, t)
        i = pg.locator(".ofcard:has-text('끝 장면') [data-ofyes]").first; i.click(); time.sleep(.5); pg.wait_for_selector("[data-ofu]", timeout=60000); ready(); ck("받아들이면 그 장면으로 가서 고침", pg.locator("[data-ofp='0.92'].on").count() == 1 and pg.locator(".ofcard.yes").count() == 1)
        pg.click("[data-ofu]"); pg.wait_for_function("!document.querySelector('[data-ofu]')", timeout=30000); ready(); pg.click("[data-ofp='0.5']"); time.sleep(.3); ready()
    pg.click("[data-ofp='0.92']"); time.sleep(.3); ready(); ck("장면을 옮기면 AI 결과는 비움", not pg.locator(".ofcard").count() and not pg.locator("#of4 em").count())
    pg.locator("#mBtns .primary").click(); pg.wait_for_selector("#modal", state="hidden", timeout=20000); time.sleep(1.2)
    ck("표시", pg.locator(".obadge").count() == 2, str(pg.locator(".obadge").all_inner_texts()))
    pg.wait_for_function("(document.querySelector('.tct')||{}).textContent && document.querySelector('.tct').textContent.includes('옷 색')", timeout=20000)
    ck("말풍선", "Matching outfits" in pg.inner_text("#bubble"), pg.inner_text("#bubble")); pg.wait_for_selector(".obadge.busy", timeout=20000); time.sleep(8); pg.screenshot(path=f"{OUT}/5_working.png")
    pg.wait_for_function("document.querySelectorAll('.obadge.done').length===2", timeout=300000); time.sleep(.5); pg.screenshot(path=f"{OUT}/6_done_card.png")
    v = pg.locator(".clip.v"); v.nth(0).click(position={"x": 20, "y": 40}); time.sleep(.3); v.nth(1).click(position={"x": 20, "y": 40}); time.sleep(.5); ck("오른쪽 칸", "옷 색만 맞추기" in pg.inner_text("#inspector")); time.sleep(2); pg.screenshot(path=f"{OUT}/7_inspector.png")
    ck("오른쪽 칸 막대 넷", pg.locator("[data-ofset]").count() == 4)
    pg.click("[data-ofedit]"); pg.wait_for_selector("#ofNew img", timeout=60000); pg.wait_for_function("document.querySelectorAll('#of4 img').length===4", timeout=60000); time.sleep(.3); pg.screenshot(path=f"{OUT}/8_again.png"); ck("다시 고치기는 미리보기부터 (기준 화면도)", pg.locator("#ofBase img").count() == 1 and bar("keep").input_value() == "35"); pg.keyboard.press("Escape"); time.sleep(.3); ck("Esc로 닫힘", not pg.locator("#modal").is_visible())
    pg.click("[data-ofdel]"); time.sleep(.6); ck("지우기", pg.locator(".obadge").count() == 1)
    pg.keyboard.press("Control+z"); time.sleep(.6); ck("되돌리기", pg.locator(".obadge.done").count() == 2)
    ck("화면 오류 없음", not er, str(er))
print("모두 통과" if not bad else f"실패 {bad}")

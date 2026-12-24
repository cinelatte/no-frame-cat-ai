"""중간본 51: 기준 화면의 배낭 빼기 · 재어 맞춘 진하기 · AI 추천 카드 · 뺀 자리를 아는 검사 (진짜 서버·진짜 영상·가짜 AI).
    python3 lab/101_outfit_ref_ui.py [컷 폴더] <pcenv python> [그림 폴더]
컷은 04(배낭 멘 뒷모습, 기준)·12(바꿀 컷)를 쓴다."""
import glob, json, os, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.argv[2]; OUT = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nfc101"; os.makedirs(OUT, exist_ok=True)
PORT = 8811; U = f"http://127.0.0.1:{PORT}"
chk = {"mistakes": [{"frame": 1, "kind": "missed", "cell": "H3", "where": "등에 멘 배낭", "sure": .9}, {"frame": 1, "kind": "missed", "cell": "H4", "where": "배낭 아래", "sure": .8}]}
env = dict(os.environ, NFC_DEV_FAKE_AI="1", NFC_DEV_AI_CHECK=json.dumps(chk, ensure_ascii=False), NFC_DEV_FILES="|".join(glob.glob(os.path.join(sys.argv[1], n + "_*"))[0] for n in ("04", "12")))
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), tempfile.mkdtemp(prefix="nfc101_")], env=env, stdout=open("/tmp/nfc101.log", "w"), stderr=subprocess.STDOUT)
bad = []


def ck(n, ok, info=""):
    print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


try:
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1600, "height": 950}); er = []
        pg.on("pageerror", lambda e: er.append(str(e))); pg.set_default_timeout(90000)
        for _ in range(60):
            try: pg.goto(U + "/ui2/index.html?dev&noparts&nodiag"); break
            except Exception: time.sleep(.5)
        pg.wait_for_function("window.__nfcState && window.__nfcState.v"); time.sleep(.5)
        if not pg.locator(".clip.v").count(): pg.keyboard.press("Control+i")
        pg.wait_for_function("document.querySelectorAll('.clip.v').length>=2"); time.sleep(3)
        if pg.locator("#modal").is_visible(): pg.locator("#mBtns button").last.click(); time.sleep(.3)
        pg.evaluate("document.querySelectorAll('#toasts .toast').forEach(x=>x.remove())")
        pg.evaluate("""async()=>{const A=window.__nfcTest.api; await A.ai_key('claude','sk-ant-fake-0123456789abcdefTEST',false); await A.ai_set('claude',{on:true,notice:true})}""")

        def opened():
            pg.locator(".clip.v").nth(1).click(position={"x": 25, "y": 40}, button="right"); pg.locator("#ctxmenu button:has-text('옷 색만')").click()

        def hit(sel, x, y):
            q = pg.locator(sel).bounding_box(); pg.mouse.click(q["x"] + q["width"] * x, q["y"] + q["height"] * y)
        idle = lambda: pg.wait_for_function("!document.querySelector('.ofi i')", timeout=120000)          # noqa: E731
        opened(); pg.wait_for_selector("#ofRefI img"); pg.wait_for_selector("#ofTgtI img")
        hit("#ofRefI img", .31, .68); pg.wait_for_selector("[data-ofr=skip]"); idle(); time.sleep(.3)
        t = pg.inner_text("#ofCut"); ck("배낭 자동으로 빠짐", "자동으로 뺐습니다" in t and pg.locator("[data-ofr=auto]").count() == 1, t.replace("\n", " / ")); pg.screenshot(path=f"{OUT}/1_auto.png")
        hue = lambda: pg.evaluate("window.__nfcTest.S().outfit.dst.hue")                                 # noqa: E731
        h0 = hue(); pg.click("[data-ofr=auto]"); time.sleep(.2); idle(); h1 = hue(); ck("자동 빼기를 끄면 배낭 쪽(초록)으로 밀림", h1 > h0 + 8, f"{h0} → {h1}"); pg.screenshot(path=f"{OUT}/2_off.png")
        pg.click("[data-ofr=skip]"); ck("빼기 켜짐", pg.locator("#ofRefI.aim").count() == 1); hit("#ofRefI img", .46, .5); time.sleep(.3); idle()
        h2 = hue(); ck("손으로 배낭 빼기", abs(h2 - h0) < 6 and "뺀 곳 되돌리기 (1)" in pg.inner_text("#ofCut"), f"{h2}"); pg.screenshot(path=f"{OUT}/3_hand.png")
        pg.click("[data-ofr=undo]"); time.sleep(.2); idle(); ck("뺀 곳 되돌리기", abs(hue() - h1) < .1)
        pg.click("[data-ofr=auto]"); time.sleep(.2); idle(); ck("자동으로 다시", abs(hue() - h0) < .1)
        pg.locator("#ofTgtP").evaluate("e=>{e.value=500;e.dispatchEvent(new Event('input'))}"); time.sleep(1.5); idle()
        hit("#ofTgtI img", .575, .6); pg.wait_for_selector("#ofSrc em"); idle(); time.sleep(.3); pg.locator("#mBtns .primary").click()
        ready = lambda: (pg.wait_for_function("document.querySelectorAll('#of4 img').length===4 && !document.querySelector('.ofi i')", timeout=120000), time.sleep(.3))      # noqa: E731
        ready(); bar = lambda k: pg.locator(f"[data-ofbar={k}]").input_value()                            # noqa: E731
        t = pg.inner_text("#ofWhere"); ck("처음부터 기준과 거의 같은 색", "거의 같은 색" in t and bar("keep") == "0", f"{t.split(chr(10))[0]} · 진하기 {bar('mult')}"); pg.screenshot(path=f"{OUT}/4_preview.png")
        ck("네 칸마다 잰 결과", pg.locator("#of4 .ofsay").count() == 4 and "진함" in pg.inner_text("#of4"), pg.inner_text("#of4").replace("\n", " / "))
        new = lambda: pg.locator("#ofNew img").get_attribute("src")                                       # noqa: E731
        a = new(); pg.click("#ofAiPick"); pg.wait_for_selector(".ofcards.pick .ofcard"); time.sleep(.3); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/5_pick.png")
        t = pg.inner_text(".ofcards.pick"); ck("추천 카드 넷, 고르기 전에는 그대로", pg.locator(".ofcards.pick .ofcard").count() == 4 and new() == a and t.count("AI 추천") == 1 and t.count("가장 가까움") == 1, t.replace("\n", " / "))
        ck("후보는 모두 진하기가 기준과 같음", "진함" not in t and "연함" not in t)
        pg.locator("[data-ofpick='1']").click(); time.sleep(.6); ready(); ck("고르면 두 막대가 함께", bar("keep") == "20" and new() != a, f"{bar('keep')} {bar('mult')}")
        pg.click("#ofAiTune"); pg.wait_for_selector("[data-oftune]"); time.sleep(.3); pg.locator("#ofAiOut").scroll_into_view_if_needed(); t = pg.inner_text("#ofAiOut"); ck("미세 조정: 걸음마다 잰 값", pg.locator(".ofcards.tune:not(.pick) .ofsay").count() >= 1, t.replace("\n", " / ")[-420:]); pg.screenshot(path=f"{OUT}/6_tune.png")
        # 새 색 쪽 배낭 빼기 → AI가 '빠진 옷'으로 짚어도 버린다
        pg.click("[data-oft=skip]"); pg.locator("#ofNew").scroll_into_view_if_needed(); time.sleep(.2); hit("#ofNew img", .65, .45); pg.wait_for_selector("[data-ofu]"); ready(); pg.screenshot(path=f"{OUT}/7_target_skip.png")
        pg.click("#ofAiCheck"); pg.wait_for_function("!/묻는 중/.test(document.querySelector('#ofAiCheck').textContent)"); time.sleep(.4)
        ck("일부러 뺀 배낭은 잘못으로 짚지 않음", not pg.locator("[data-ofyes]").count(), pg.locator("#ofAiOut").inner_text()[-160:].replace("\n", " / ")); pg.locator("#ofAiOut > :last-child").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/7b_check.png")
        pg.click("#ofAiMany"); pg.wait_for_selector(".ofscene"); ck("세 장면 색 차이", pg.locator(".ofscene .ofsay").count() == 3 and "장면끼리" in pg.inner_text(".ofscene"), pg.inner_text(".ofscene").replace("\n", " / ")); pg.locator(".ofscene").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/8_many.png")
        pg.locator("#mBtns .primary").click(); pg.wait_for_selector("#modal", state="hidden"); pg.wait_for_function("document.querySelectorAll('.obadge.done').length===1", timeout=400000); time.sleep(.5); pg.screenshot(path=f"{OUT}/9_done.png")
        pg.locator(".clip.v").nth(1).click(position={"x": 25, "y": 40}); pg.click("[data-ofedit]"); pg.wait_for_selector("#ofNew img"); ready(); pg.locator("#mBtns button").first.click(); pg.wait_for_selector("[data-ofr=skip]"); idle(); time.sleep(.3)
        ck("다시 고치기: 그때 뺀 모습 그대로", "자동으로 뺐습니다" in pg.inner_text("#ofCut") and abs(hue() - h0) < .1, str(hue())); pg.screenshot(path=f"{OUT}/10_again.png")
        ck("화면 오류 없음", not er, str(er))
finally:
    srv.kill()
print("모두 통과" if not bad else f"실패 {bad}")

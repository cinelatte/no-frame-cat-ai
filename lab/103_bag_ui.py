"""중간본 52: 배낭 따로 맞추기 — 네모로 감싸기 · 영상 내내 따라가기 · 두 사람의 배낭 · 진하기 막대 · 되돌리기 · 적용한 영상까지 (진짜 서버·진짜 영상).
    python3 lab/103_bag_ui.py <컷 폴더> <pcenv python> [그림 폴더]
컷은 04(배낭 멘 뒷모습, 기준)·12(바꿀 컷: 오른쪽은 서 있고, 왼쪽은 배낭을 멘 채 앞으로 돌아선다)를 쓴다."""
import glob, json, os, subprocess, sys, tempfile, time
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.argv[2]; OUT = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nfc103"; os.makedirs(OUT, exist_ok=True)
PORT = 8813; U = f"http://127.0.0.1:{PORT}"; DATA = tempfile.mkdtemp(prefix="nfc103_"); print("자료:", DATA)
chk = {"mistakes": [{"frame": 1, "kind": k, "cell": c, "where": "배낭", "sure": .9} for k, c in (("missed", "H3"), ("missed", "I4"), ("spill", "H4"))]}
env = dict(os.environ, NFC_DEV_FAKE_AI="1", NFC_DEV_AI_CHECK=json.dumps(chk, ensure_ascii=False), NFC_DEV_FILES="|".join(glob.glob(os.path.join(sys.argv[1], n + "_*"))[0] for n in ("04", "12")))
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env=env, stdout=open("/tmp/nfc103.log", "w"), stderr=subprocess.STDOUT)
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

        pg.evaluate("""async()=>{const A=window.__nfcTest.api; await A.ai_key('claude','sk-ant-fake-0123456789abcdefTEST',false); await A.ai_set('claude',{on:true,notice:true})}""")

        def hit(sel, x, y):
            q = pg.locator(sel).bounding_box(); pg.mouse.click(q["x"] + q["width"] * x, q["y"] + q["height"] * y)

        def drag(x0, y0, x1, y1, shot=None):
            q = pg.locator("#ofNew img").bounding_box(); X, Y = (lambda v: q["x"] + q["width"] * v), (lambda v: q["y"] + q["height"] * v)
            pg.mouse.move(X(x0), Y(y0)); pg.mouse.down(); pg.mouse.move(X((x0 + x1) / 2), Y((y0 + y1) / 2)); pg.mouse.move(X(x1), Y(y1))
            if shot: pg.screenshot(path=f"{OUT}/{shot}.png")
            pg.mouse.up()
        idle = lambda: pg.wait_for_function("!document.querySelector('.ofi i')", timeout=180000)          # noqa: E731
        ready = lambda: (time.sleep(.4), pg.wait_for_function("document.querySelectorAll('#of4 img').length===4 && !document.querySelector('.ofi i')", timeout=180000), time.sleep(.4))      # noqa: E731
        new = lambda: pg.locator("#ofNew img").get_attribute("src")                                       # noqa: E731
        t = lambda s="#ofWhere": pg.inner_text(s).replace("\n", " / ")                                    # noqa: E731
        pg.locator(".clip.v").nth(1).click(position={"x": 25, "y": 40}, button="right"); pg.locator("#ctxmenu button:has-text('옷 색만')").click()
        pg.wait_for_selector("#ofRefI img"); pg.wait_for_selector("#ofTgtI img")
        pg.locator("#ofTgtP").evaluate("e=>{e.value=500;e.dispatchEvent(new Event('input'))}"); time.sleep(1.5); idle(); hit("#ofTgtI img", .575, .6); pg.wait_for_selector("#ofSrc em"); idle()
        # 기준에서 배낭을 빼지 않았으면 배낭 색을 모른다고 알려 준다
        hit("#ofRefI img", .31, .68); pg.wait_for_selector("[data-ofr=auto]"); idle(); pg.click("[data-ofr=auto]"); time.sleep(.3); idle()
        pg.evaluate("window.__nfcTest.S().outfit && 0"); pg.click("[data-ofr=auto]"); time.sleep(.3); idle()
        pg.locator("#mBtns .primary").click(); ready(); a0 = new(); ck("배낭 막대는 처음에 없음", pg.locator("[data-ofbar]").count() == 4)
        pg.click("[data-oft=bag]"); ck("네모 도구 켜짐", pg.locator("#ofNew .ofi.aim").count() == 1); drag(.62, .5, .625, .505); time.sleep(.3); ck("짧게 누르면 아무 일 없음", new() == a0)
        t0 = time.time(); drag(.60, .29, .755, .635, "1_box"); time.sleep(.15); pg.wait_for_function("/따라가는/.test((document.querySelector('.ofi i')||{}).textContent||'')"); t1 = time.time(); pg.screenshot(path=f"{OUT}/2_follow.png"); ready(); t2 = time.time()
        s = t(); ck("배낭도 기준 배낭과 거의 같은 색", "배낭 기준 배낭과 거의 같은 색" in s and "옷 기준 옷과 거의 같은 색" in s and new() != a0, f"{s[:70]} · 첫 화면 {t1 - t0:.1f}초, 따라가기까지 {t2 - t0:.1f}초"); pg.screenshot(path=f"{OUT}/3_bag.png")
        ck("배낭 막대 100%", pg.locator("[data-ofbar=bag]").input_value() == "100")
        a1 = new(); pg.locator("[data-ofbar=bag]").evaluate("e=>{e.value=40;e.dispatchEvent(new Event('input'))}"); time.sleep(.5); ready(); s = t(); ck("막대를 줄이면 배낭만 연해짐", "배낭 기준보다 연함" in s and "옷 기준 옷과 거의 같은 색" in s and new() != a1, s[:70])
        pg.locator("[data-ofbar=bag]").evaluate("e=>{e.value=100;e.dispatchEvent(new Event('input'))}"); time.sleep(.5); ready(); ck("되돌리면 같은 화면", new() == a1)
        pg.click("#ofAiCheck"); pg.wait_for_function("!/묻는 중/.test(document.querySelector('#ofAiCheck').textContent)", timeout=120000); time.sleep(.4)
        got = pg.locator("[data-ofyes]").count(); ck("AI가 따로 맞춘 배낭을 짚은 것은 모두 버림", got == 0, f"남은 지적 {got}"); pg.locator("#ofAiOut").scroll_into_view_if_needed(); pg.screenshot(path=f"{OUT}/3b_check.png")
        # 왼쪽 인물: 배낭이 보이는 순간으로 옮겨 하나 더
        pg.locator("#ofPos").evaluate("e=>{e.value=210;e.dispatchEvent(new Event('change',{bubbles:true}))}"); ready(); a2 = new(); s = t(); ck("다른 장면에서도 오른쪽 배낭을 따라감", "배낭 기준 배낭과 거의 같은 색" in s, s[:70]); pg.screenshot(path=f"{OUT}/4_other.png")
        pg.click("[data-oft=bag]"); drag(.345, .28, .445, .50); time.sleep(.3); ready(); ck("둘째 배낭", new() != a2 and "(2)" in t()); pg.screenshot(path=f"{OUT}/5_two.png")
        pg.click("[data-ofu]"); time.sleep(.2); ready(); ck("하나 되돌리기", new() == a2 and "(1)" in t()); pg.click("[data-oft=bag]"); drag(.345, .28, .445, .50); time.sleep(.3); ready(); ck("다시 감싸기", "(2)" in t())
        pg.click("[data-ofp='0.92']"); ready(); pg.screenshot(path=f"{OUT}/6_end.png"); ck("돌아선 뒤 장면", "배낭 기준 배낭과 거의 같은 색" in t(), t()[:70])
        pg.locator("#mBtns .primary").click(); pg.wait_for_selector("#modal", state="hidden"); t0 = time.time(); pg.wait_for_function("document.querySelectorAll('.obadge.done').length===1", timeout=400000); print("적용", round(time.time() - t0, 1), "초"); time.sleep(.5)
        pg.locator(".clip.v").nth(1).click(position={"x": 25, "y": 40}); time.sleep(.4); s = pg.inner_text("body"); ck("오른쪽 칸: 따로 맞춘 배낭과 막대", "따로 맞춤" in s and pg.locator("[data-ofset=bag]").count() == 1); pg.screenshot(path=f"{OUT}/7_done.png")
        pg.click("[data-ofedit]"); pg.wait_for_selector("#ofNew img"); ready(); ck("다시 고치기: 배낭 그대로", "배낭 기준 배낭과 거의 같은 색" in t() and "(2)" in t(), t()[:70]); pg.screenshot(path=f"{OUT}/8_again.png")
        for _ in range(2): pg.click("[data-ofu]"); time.sleep(.2); ready()
        ck("모두 되돌리면 배낭도 옷과 함께", "배낭 " not in t().split("앞")[0] and pg.locator("[data-ofbar=bag]").count() == 0, t()[:70])
        # 배낭 없이 적용해 둔 클립(중간본 51)을 다시 열어 배낭을 더한다
        pg.locator("#mBtns .primary").click(); pg.wait_for_selector("#modal", state="hidden"); pg.wait_for_function("document.querySelectorAll('.obadge.done').length===1", timeout=400000); time.sleep(.5)
        fx = pg.evaluate("Object.keys(window.__nfcState.v.tracks.flatMap(t=>t.clips).flatMap(c=>c.fx||[]).find(x=>x.kind==='outfit').p)"); ck("배낭이 없으면 배낭 값은 적지 않음", not {"bag", "bags", "bagdst"} & set(fx), str(fx))
        pg.locator(".clip.v").nth(1).click(position={"x": 25, "y": 40}); pg.click("[data-ofedit]"); pg.wait_for_selector("#ofNew img"); ready(); pg.click("[data-oft=bag]"); drag(.60, .29, .755, .635); time.sleep(.5); ready()
        ck("다시 열어 배낭 더하기", "배낭 기준 배낭과 거의 같은 색" in t(), t()[:70]); pg.keyboard.press("Escape")
        ck("화면 오류 없음", not er, str(er))
finally:
    srv.kill()
print("모두 통과" if not bad else f"실패 {bad}")

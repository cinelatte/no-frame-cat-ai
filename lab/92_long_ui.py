"""전체 점검 3 (중간본 45): 긴 타임라인에서 화면이 버벅이는지 — devserver2 8783 (NFC_DEV_FILES에 긴 영상·여러 컷) 를 먼저 띄운다.
    python lab/92_long_ui.py http://127.0.0.1:8783 [그림 폴더]"""
import os, sys, time
from playwright.sync_api import sync_playwright
U = sys.argv[1]; OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc92"; os.makedirs(OUT, exist_ok=True); bad = []


def ck(n, ok, i=""): print("통과" if ok else "실패", n, i, flush=True); ok or bad.append(n)


FR = """async ms=>{const t=[];let p=performance.now();const e=p+ms;while(performance.now()<e){await new Promise(r=>requestAnimationFrame(r));const n=performance.now();t.push(n-p);p=n}t.sort((a,b)=>a-b);return [t.length,Math.round(t[Math.floor(t.length*.95)]),Math.round(t[t.length-1])]}"""
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1600, "height": 900}); er = []; pg.on("pageerror", lambda e: er.append(str(e)))
    pg.goto(U + "/ui2/index.html?dev&noparts&nodiag"); pg.wait_for_function("window.__nfcState && window.__nfcState.v"); time.sleep(.5)
    t = time.time(); pg.keyboard.press("Control+i"); pg.wait_for_selector(".clip.v", timeout=60000); dt = time.time() - t; ck("불러와서 타임라인에 보이기까지", dt < 3, f"{dt:.1f}초 클립 {pg.locator('.clip.v').count()}개"); time.sleep(2)
    if pg.locator("#modal").is_visible(): pg.locator("#mBtns button").last.click(); time.sleep(.5)
    pg.wait_for_function("document.querySelectorAll('.mitem').length>0"); h = pg.evaluate("document.querySelector('.mitem').getBoundingClientRect().height"); ck("미디어 칸 그림 크기", h > 90, str(round(h)))      # 그림이 도착할 때마다 다시 그리므로 한 번에 잰다
    n = pg.evaluate("[...document.querySelectorAll('.mitem .th')].filter(x=>x.style.backgroundImage).length"); ck("그림이 만들어지는 대로 보임", n > 3, f"{n}개")
    pg.screenshot(path=OUT + "/1.png"); v = pg.locator(".clip.v").first; q = v.bounding_box()
    pg.evaluate(f"window.__fr=({FR})(3000)")
    for i in range(24): pg.mouse.move(700, 800); pg.keyboard.down("Control"); pg.mouse.wheel(0, -120 if i < 14 else 120); pg.keyboard.up("Control"); time.sleep(.08)
    r = pg.evaluate("window.__fr"); ck("확대·축소", r[2] < 250, f"{r[0]}번 그림, 95% {r[1]}ms, 가장 느린 {r[2]}ms")
    pg.evaluate(f"window.__fr=({FR})(2500)")
    for i in range(24): pg.mouse.wheel(300 if i < 12 else -300, 0); time.sleep(.07)
    r = pg.evaluate("window.__fr"); ck("옆으로 밀기", r[2] < 250, f"{r[0]}번, 95% {r[1]}ms, 가장 느린 {r[2]}ms")
    v = pg.locator(".clip.v").first; q = v.bounding_box(); y = q["y"] + q["height"] * .6; x = max(q["x"], 200) + 30
    pg.evaluate(f"window.__fr=({FR})(2500)"); pg.mouse.move(x, y); pg.mouse.down()
    for i in range(24): pg.mouse.move(x + i * 8, y); time.sleep(.05)
    pg.mouse.up(); r = pg.evaluate("window.__fr"); ck("클립 끌기", r[2] < 300, f"{r[0]}번, 95% {r[1]}ms, 가장 느린 {r[2]}ms"); time.sleep(.5); time.sleep(.3)
    q = pg.locator(".clip.v").first.bounding_box(); pg.mouse.click(700, 665); time.sleep(.5)
    for k, n in (("s", "나누기"), ("Control+z", "되돌리기")):
        c = pg.evaluate("window.__nfcState.v.rev"); t = time.time(); pg.keyboard.press(k)
        try: pg.wait_for_function(f"window.__nfcState.v.rev!=={c}", timeout=3000); dt = time.time() - t
        except Exception: dt = 9
        ck(n, dt < .4, f"{dt:.2f}초")
    for i in range(4): pg.keyboard.press("Control+z"); time.sleep(.3)
    ck("다 되돌림", pg.locator(".clip.v").count() == 0); time.sleep(4); n = pg.evaluate("(document.querySelector('#taskCount, .tcount')||{}).textContent||document.body.innerText.match(/작업 \\d+개/)||''"); ck("사라진 클립의 일은 그만둠", "작업 5" not in str(n) and "작업 4" not in str(n), str(n)); pg.keyboard.press("Control+y"); time.sleep(1.5); ck("다시 하기", pg.locator(".clip.v").count() > 40)
    m = pg.evaluate("[document.querySelectorAll('*').length, performance.memory?Math.round(performance.memory.usedJSHeapSize/1e6):0]"); print("  화면 요소", m); pg.screenshot(path=OUT + "/2.png"); ck("화면 오류 없음", not er, str(er[:2]))
print("모두 통과" if not bad else f"실패 {bad}")

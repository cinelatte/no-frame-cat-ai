"""중간본 63-1 화면 시험: 휠로 트랙 위아래, Shift+휠 좌우, Ctrl+휠 확대·축소, 크고 연두색인 확대 막대 (창 너비마다 옆 단추와 겹치지 않는지).
    python3 lab/135_wheel_ui.py "a.mp4|b.mp4" [pcenv 파이썬]"""
import io, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8848; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_63"; os.makedirs(OUT, exist_ok=True); fails = []


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp()
srv = subprocess.Popen([PY, HERE + "/devserver2.py", str(PORT), data], env={**os.environ, "NFC_DEV_FILES": sys.argv[1], "NFC_SEAM_AUTO": "0"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1920, "height": 1000}); err = []; page.on("pageerror", lambda e: err.append(str(e))); ev, loc, wait, M = page.evaluate, page.locator, page.wait_for_timeout, page.mouse
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v"); page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.media.length === 2", timeout=90000); page.wait_for_function("!__nfcState.jobsBusy", timeout=170000); wait(800)
    at = lambda: ev("[scroller.scrollLeft, scroller.scrollTop, headList.scrollTop, scroller.scrollHeight - scroller.clientHeight, __nfcState.pps]")
    def wheel(dy, over="scroller", mod=None, dx=0):
        r = loc("#" + over).bounding_box(); M.move(r["x"] + r["width"] * .5, r["y"] + r["height"] * .6)
        if mod: page.keyboard.down(mod)
        M.wheel(dx, dy); wait(200)
        if mod: page.keyboard.up(mod)
        return at()
    # ⓪ 음량선을 끄는 중에 뒤 작업이 끝나 타임라인이 새로 그려져도 값이 튀지 않음
    geo = ev("(() => { const v = document.querySelector('.clip.a .vol'), r = v.ownerSVGElement.getBoundingClientRect(); return [500, r.y + v.points[0].y]; })()"); M.move(*geo); M.down()
    for i in range(1, 9):
        M.move(geo[0], geo[1] - i); wait(20)
        if i in (3, 6): ev("window.nfc.onEvent({type: 'refresh'})"); wait(250)
    M.up(); wait(500); g = ev("__nfcState.v.tracks.find(t => t.kind === 'audio').clips[0].fx.find(f => f.kind === 'gain').p.db"); ck("음량을 끄는 중에 다시 그려져도 무음으로 떨어지지 않음", 5 < g < 8, g); ev("__nfcTest.api.undo().then(__nfcTest.apply)"); wait(400)
    # ① 트랙이 다 보일 때: 좌우
    for _ in range(6): page.keyboard.press("Control+=")
    wait(300); ev("scroller.scrollLeft = 0"); wait(100); a = at(); c = wheel(200); ck("트랙이 다 보이면 휠은 좌우로", a[3] <= 1 and c[0] == a[0] + 200, [a, c])
    # ② 트랙이 쌓이면: 위아래
    for _ in range(9): loc("#addV").click(); wait(250)
    a = at(); ck("처음에는 맨 아래(기본 트랙)가 보임", a[3] > 200 and abs(a[1] - a[3]) <= 1, a); c = wheel(-100); ck("휠을 위로: 위쪽 트랙으로, 좌우는 그대로", c[1] == a[1] - 100 and c[0] == a[0] and c[2] == c[1], [a, c])
    c2 = wheel(-5000); ck("맨 위까지, 이름 칸도 함께", c2[1] == 0 and c2[2] == 0 and c2[0] == c[0], c2); page.screenshot(path=f"{OUT}/w_top.png"); c3 = wheel(-100); ck("끝에서 더 돌려도 좌우로 튀지 않음", c3[0] == c2[0], c3)
    a = at(); c = wheel(100, "headList"); ck("이름 칸 위에서도 위아래", c[1] == a[1] + 100 and c[2] == c[1], [a, c]); top = ev("[...document.querySelectorAll('#headList > *')].slice(0, 4).map(h => Math.round(h.getBoundingClientRect().top))"); lane = ev("[...document.querySelectorAll('.lane')].slice(0, 4).map(h => Math.round(h.getBoundingClientRect().top))"); ck("이름과 트랙의 높이가 맞음", all(abs(x - y) <= 1 for x, y in zip(top, lane)), [top, lane])
    a = at(); c = wheel(200, mod="Shift"); ck("Shift+휠: 좌우, 위아래는 그대로", c[0] == a[0] + 200 and c[1] == a[1], [a, c]); a = at(); c = wheel(-100, "headList", "Shift"); ck("이름 칸 위 Shift+휠: 좌우", c[0] == a[0] - 100 and c[1] == a[1], [a, c]); a = at(); c = wheel(0, dx=150); ck("옆으로 미는 휠: 좌우", c[0] == a[0] + 150 and c[1] == a[1], [a, c])
    # ③ Ctrl+휠 확대: 커서 밑 시간이 그대로, 보던 트랙도 그대로
    r = loc("#scroller").bounding_box(); under = lambda: ev(f"(scroller.scrollLeft + {r['width'] * .5}) / __nfcState.pps"); a, t0 = at(), under(); c = wheel(-100, mod="Control"); ck("Ctrl+휠: 확대", abs(c[4] / a[4] - 1.2) < .001 and abs(under() - t0) < .05 and c[1] == a[1], [a, c, t0, under()]); d = wheel(100, mod="Control"); ck("Ctrl+휠 반대로: 축소", abs(d[4] - a[4]) < .01, d[4]); c = wheel(-100, "headList", "Control"); ck("이름 칸 위 Ctrl+휠: 확대", c[4] > d[4] * 1.19 and c[1] == d[1])
    # ④ 막대: 크기 · 색 · 끌기
    z = loc("#zoom").bounding_box(); icon = loc('[data-cmd="zoom_in"] svg').bounding_box(); ck("막대 폭 220, 돋보기 24", z["width"] == 220 and icon["width"] == 24, [z, icon["width"]])
    M.move(z["x"] + 9 + .3 * 202, z["y"] + z["height"] / 2); M.down(); M.move(z["x"] + 9 + .5 * 202, z["y"] + z["height"] / 2, steps=5); M.up(); M.move(700, 300); wait(250); v = ev("[+zoom.value, +zoom.style.getPropertyValue('--p'), __nfcState.pps]"); ck("막대를 끌면 확대가 바뀜", abs(v[0] - 500) < 12 and v[1] == v[0] / 1000 and abs(v[2] - 2 * 450 ** (v[0] / 1000)) < 1, v)
    from PIL import Image
    im = Image.open(io.BytesIO(page.screenshot())).convert("RGB"); y = round(z["y"] + z["height"] / 2); px = lambda f: im.getpixel((round(z["x"] + f * 220), y)); ck("채워진 쪽은 #739922, 남은 쪽은 회색, 손잡이 속은 흰색", px(.2) == (0x73, 0x99, 0x22) and px(.8) == (0x3A, 0x3D, 0x45) and px(.5) == (255, 255, 255), [px(.2), px(.5), px(.8)])
    near = [im.getpixel((x, yy)) for x in range(round(icon["x"]), round(icon["x"] + 24)) for yy in range(round(icon["y"]), round(icon["y"] + 24))]; ck("돋보기도 #739922", near.count((0x73, 0x99, 0x22)) > 8, near.count((0x73, 0x99, 0x22)))
    M.move(icon["x"] + 12, icon["y"] + 12); wait(150); page.screenshot(path=f"{OUT}/w_bar.png", clip={"x": 300, "y": z["y"] - 20, "width": 900, "height": 70}); a = at()[4]; loc('[data-cmd="zoom_in"]').click(); wait(200); k = at()[4]; loc('[data-cmd="zoom_out"]').click(); wait(200); ck("돋보기 단추로 확대·축소", k > a and abs(at()[4] - a) < .5, [a, k, at()[4]]); loc('[data-cmd="zoom_fit"]').click(); wait(300); ck("전체 보기에서도 막대 색이 따라옴", ev("+zoom.style.getPropertyValue('--p') === +zoom.value / 1000"))
    # ⑤ 창 너비
    for w in (1920, 1600, 1366, 1280, 1100, 1000):
        page.set_viewport_size({"width": w, "height": 900}); ev("bSeamTable.hidden = false"); wait(250); bs = ev("[...document.querySelectorAll('#tools > *, #tools .tg > *')].filter(e => e.offsetWidth && !e.matches('.tg, .hint')).map(e => { const r = e.getBoundingClientRect(); return [e.dataset.cmd || e.id, Math.round(r.left), Math.round(r.right)]; })"); bad = [(x[0], y[0]) for x, y in zip(bs, bs[1:]) if y[1] < x[2] - 1]; over = ev("tools.scrollWidth - tools.clientWidth")
        ck(f"창 너비 {w}: 단추가 겹치거나 넘치지 않음", not bad and over <= 0 and bs[-1][2] <= w, [bad, over, "막대 " + str(ev("zoom.offsetWidth"))]); page.screenshot(path=f"{OUT}/w_{w}.png")
    ck("화면 오류 없음", not err, err[:2]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

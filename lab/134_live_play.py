"""중간본 63: 합성본이 준비되기 전에도 그래픽과 효과 넣은 이미지가 재생 화면에 보이는지 (진짜 재생 엔진 libmpv + Xvfb).
방금 넣고 바로 재생 · 중간부터 재생 · 재생하는 동안 합성이 끝나도 사라지지 않음 · 멈춘 뒤 합성본으로 바뀌어도 같은 자리.
    python3 lab/134_live_play.py "a.mp4|b.mp4|그림.png" [pcenv 파이썬 (python-mpv가 깔린 것)]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8847; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable; DISP = ":98"
OUT = "/tmp/nfc_ui_63"; os.makedirs(OUT, exist_ok=True); fails = []; T = 705600000


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


def grab(name=None):
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "x11grab", "-video_size", "1280x720", "-i", DISP, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    if name: subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1280x720", "-i", "-", f"{OUT}/{name}.png"], input=r)
    return r


def count(raw, box, test):                                    # 네모(1280×720 기준) 안에서 조건에 맞는 점의 비율
    x0, y0, x1, y1 = box; n = k = 0
    for y in range(y0, y1, 3):
        for x in range(x0, x1, 3):
            i = (y * 1280 + x) * 3; n += 1; k += test(raw[i], raw[i + 1], raw[i + 2])
    return k / n


red = lambda r, g, b: r > 200 and g < 110 and b < 110; green = lambda r, g, b: g > 180 and r < 90 and b < 90; blue = lambda r, g, b: b > 180 and r < 90 and g < 110
data = tempfile.mkdtemp(); xv = subprocess.Popen(["Xvfb", DISP, "-screen", "0", "1280x720x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1)
srv = subprocess.Popen([PY, HERE + "/devserver2.py", str(PORT), data], env={**os.environ, "DISPLAY": DISP, "NFC_DEV_MPV": "1280x720", "NFC_DEV_FILES": sys.argv[1], "NFC_SEAM_AUTO": "0"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
FX = "{in: {k: 'fade', d: .3}, out: {k: 'fade', d: .3}}"
SHAPE = lambda x, y, c, fx=FX, kind="rect": f"{{type: 'shape', shape: '{kind}', box: {{x: {x}, y: {y}, w: 300, h: 200}}, bg: '{c}', bgA: 100, bw: 0, pad: 20, text: '', size: 50, fx: {fx}}}"
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); err = []; page.on("pageerror", lambda e: err.append(str(e))); ev, wait = page.evaluate, page.wait_for_timeout
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v"); page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.media.length === 3", timeout=90000); page.wait_for_function("!__nfcState.jobsBusy", timeout=240000); wait(1500)
    add = lambda g, at, dur, n=1: ev(f"(async () => {{ const g = {g}; const r = await __nfcTest.api.add_gfx(g, {int(at * T)}, null, NFCGfx.fit(g), {int(dur * T)}); __nfcTest.apply(r); return r.ok; }})()")
    play = lambda on: ev(f"__nfcTest.api.play({'true' if on else 'false'})"); pos = lambda: ev("__nfcState.pos") / T; pend = lambda: ev("(__nfcState.compPending || []).length")
    def watch(box, test, until, lo, every=.12):               # 재생하며 지켜본다: [(시각, 비율)]
        seen = []; t0 = time.time()
        while pos() < until and time.time() - t0 < 60: q = pos(); seen.append((round(q, 2), round(count(grab(), box, test), 2)))
        return seen
    # ① 도형을 넣자마자 처음부터
    ev("__nfcTest.api.seek(0)"); wait(400); add(SHAPE(1300, 200, "#00ff00"), 0, 4); t0 = time.time(); play(True); hold = time.time() - t0; s = watch((880, 145, 1050, 255), green, 3.4, 0); play(False); wait(300)
    late = [q for q in s if .5 < q[0] < 3.3]; ck("넣자마자 처음부터 재생: 도형이 계속 보임", late and min(v for _, v in late) > .9, [f"기다림 {hold:.2f}초", s[:3], min(v for _, v in late)])
    # ② 이동 경로를 넣고 중간부터
    ev(f"__nfcTest.api.seek({int(5.5 * T)})"); wait(300); add("{type: 'route', pts: [{x: 300, y: 300}, {x: 900, y: 300, stop: 1}], anim: false, color: '#ff0000', w: 60, ow: 0, dr: 10, dc: '#ffffff', hold: .5, head: 'none', pop: 'none', font: 'NFC Sans', ns: 30, sh: 0, fx: {in: {k: 'fade', d: .3}}}", 4, 6); ev(f"__nfcTest.api.seek({int(5.5 * T)})"); play(True); s = watch((230, 190, 570, 210), red, 8.5, 0); play(False); wait(300); ck("중간부터 재생: 이동 경로가 처음부터 보임", s and min(v for _, v in s) > .9, [s[:3], min(v for _, v in s)])
    # ③ 재생하는 동안 합성이 끝나도 사라지지 않음 → 멈추면 합성본으로, 같은 자리
    ev("__nfcTest.api.seek(0)"); wait(300); add(SHAPE(300, 700, "#0000ff"), 0, 14); play(True); s = []; t0 = time.time(); gone = []
    box = (210, 480, 390, 590)
    after = 0
    while time.time() - t0 < 150 and after < 12:              # 합성이 끝날 때까지 되풀이해 재생하고, 끝난 뒤로도 열두 번 더 본다
        q = pos(); s.append((round(q, 2), round(count(grab(), box, blue), 2), pend(), ev("__nfcState.jobsBusy"))); after += not s[-1][3] and len(s) > 20
        if q > 12.5: ev("__nfcTest.api.seek(0)"); wait(500)
    mid = [q for q in s if .5 < q[0] < 12.6]; ck("재생하는 동안 합성이 끝나도 계속 보임", mid and min(q[1] for q in mid) > .9, [len(mid), [q for q in s if q[1] < .9], f"합성이 끝난 뒤 {after}번 봄"]); ck("재생 중에 합성이 끝나는 것까지 봄", after >= 12)
    play(False); page.wait_for_function("!(__nfcState.compPending || []).length && !__nfcState.jobsBusy", timeout=240000); wait(2500); ev(f"__nfcTest.api.seek({2 * T})"); wait(900); a = count(grab("live_comp"), box, blue); ck("합성본으로 바뀐 뒤에도 같은 자리", a > .9, a)
    # ④ 효과 넣은 이미지
    m = "const m = __nfcState.v.media.find(m => m.kind === 'image').id, c = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.media === m);"; at = ev(f"(() => {{ {m} return c.start / {T}; }})()"); ev(f"__nfcTest.api.seek({int(at * T)})"); wait(500)
    ev(f"(async () => {{ {m} __nfcTest.apply(await __nfcTest.api.do('set_xform', {{clip_ids: [c.id], xf: {{x: 1000, y: 500, w: 450, h: 300}}}})); __nfcTest.apply(await __nfcTest.api.do('set_ani', {{clip_id: c.id, fx: {{in: {{k: 'slide', d: 2, dir: 'l', dist: 800}}, loop: {{k: 'drift', amp: 6, sec: 4}}}}}})); }})()"); ev(f"__nfcTest.api.seek({int(at * T)})"); play(True); s = []; lit = lambda r, g, b: r + g + b > 90
    while pos() < at + 3.2: q = pos(); r = grab(); s.append((round(q - at, 2), round(count(r, (680, 340, 950, 520), lit), 2), round(count(r, (150, 340, 420, 520), lit), 2)))
    play(False); far = [q for q in s if q[0] > 2.2]; ck("효과 넣은 이미지가 미끄러져 들어와 자리 잡음", far and min(q[1] for q in far) > .95 and any(q[1] < .6 for q in s if q[0] < .6), s[::3]); grab("live_img")
    log = open(data + "/editor.log", encoding="utf-8").read(); L = [x for x in log.splitlines() if "바로 얹" in x]; ck("재생 화면에 얹는 중 오류 없음", "바로 얹기 실패" not in log, L[-5:]); ck("화면 오류 없음", not err, err[:2]); b.close()
finally:
    srv.terminate(); xv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

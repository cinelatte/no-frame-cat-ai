"""중간본 62: 그래픽이 화면에서 본 모습 그대로 재생·내보내기에 나가는지 (자리·색·시간을 숫자로 잰다), 도착 시간 계산이 파이썬과 화면에서 같은지.
    python3 lab/130_gfx_render.py [pcenv 파이썬]"""
import base64, glob, json, os, random, subprocess, sys, tempfile, time, urllib.request
import numpy as np, cv2
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
from nfcore import gfx
PY = sys.argv[1] if len(sys.argv) > 1 else sys.executable; PORT = 8842; T = 705600000; fails = []
OUT = "/tmp/nfc_ui_62r"; os.makedirs(OUT, exist_ok=True); W, H = 1920, 1080; tmp = tempfile.mkdtemp();      # 프로젝트 화면은 늘 1920x1080이다 (4K는 내보낼 때 늘린다)
data = tmp + "/data"; exp = tmp + "/out"; os.makedirs(exp)


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


def run(*a): r = subprocess.run(["ffmpeg", "-v", "error", "-y", *a], capture_output=True); assert not r.returncode, r.stderr[-500:]


TAG = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
for n, c, tg in (("A", "0x38424e", TAG), ("B", "0xc8d2dc", [])):           # B는 색 정보가 없는 영상
    run("-f", "lavfi", "-i", f"color=c={c}:s={W}x{H}:r=24:d=6", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-crf", "8", *tg, f"{tmp}/{n}.mp4")


def frame(path, t):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t - .002):.4f}", "-i", path, "-frames:v", "1", "-vf", f"scale={W}:{H}:in_color_matrix=bt709:in_range=tv:out_range=pc,format=bgr24", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(r, np.uint8).reshape(H, W, 3).astype(np.float32)


BG = [[int(round(float(v))) for v in frame(f"{tmp}/{n}.mp4", 1)[500, 900][::-1]] for n in "AB"]      # 바탕은 불러온 영상을 그대로 푼 색


srv = subprocess.Popen([PY, HERE + "/devserver2.py", str(PORT), data], env={**os.environ, "NFC_DEV_FILES": f"{tmp}/A.mp4|{tmp}/B.mp4", "NFC_SEAM_AUTO": "0", "NFC_DEV_EXPORT": exp}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
GS = [
    (0, 12, {"type": "route", "pts": [{"x": 1250, "y": 90}, {"x": 1400, "y": 210, "stop": 1, "name": "파주"}, {"x": 1480, "y": 300}, {"x": 1700, "y": 360, "stop": 1}, {"x": 1820, "y": 520, "stop": 1, "name": "서울"}], "color": "#ff4b3e", "w": 8, "ow": 3, "oc": "#000000", "dr": 13, "dc": "#ffffff", "hold": .5, "head": "dot", "pop": "pop", "ns": 34, "nc": "#ffffff", "sh": 25, "fx": {"out": {"k": "fade", "d": .5}}}),
    (0, 5, {"type": "text", "text": "침투조의 길\nfont test", "size": 100, "b": 1, "align": "c", "color": "#ffffff", "lh": 1.25, "sh": 45, "box": {"x": 120, "y": 120, "w": 1, "h": 1}, "fx": {"in": {"k": "type", "d": 1.5}, "out": {"k": "slide", "d": .6, "dir": "l", "dist": 140}}}),
    (1, 8, {"type": "shape", "shape": "rect", "box": {"x": 300, "y": 600, "w": 400, "h": 240}, "bg": "#20a060", "bgA": 100, "fx": {"in": {"k": "grow", "d": .5}}}),
    (1, 8, {"type": "shape", "shape": "rect", "box": {"x": 800, "y": 600, "w": 200, "h": 240}, "bg": "#3050e0", "bgA": 50, "fx": {}}),
    (2, 8, {"type": "bubble", "shape": "round", "r": 26, "text": "이쪽으로 가자", "size": 50, "color": "#14171c", "bg": "#ffffff", "bw": 4, "bc": "#d02020", "pad": 20, "box": {"x": 1150, "y": 640, "w": 420, "h": 150}, "tail": {"x": 1250, "y": 930}, "fx": {"in": {"k": "reveal", "d": .8, "dir": "u"}, "loop": {"k": "drift", "amp": 12, "sec": 4}}}),
    (3, 6, {"type": "arrow", "pts": [{"x": 200, "y": 980}, {"x": 500, "y": 900}, {"x": 900, "y": 1000}], "color": "#ffd666", "w": 14, "hs": 24, "ow": 3, "oc": "#000000", "fx": {"in": {"k": "reveal", "d": .7, "dir": "l"}, "out": {"k": "fade", "d": .4}}}),
]
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); err = []
    page.on("pageerror", lambda e: err.append(str(e))); ev, wait = page.evaluate, page.wait_for_timeout
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v"); page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.media.length === 2", timeout=90000); wait(1500)
    # 도착 시간: 화면과 파이썬
    random.seed(4); rs = []
    for _ in range(300):
        pts = [{"x": random.randint(0, 1900), "y": random.randint(0, 1000), **({"stop": 1} if random.random() < .6 else {}), **({"at": random.randint(-2, 12) * T} if random.random() < .3 else {})} for _ in range(random.randint(2, 9))]
        rs.append([{"type": "route", "pts": pts, "fx": {"out": {"k": "fade", "d": random.choice([0, .5, 2])}}}, random.choice([0, 3 * T]), random.choice([1, 5, 30]) * T])
    js = ev("rs => rs.map(r => NFCGfx.routeTimes(...r))", rs); py = [gfx.times(*r) for r in rs]
    ck("도착 시간 300가지가 화면과 파이썬에서 같음", all(len(a) == len(q) and all(abs(x - y) < 50 for x, y in zip(a, q)) for a, q in zip(js, py)))
    # 이미지 효과 (중간본 63): 화면의 state와 파이썬의 move
    q = []
    for _ in range(400):
        one = lambda: {"k": random.choice(["fade", "reveal", "slide", "grow"]), "d": random.choice([.3, .5, 1.2, 4]), "dir": random.choice("lrud"), "dist": random.randint(10, 900)}      # noqa: E731
        fx = {s: one() for s in ("in", "out") if random.random() < .7}
        if random.random() < .5: fx["loop"] = {"k": "drift", "amp": random.randint(1, 60), "sec": random.choice([1, 3, 5.5]), "ph": random.choice([0, 1.7])}
        d = random.choice([1, 5, 12]) * T; q.append([fx, d, random.randint(0, d // (T // 24)) * (T // 24)])
    js = ev("q => q.map(([fx, d, t]) => NFCGfx.state({type: 'image', fx}, {start: 0, dur: d}, t))", q); bad = []
    for (fx, d, t), s in zip(q, js):
        m = gfx.move(gfx.clean_ani(fx) or {}, d, t); rv = m["rv"][-1] if m["rv"] else None
        if max(abs(m[k] - s[k]) for k in ("a", "dx", "dy")) > .011 or abs(m["k"] - s["k"]) > .0006 or (rv is None) != (s["rv"] is None) or (rv and (rv[0] != s["rv"]["d"] or abs(rv[1] - s["rv"]["p"]) > .002)): bad.append((fx, d, t, m, s))
    ck("이미지 효과 400가지가 화면과 파이썬에서 같음", not bad, bad[:1])
    for at, d, g in GS:
        r = ev("async ([g, at, d]) => { await NFCGfx.ready(g); g = NFCGfx.refit(g); const r = await __nfcTest.api.add_gfx(g, at, null, NFCGfx.fit(g), d); __nfcTest.apply(r); return r.ok ? r.made : r.error; }", [g, at * T, d * T])
        assert r.startswith("c"), r
    want = lambda: ev("__nfcTest.api.gfx_jobs().then(r => r.jobs.length)")
    t0 = time.time()
    while time.time() - t0 < 120 and not (want() == 0 and len(glob.glob(data + "/cache/gfx/*.mov")) >= len(GS)): wait(300)
    ck("그림 만들기", len(glob.glob(data + "/cache/gfx/*.mov")) >= len(GS), f"{time.time() - t0:.1f}초")
    page.wait_for_function("!__nfcState.compPending.length", timeout=180000); ck("재생용 합성이 모두 준비됨", True, f"{time.time() - t0:.1f}초")
    # 내보내기
    t1 = time.time(); ev("__nfcTest.api.export_start('video', {size: 'orig'})"); f = None
    while time.time() - t1 < 400:
        f = next(iter(glob.glob(exp + "/*.mp4")), None)
        if f and not f.endswith(".part.mp4"): break
        wait(500)
    ck("내보내기", bool(f) and not f.endswith(".part.mp4"), f"{time.time() - t1:.0f}초")
    shot = """async ([t, bg]) => { const c = document.createElement('canvas'); c.width = CW; c.height = CH; const x = c.getContext('2d'); x.fillStyle = bg; x.fillRect(0, 0, CW, CH);
      for (const tr of __nfcState.v.tracks) for (const k of tr.clips) if (k.data.gfx && k.start <= t * 705600000 && t * 705600000 < k.start + k.dur) { const o = new OffscreenCanvas(CW, CH); NFCGfx.draw(o.getContext('2d'), k.data.gfx, NFCGfx.state(k.data.gfx, k, t * 705600000)); x.drawImage(o, 0, 0); } return c.toDataURL('image/png'); }""".replace("CW", str(W)).replace("CH", str(H))

    def compare(path, t, off=0.0):
        a = frame(path, t - off); bg = [round(float(v)) for v in a[400, 960][::-1]]           # 바탕은 그 장에서 그래픽이 없는 곳의 색 (압축으로 1쯤 다르다)
        e = cv2.imdecode(np.frombuffer(base64.b64decode(ev(shot, [t, "#%02x%02x%02x" % tuple(bg)]).split(",")[1]), np.uint8), 1).astype(np.float32); d = np.abs(a - e)
        cv2.imwrite(f"{OUT}/{t:.3f}_a.png", a.astype(np.uint8)); cv2.imwrite(f"{OUT}/{t:.3f}_e.png", e.astype(np.uint8))
        def near(i, j):     # 한 픽셀이나 한 장 어긋나면 값이 커진다
            return float(np.abs(np.roll(a, (i, j), (0, 1))[40:-40, 40:-40] - e[40:-40, 40:-40]).mean())
        return float(d.mean()), float(np.percentile(d, 99.5)), min((near(i, j), (i, j)) for i in (-1, 0, 1) for j in (-1, 0, 1))[1]
    for fr in (0, 7, 20, 47, 75, 106, 117, 130, 150, 191, 230, 270, 284):
        t = fr / 24; m, hi, at = compare(f, t); ck(f"내보낸 {t:.2f}초 = 화면에서 그린 모습", m < .6 and hi < 14 and at == (0, 0), f"평균 차이 {m:.2f}, 99.5% {hi:.0f}, 어긋남 {at}")
    a = frame(f, 3); rgb = lambda x, y: [round(float(v)) for v in a[y, x][::-1]]
    a2 = frame(f, 7)
    for n, q in (("불투명한 상자의 색", a), ("색 정보가 없는 영상 위에서도 같은 색", a2)):
        c = [round(float(v)) for v in q[720, 500][::-1]]; ck(n, all(abs(u - v) <= 4 for u, v in zip(c, (0x20, 0xa0, 0x60))), c)
    mix = [(x + y) / 2 for x, y in zip((0x30, 0x50, 0xe0), BG[0])]
    ck("반투명 상자의 색", all(abs(u - v) <= 4 for u, v in zip(rgb(900, 720), mix)), f"{rgb(900, 720)} / {mix}"); ck("그래픽이 없는 곳의 바탕색은 그대로", all(abs(u - v) <= 2 for u, v in zip(rgb(960, 400), BG[0])), rgb(960, 400))
    # 재생용 합성도 같은지: 지금 재생 목록이 가리키는 조각
    comps = glob.glob(data + "/cache/render/comp-*.mp4"); cs = [c for c in comps if not c.endswith("-x.mp4") and float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", c], capture_output=True, text=True).stdout or 0) > .3]
    ss = ev("""t => { const e = [0, __nfcState.v.end]; for (const tr of __nfcState.v.tracks) if (tr.kind === 'video') for (const c of tr.clips) e.push(c.start, c.start + c.dur); return [...new Set(e)].sort((a, b) => a - b).map(x => x / 705600000); }""", 0)
    best = (99, 99, 0)
    for c in cs:                                                        # 어느 구간의 조각인지 모르므로 모든 구간의 가운데와 견주어 가장 가까운 것
        L = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", c], capture_output=True, text=True).stdout)
        for a0, a1 in zip(ss, ss[1:]):
            if abs(a1 - a0 - L) < .05: best = min(best, compare(c, round((a0 + a1) / 2 * 24) / 24, a0), key=lambda x: x[0])
    ck("재생용 합성도 같은 모습", best[0] < 1.5 and best[2] == (0, 0), best)
    # 나눈 경로가 이어지는지
    cid = ev("__nfcState.v.tracks.flatMap(t => t.clips).find(c => c.data.gfx && c.data.gfx.type === 'route').id"); seen = "t => { const L = __nfcState.v.tracks.flatMap(t => t.clips).filter(c => c.data.gfx && c.data.gfx.type === 'route' && c.start <= t && t < c.start + c.dur); return L.map(c => { const s = NFCGfx.state(c.data.gfx, c, t); return [s.go, s.dots, s.a]; }); }"
    ts = [round(x * T / 24) * 24 // 24 for x in range(0, 270, 9)]; was = [ev(seen, x) for x in ts]
    ev(f"__nfcTest.api.do('split', {{t: {5 * T}, clip_ids: ['{cid}']}}).then(__nfcTest.apply)"); wait(800); now = [ev(seen, x) for x in ts]
    ck("경로를 나눠도 선과 점이 그대로 이어짐", all(len(q) == 1 and abs(q[0][0] - w[0][0]) < .1 and all(abs(i - j) < .02 for i, j in zip(q[0][1], w[0][1])) for w, q in zip(was, now)), f"{len(ts)}곳")
    ck("화면 오류 없음", not err, "; ".join(err)[:300]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

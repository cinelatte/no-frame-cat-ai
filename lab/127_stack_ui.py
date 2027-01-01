"""소리 쌓기 화면 시험 (중간본 61-1): 미디어 목록의 소리를 무비 위로 끌어다 놓기 · 미리 본 자리 · 층 쌓기 · 맨 위 빈 곳 · 두 번 누르기와 N · Ctrl.
    python3 lab/127_stack_ui.py "a.mp4|b.mp4" "음악.wav|효과음.wav|비명.wav" [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8827
PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_611"; os.makedirs(OUT, exist_ok=True); fails = []


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp()
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), data], env={**os.environ, "NFC_DEV_FILES": sys.argv[1] + "|" + sys.argv[2], "NFC_SEAM_AUTO": "0"}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.clips.length >= 2)", timeout=120000); page.wait_for_function("Object.keys(__nfcState.waves).length >= 5", timeout=120000); page.wait_for_timeout(1200)
    T = lambda: page.evaluate("__nfcState.v.tracks.map(t => ({id: t.id, kind: t.kind, clips: t.clips.map(c => ({id: c.id, media: c.media, s: c.start / __nfcState.v.tps, d: c.dur / __nfcState.v.tps}))}))")
    med = page.evaluate("Object.fromEntries(__nfcState.v.media.map(m => [m.name.split('.')[0], [m.id, m.kind]]))"); S3 = [os.path.basename(f).split(".")[0] for f in sys.argv[2].split("|")]
    of = lambda n: [(i, c) for i, t in enumerate(T()) for c in t["clips"] if c["media"] == med[n][0]]
    movie = lambda: [(c["media"], round(c["s"], 3), round(c["d"], 3)) for t in T()[:2] for c in t["clips"]]; m0 = movie()
    ck("불러오면 소리 파일은 무비 뒤가 아니라 위의 소리 트랙에", len(m0) == 4 and len(T()) == 3 and [round(c["s"], 1) for c in T()[2]["clips"]][0] == 0, [len(t["clips"]) for t in T()])
    ids = [c["id"] for c in T()[2]["clips"]]; page.evaluate(f"(async () => {{ const a = __nfcTest.api; await a.do('delete_clips', {{clip_ids: {ids}}}); __nfcTest.apply(await a.do('remove_track', {{track_id: '{T()[2]['id']}'}})); __nfcState.pps = 60; }})()"); page.wait_for_timeout(500); page.keyboard.press("Control+z"); page.wait_for_timeout(300); page.keyboard.press("Control+y"); page.wait_for_timeout(500)
    R = lambda q, k=0: page.evaluate(f"(() => {{ const r = document.querySelectorAll({q!r})[{k}].getBoundingClientRect(); return {{x: r.x, y: r.y, width: r.width, height: r.height}}; }})()")
    box = lambda i: R(f'.lane > .clip[data-cid="{i}"]'); lane = lambda k: R("#lanes > .lane", len(T()) - 1 - k); sec = lambda x: (x - lane(0)["x"]) / page.evaluate("__nfcState.pps")

    def drop(n, x, y, shot=None, ctrl=False, go=True):
        it = R(f'.mitem[data-mid="{med[n][0]}"]'); page.mouse.move(it["x"] + 40, it["y"] + 15); page.mouse.down()
        if ctrl: page.keyboard.down("Control")
        page.mouse.move(x - 30, y - 10, steps=8); page.mouse.move(x, y, steps=3); page.wait_for_timeout(300); page.mouse.move(x, y); page.wait_for_timeout(250)
        g = page.evaluate("(() => { const e = document.querySelector('.landbox.snd'); return e ? [+e.dataset.at / __nfcState.v.tps, e.parentElement.dataset.tid || 'new'] : null; })()"); st = page.locator("#status").inner_text()
        if shot: page.screenshot(path=f"{OUT}/{shot}.png")
        if go: page.mouse.up()
        if ctrl: page.keyboard.up("Control")
        page.wait_for_timeout(600); return g, st
    v2 = T()[0]["clips"][1]; q = box(v2["id"]); y0 = lane(0)["y"] + 30
    g, st = drop(S3[1], q["x"] + 90, y0, "1_drag"); c = of(S3[1])
    ck("무비 2 위에 놓기 → 놓은 시간 그대로 위층에", len(c) == 1 and c[0][0] == 2 and abs(c[0][1]["s"] - (v2["s"] + 1.5)) < .05 and g and g[1] == "new" and abs(g[0] - c[0][1]["s"]) < .001, f"{c[0][1]['s']:.2f}초 / {st}")
    ck("무비는 밀리지 않음", movie() == m0); ck("놓은 소리가 골라짐", page.evaluate("[...__nfcState.sel]") == [c[0][1]["id"]]); ck("표시가 남지 않음", page.locator(".landbox, #newLane, .dropline, .snapline").count() == 0)
    g, st = drop(S3[2], q["x"] + 110, y0, "2_second"); c = of(S3[2]); ck("같은 자리에 하나 더 → 그 위층에", c[0][0] == 3 and movie() == m0 and g[1] == "new", f"{c[0][1]['s']:.2f}초 {len(T())}트랙")
    a1 = T()[1]["clips"][0]; g, st = drop(S3[0], box(a1["id"])["x"] + 4, lane(1)["y"] + 30, "3_music"); c = of(S3[0]); ck("배경음악을 무비 소리 위에 놓기 → 시작에 딱 붙고 또 한 층", c[0][1]["s"] == 0 and c[0][0] == 4 and movie() == m0, f"{c[0][1]['s']:.2f}초 {len(T())}트랙")
    vis = lambda q: (lambda r, s: r["y"] >= s["y"] + 31 and r["y"] + r["height"] <= s["y"] + s["height"] + 1)(q, page.evaluate("(() => { const e = document.querySelector('#scroller'), r = e.getBoundingClientRect(); return {y: r.y, height: e.clientHeight}; })()"))
    ck("방금 얹은 소리가 화면에 보임", vis(box(c[0][1]["id"]))); page.screenshot(path=f"{OUT}/4_stacked.png"); page.evaluate("document.querySelector('#scroller').scrollTop = 1e6"); page.wait_for_timeout(300)
    page.evaluate("(async () => __nfcTest.apply(await __nfcTest.api.do('add_track', {kind: 'audio', track_id: 'zz'})))()"); page.wait_for_timeout(400); ck("층이 늘어도 무비가 화면에 남음", vis(box(v2["id"]))); ck("트랙 이름 칸도 같은 높이", abs(page.evaluate("document.querySelector('.thead.pin').getBoundingClientRect().y - document.querySelector(`.lane[data-tid=\"${document.querySelector('.thead.pin').dataset.tid}\"]`).getBoundingClientRect().y")) < 1.5); page.keyboard.press("Control+z"); page.wait_for_timeout(400); g, st = drop(S3[1], q["x"] - 120, lane(2)["y"] + 30); c = of(S3[1]); ck("놓은 소리 트랙이 비었으면 거기", len(c) == 2 and {x[0] for x in c} == {2} and len(T()) == 5 and g[1] == T()[2]["id"])
    page.evaluate("document.querySelector('#scroller').scrollTop = 0"); page.wait_for_timeout(200)
    n = len(T()); g, st = drop(S3[2], q["x"] + 200, R("#lanes > .lane")["y"] - 12); ck("맨 위 빈 곳에 놓으면 새 트랙", len(T()) == n + 1 and g[1] == "new" and len(T()[-1]["clips"]) == 1); page.keyboard.press("Control+z"); page.wait_for_timeout(400); ck("되돌리기 한 번", len(T()) == n); page.evaluate("document.querySelector('#scroller').scrollTop = 1e6"); page.wait_for_timeout(200); y0 = lane(0)["y"] + 30
    drop(S3[2], q["x"] + 200, y0, go=False); page.keyboard.press("Escape"); page.mouse.up(); page.wait_for_timeout(400)
    r = page.locator("#ruler").bounding_box(); page.mouse.click(lane(0)["x"] + 60 * 3, r["y"] + 10); page.wait_for_timeout(200); k = len(of(S3[1])); page.locator(f'.mitem[data-mid="{med[S3[1]][0]}"]').dblclick(); page.wait_for_timeout(600); c = of(S3[1])
    ck("두 번 누르면 재생 위치에 얹기", len(c) == k + 1 and any(abs(x[1]["s"] - 3) < .05 for x in c) and movie() == m0, [round(x[1]["s"], 2) for x in c]); page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    mv = next(v[0] for v in med.values() if v[1] == "video"); page.locator(f'.mitem[data-mid="{mv}"]').dblclick(); page.wait_for_timeout(700); ck("무비를 두 번 누르면 맨 뒤 무비에 붙음", [c["media"] for c in T()[0]["clips"]][-1] == mv and len(T()[0]["clips"]) == 3 and movie()[:2] == m0[:2]); page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 무비를 더 넣어도 음악은 그대로
    mu = of(S3[0])[0][1]; n1 = list(med)[0]; it = next(k for k, v in med.items() if v[1] == "video"); g, st = drop(it, q["x"] + 6, y0); c = of(S3[0]); ck("무비를 사이에 끼워도 음악은 갈라지지 않음", len(c) == 1 and c[0][1]["s"] == mu["s"] and abs(c[0][1]["d"] - mu["d"]) < .001 and len(T()[0]["clips"]) == 3); page.screenshot(path=f"{OUT}/5_insert.png"); page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    drop(S3[1], q["x"] + 60, y0, ctrl=True); ck("Ctrl로 놓으면 전처럼 사이에 끼우기", movie() != m0); page.keyboard.press("Control+z"); page.wait_for_timeout(300); ck("되돌리면 처음 그대로", movie() == m0)
    ck("화면 오류 없음", not errors, "; ".join(errors)[:300]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

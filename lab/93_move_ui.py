"""끌어 옮기기·음량선 화면 시험 (중간본 46). 서버는 스스로 띄운다.
    python3 lab/93_move_ui.py "a.mp4|b.mp4|c.mp4|d.mp4" [pcenv 파이썬]
끌 때마다 미리 보인 자리(.landbox)와 놓은 뒤 자리가 같은지, 영상과 그 소리가 어긋나지 않는지를 함께 본다."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8793
FILES = sys.argv[1]; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_move"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


data = tempfile.mkdtemp()
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), data], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0"},
                       stdout=subprocess.DEVNULL, stderr=open("/tmp/nfc_ui_move/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try:
        urllib.request.urlopen(URL, timeout=1); break
    except OSError:
        time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    n = len(FILES.split("|"))
    page.keyboard.press("Control+i")
    page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'audio' && t.clips.length === {n})", timeout=120000)
    page.wait_for_function("Object.keys(__nfcState.waves).length > 0", timeout=120000)
    page.wait_for_timeout(1500)
    page.evaluate("__nfcState.snap = false; __nfcState.pps = 18"); page.keyboard.press("Control+z"); page.wait_for_timeout(300); page.keyboard.press("Control+y"); page.wait_for_timeout(500)
    V = lambda: page.evaluate("__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => [c.id, c.start, c.dur, c.link])")
    T = lambda: page.evaluate("Object.fromEntries(__nfcState.v.tracks.flatMap(t => t.clips.map(c => [c.id, [t.id, c.start, c.src_in, c.link, t.kind, c.dur]])))")
    PPS = lambda: page.evaluate("__nfcState.pps / __nfcState.v.tps")

    def box(cid):
        for _ in range(5):                                   # 재는 순간 타임라인을 다시 그리면 None이 온다 → 다시 잰다
            r = page.locator(f'.lane > .clip[data-cid="{cid}"]').bounding_box()
            if r: return r
            page.wait_for_timeout(200)

    def in_sync():
        v = {}
        for i, (tid, st, src, link, kind, dur) in T().items():
            if link: v.setdefault(link, {}).setdefault(kind, []).append((st, src, dur))
        return all(sorted(x.get("video", [])) == sorted(x.get("audio", [])) for x in v.values())

    def drag(cid, dx, dy=0, at=.5, y=None, keys=(), shot=None, drop=True):
        rest0 = page.evaluate("Object.fromEntries([...document.querySelectorAll('.lane > .clip')].map(x => [x.dataset.cid, Math.round(x.getBoundingClientRect().x)]))")
        q = box(cid); x0 = q["x"] + q["width"] * at; y0 = q["y"] + (q["height"] * .75 if y is None else y)
        page.mouse.move(x0, y0); page.mouse.down()
        for k in keys: page.keyboard.down(k)
        page.mouse.move(x0 + dx / 2, y0 + dy / 2, steps=6); page.mouse.move(x0 + dx, y0 + dy, steps=6); page.wait_for_timeout(350)
        lane0 = page.evaluate("document.querySelector('.lane').getBoundingClientRect().x")
        land = sorted((e["tid"], round(e["x"] - lane0)) for e in page.evaluate("[...document.querySelectorAll('.landbox')].map(x => ({tid: x.parentElement.dataset.tid, x: x.getBoundingClientRect().x}))"))
        others = page.evaluate("Object.fromEntries([...document.querySelectorAll('.lane > .clip:not(.ghost)')].map(x => [x.dataset.cid, Math.round(x.getBoundingClientRect().x)]))")
        line = page.evaluate("[...document.querySelectorAll('.landline')].map(x => [x.parentElement.dataset.tid, x.dataset.after, x.dataset.before, x.getBoundingClientRect().x])")
        fl = page.evaluate("[...document.querySelectorAll('#dragFloat > .clip')].map(x => { const r = x.getBoundingClientRect(); return [r.x, r.y]; })")
        tip = page.locator("#dragTip").inner_text() if page.locator("#dragTip").count() else ""
        if shot: page.screenshot(path=f"{OUT}/{shot}.png")
        ids = page.evaluate("[...document.querySelectorAll('.lane > .clip.ghost')].map(x => x.dataset.cid)")
        if not drop: page.keyboard.press("Escape")
        page.mouse.up()
        for k in keys: page.keyboard.up(k)
        page.wait_for_timeout(350)
        if drop:
            lane0 = page.evaluate("document.querySelector('.lane').getBoundingClientRect().x")
            t = T(); got = sorted((t[i][0], round(box(i)["x"] - lane0)) for i in ids)
            if line:                                       # 클립 사이에 끼우기: 선을 사이에 둔 두 클립 사이에 놓였는지
                tid, af, be, _ = line[0]; row = page.evaluate(f"__nfcState.v.tracks.find(t => t.id === '{tid}').clips.map(c => c.id)"); k = [row.index(i) for i in ids if i in row]
                check("   세로 선 자리 = 놓인 자리", bool(k) and (row[min(k) - 1] if min(k) else "") == af and (row[max(k) + 1] if max(k) + 1 < len(row) else "") == be, (af, be))
                got = [g for g in got if g[0] != tid]
            same = len(land) == len(got) and all(a[0] == b_[0] and abs(a[1] - b_[1]) <= 1 for a, b_ in zip(land, got))
            check("   끌기가 옮기기로 잡힘", bool(ids))
            if "소리 트랙" not in tip:
                check("   놓일 자리 표시 = 놓인 자리", same, "" if same else f"{land} / {got}")
            far = [i for i in others if abs(rest0[i] - others[i]) > 1]
            check("   끄는 동안 다른 클립은 가만히", not far, "" if not far else f"{[(rest0[i], others[i]) for i in far]}")
            check("   잡은 클립이 커서를 위아래·옆으로 따라옴", any(abs(a_ - (q["x"] + dx)) < 3 and abs(b_ - (q["y"] + dy)) < 3 for a_, b_ in fl) or page.evaluate("document.querySelector('#scroller').scrollLeft") > 0 or q["x"] + dx < lane0, f"{fl} / {q['x'] + dx:.0f},{q['y'] + dy:.0f}")
        return tip

    v0 = V(); a, bb, c, dd = [x[0] for x in v0[:4]]; start = T()
    snd = lambda cid: next(i for i, x in T().items() if x[4] == "audio" and x[3] and x[3] == T()[cid][3])
    # 1. 영상 클립을 다른 클립 위로 → 순서 바꾸기
    w = box(a)["width"]
    tip = drag(dd, box(a)["x"] + w * .75 - (box(dd)["x"] + box(dd)["width"] / 2), shot="1_order")
    check("영상을 1번 위 뒤쪽에 놓기 → 1번 뒤로", [x[0] for x in V()][:4] == [a, dd, bb, c], tip.replace("\n", " "))
    check("소리도 함께", in_sync())
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 2. 소리 파형을 잡아도 영상과 함께 옮겨진다
    sb = snd(c)
    drag(sb, 40, at=.4)
    check("소리 파형을 잡고 끌어도 영상과 함께 그 자리에", in_sync() and V()[2][1] > v0[2][1], f"{(V()[2][1] - v0[2][1]) * PPS():.0f}px 이동")
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 3. 살짝만 옮겨도 튕기지 않는다
    drag(bb, 30)
    check("붙어 있는 클립을 30px 옮기기 → 튕기지 않음", abs((V()[1][1] - v0[1][1]) * PPS() - 30) < 2 and in_sync(), f"{(V()[1][1] - v0[1][1]) * PPS():.1f}px")
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 4. 자른 조각 옮기기
    page.evaluate(f"__nfcTest.api.do('split', {{t: {v0[0][2] // 2 // page.evaluate('__nfcState.v.frame') * page.evaluate('__nfcState.v.frame')}}})"); page.keyboard.press("Control+y")
    page.evaluate("__nfcTest.api.state ? 0 : 0"); page.keyboard.press("Control+z"); page.wait_for_timeout(200); page.keyboard.press("Control+y"); page.wait_for_timeout(400)
    vs = V(); check("자르기", len(vs) == n + 1, len(vs))
    piece = vs[1][0]
    drag(piece, box(vs[-1][0])["x"] + box(vs[-1][0])["width"] + 40 - box(piece)["x"], at=.2, shot="2_piece")
    check("자른 뒷조각을 맨 뒤 빈 곳으로", V()[-1][0] == piece and V()[1][1] > V()[0][1] + V()[0][2] and in_sync())
    page.keyboard.press("Control+z"); page.wait_for_timeout(200); page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 5. Shift: 뒤 전체
    tip = drag(bb, 90, keys=("Shift",), shot="3_shift")
    v = V(); gaps = [v[i][1] - v0[i][1] for i in range(4)]
    check("Shift+끌기 → 뒤 전체가 같은 간격으로", gaps[0] == 0 and gaps[1] > 0 and len(set(gaps[1:])) == 1 and in_sync(), tip.replace("\n", " "))
    # 6. 자석
    page.locator('.thead button[data-tact="magnet"]:not([disabled])').last.click(); page.wait_for_timeout(400)
    v = V(); check("자석 켜기 → 빈틈이 닫힘", all(v[i][1] + v[i][2] == v[i + 1][1] for i in range(3)) and v[0][1] == 0 and in_sync())
    drag(a, box(c)["x"] + box(c)["width"] * .8 - box(a)["x"] - w / 2, shot="4_magnet")
    v = V(); check("자석: 끌면 순서만 바뀜", [x[0] for x in v][:4] == [bb, c, a, dd] and all(v[i][1] + v[i][2] == v[i + 1][1] for i in range(3)) and in_sync())
    for _ in range(3): page.keyboard.press("Control+z"); page.wait_for_timeout(200)
    check("되돌리면 처음과 같음", T() == start)
    # 7. Alt: 소리만
    tip = drag(sb, 60, keys=("Alt",), at=.4, shot="5_alt")
    t = T(); check("Alt+끌기 → 소리만 그 자리에 (다른 소리와 겹치면 빈 소리 트랙)", t[c][1] == start[c][1] and abs((t[sb][1] - start[sb][1]) * PPS() - 60) < 2, tip.replace("\n", " "))
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 8. Esc
    drag(bb, 200, drop=False); check("Esc → 취소", T() == start and page.locator(".landbox, .landline, #newLane, #dragFloat, #dragTip").count() == 0)
    # 9. 이미 있는 고르기: Shift+누르기
    q = box(a); page.mouse.click(q["x"] + 40, q["y"] + 30); page.keyboard.down("Shift"); q = box(c); page.mouse.click(q["x"] + 40, q["y"] + 30); page.keyboard.up("Shift"); page.wait_for_timeout(200)
    check("Shift+누르기는 그대로 여러 개 고르기", page.evaluate("__nfcState.sel.size") == 2)

    # ── 음량선 ──
    FX = lambda cid: page.evaluate(f"__nfcState.v.tracks.flatMap(t => t.clips).find(c => c.id === '{cid}').fx.map(f => [f.kind, f.p])")
    gain = lambda cid: next((f[1] for f in FX(cid) if f[0] == "gain"), None)
    s = [snd(x) for x in (a, bb, c, dd)]

    def line(cid, fx=.5):
        q = box(cid); g = page.evaluate(f"""(() => {{ const v = document.querySelector('.clip[data-cid="{cid}"] .vol'), r = v.ownerSVGElement.getBoundingClientRect(), x = {q['width'] * fx};
            const p = [...v.points]; let i = 1; while (i < p.length - 1 && p[i].x < x) i++; const a = p[i - 1], b = p[i]; return [r.x + x, r.y + a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x)]; }})()""")
        return g

    for _ in range(2): page.keyboard.press("Control+Equal"); page.wait_for_timeout(200)          # 점끼리 겹쳐 잡히지 않게 넓게
    page.evaluate("document.querySelector('#scroller').scrollLeft = 0"); page.wait_for_timeout(200)

    def pull(cid, dy, fx=.5, off=0, keys=(), shot=None):
        x, y = line(cid, fx); page.mouse.move(x, y + off); page.mouse.down()
        for k in keys: page.keyboard.down(k)
        page.mouse.move(x, y + off + dy, steps=5)
        tip = page.locator("#volTip").inner_text()
        if shot: page.screenshot(path=f"{OUT}/{shot}.png")
        page.mouse.up()
        for k in keys: page.keyboard.up(k)
        page.wait_for_timeout(450); return tip
    q = box(s[0]); page.mouse.click(q["x"] + 30, q["y"] + 8); page.wait_for_timeout(200)
    ink = lambda cid: page.evaluate(f"""(() => {{ const c = document.querySelector('.clip[data-cid="{cid}"] canvas.wave'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) n += d[i] > 0; return n; }})()""")
    i0 = ink(s[0])
    tip = pull(s[0], -5, off=5, shot="6_vol")
    check("선에서 5px 벗어나 잡아도 잡힘 · 값 표시", gain(s[0]) and 0 < gain(s[0])["db"] < 8 and "dB" in tip, f"{tip} / {gain(s[0])}")
    check("파형도 커짐", ink(s[0]) > i0 * 1.05, f"{i0} → {ink(s[0])}")
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 두 번 눌러 점 둘 → 그 사이만 낮추기 (바깥 지키는 점 둘은 프로그램이, 중간본 61)
    for fx in (.35, .65):
        x, y = line(s[0], fx); page.mouse.dblclick(x, y); page.wait_for_timeout(450)
    g = gain(s[0]); check("두 번 누르면 점", g and len(g.get("pts", [])) == 2 and all(abs(x[1]) < .11 for x in g["pts"]), str(g))
    pull(s[0], 10, shot="7_points")
    g = gain(s[0]); check("점 사이 선을 끌면 그 사이만", len(g["pts"]) == 4 and g["pts"][0][1] == g["pts"][3][1] == 0 and g["pts"][1][1] == g["pts"][2][1] < -1, str(g["pts"]))
    q = page.locator(f'.clip[data-cid="{s[0]}"] .vpt').nth(1).bounding_box()
    page.mouse.move(q["x"] + 5, q["y"] + 5); page.mouse.down(); page.mouse.move(q["x"] + 25, q["y"] - 2, steps=5); page.mouse.up(); page.wait_for_timeout(400)
    g2 = gain(s[0]); check("점 하나 끌기 (자리·크기)", g2["pts"][1][0] > g["pts"][1][0] and g2["pts"][1][1] > g["pts"][1][1] and g2["pts"][2] == g["pts"][2])
    q1, q2, qc = [page.locator(f'.clip[data-cid="{s[0]}"] .vpt').nth(k).bounding_box() for k in (1, 2)] + [page.locator(f'.lane > .clip[data-cid="{s[0]}"]').bounding_box()]
    pull(s[0], -4, fx=((q1["x"] + q2["x"]) / 2 + 5 - qc["x"]) / qc["width"], keys=("Shift",)); g3 = gain(s[0])
    dl = [round(y[1] - x[1], 1) for x, y in zip(g2["pts"], g3["pts"])]; check("Shift+끌기 → 점 전부 같은 만큼", min(dl) > 0 and max(dl) - min(dl) < .11, str(dl))
    q = page.locator(f'.clip[data-cid="{s[0]}"] .vpt').nth(1).bounding_box(); page.mouse.click(q["x"] + 5, q["y"] + 5, button="right")
    m = page.locator("#ctxmenu").inner_text(); page.locator("#ctxmenu >> text=이 음량 점 지우기").click(); page.wait_for_timeout(400)
    check("점 오른쪽 클릭 → 지우기", len(gain(s[0])["pts"]) == 3 and "모두 지우기" in m and "0 dB" in m, m.replace("\n", " / ")[:120])
    # 여러 개 함께
    q = box(a); page.mouse.click(q["x"] + 40, q["y"] + 30); page.keyboard.down("Shift")
    for z in (bb, c): q = box(z); page.mouse.click(q["x"] + 40, q["y"] + 30)
    page.keyboard.up("Shift"); page.wait_for_timeout(200)
    was = gain(s[0])["pts"]; tip = pull(s[1], 6, shot="8_many")
    d1, d2 = gain(s[1])["db"], gain(s[2])["db"]
    check("여러 클립 함께", abs(d1 - d2) < .11 and d1 < 0 and abs(gain(s[0])["pts"][0][1] - was[0][1] - d1) < .2 and gain(s[3]) is None and "3개" in tip, f"{tip} {d1} {d2}")
    page.mouse.click(*line(s[1], .8), button="right"); page.locator("#ctxmenu >> text=음량 0 dB로 되돌리기").click(); page.wait_for_timeout(400)
    check("오른쪽 클릭 → 0 dB로 되돌리기", all(gain(x) is None for x in s))
    # 트랙 높이
    q = page.locator(".thead .hz").last.bounding_box(); h0 = page.evaluate("document.querySelector('.lane[data-kind=\"audio\"]').offsetHeight")
    page.mouse.move(q["x"] + 20, q["y"] + 3); page.mouse.down(); page.mouse.move(q["x"] + 20, q["y"] - 57, steps=6); page.mouse.up(); page.wait_for_timeout(300)
    h1 = page.evaluate("document.querySelector('.lane[data-kind=\"audio\"]').offsetHeight"); check("소리 트랙 높이 끌기", abs(h1 - h0 - 60) <= 2, f"{h0} → {h1}")
    page.screenshot(path=f"{OUT}/9_height.png")
    page.reload(); page.wait_for_function("window.__nfcState && window.__nfcState.v && document.querySelector('.lane[data-kind=\"audio\"]')")
    page.wait_for_timeout(500); check("다시 켜도 높이 그대로", page.evaluate("document.querySelector('.lane[data-kind=\"audio\"]').offsetHeight") == h1)
    # 눈금자 Shift+끌기: 소리 클립을 골라 두었으면 그 트랙만
    q = box(s[1]); page.mouse.click(q["x"] + 30, q["y"] + 8); r = page.locator("#ruler").bounding_box(); page.keyboard.down("Shift")
    page.mouse.move(q["x"] + 20, r["y"] + 10); page.mouse.down(); page.mouse.move(q["x"] + 90, r["y"] + 10, steps=5); page.mouse.up(); page.keyboard.up("Shift"); page.wait_for_timeout(200)
    rg = page.evaluate("__nfcState.range"); check("소리 클립 고르고 눈금자 Shift+끌기 → 그 소리 트랙 구간", rg and rg.get("tid") and rg["t1"] > rg["t0"], str(rg))
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음"))
sys.exit(bool(fails))

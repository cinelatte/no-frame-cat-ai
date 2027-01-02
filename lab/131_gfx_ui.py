"""중간본 62 화면 시험: '그래픽' 탭에서 끌어 넣기, 화면에서 고치기, 이동 경로의 점과 시간, 효과, 내 모양, 저장과 열기.
    python3 lab/131_gfx_ui.py "a.mp4|b.mp4" [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8843; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_62"; os.makedirs(OUT, exist_ok=True); fails = []; T = 705600000


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp(); proj = data + "/시험.nfcp"
srv = subprocess.Popen([PY, HERE + "/devserver2.py", str(PORT), data], env={**os.environ, "NFC_DEV_FILES": sys.argv[1], "NFC_SEAM_AUTO": "0", "NFC_DEV_SAVE": proj, "NFC_DEV_OPEN": proj}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); err = []
    page.on("pageerror", lambda e: err.append(str(e))); ev, loc, wait, M, key = page.evaluate, page.locator, page.wait_for_timeout, page.mouse, page.keyboard.press; shot = lambda n: page.screenshot(path=f"{OUT}/{n}.png")
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v"); key("Control+i"); page.wait_for_function("__nfcState.v.media.length === 2", timeout=90000)
    page.wait_for_function("!__nfcState.jobsBusy", timeout=170000); wait(1200)
    R = lambda q: (lambda r: {"x": r["x"], "y": r["y"], "w": r["width"], "h": r["height"]})(loc(q).first.bounding_box()); mid = lambda q: (lambda r: (r["x"] + r["w"] / 2, r["y"] + r["h"] / 2))(R(q))
    gs = lambda: ev("__nfcState.v.tracks.flatMap(t => t.clips.map(c => ({...c, tid: t.id}))).filter(c => c.data.gfx).map(c => ({id: c.id, g: c.data.gfx, xf: c.data.xf, s: c.start / 705600000, d: c.dur / 705600000, src: c.src_in, tid: c.tid, name: c.name}))")
    one = lambda t: next(c for c in gs() if c["g"]["type"] == t); movies = lambda: ev("__nfcState.v.tracks.filter(t => t.kind === 'audio' || t.clips.some(c => c.media !== 'gfx')).map(t => t.clips.map(c => [c.start, c.dur]))")
    seek = lambda s: (ev(f"(async () => {{ await __nfcTest.api.seek({int(s * 24) * T // 24}); }})()"), wait(450)); cut = ev("__nfcState.v.tracks[0].clips[1].start / 705600000"); m0 = movies()
    def dnd(q, x, y, name=None):
        page.wait_for_function("!(__nfcState.compPending || []).length", timeout=90000); wait(400)          # 뒤에서 다시 그리면 시험용 끌기(움직임이 몇 번뿐)가 끊긴다. 진짜 마우스는 계속 알려 준다
        loc(q).scroll_into_view_if_needed(); wait(150); a = mid(q); M.move(*a); M.down(); M.move(a[0] + 20, a[1] + 20, steps=3); M.move(x - 15, y - 10, steps=8); M.move(x, y, steps=3); wait(200); M.move(x, y); wait(200); s = loc("#status").inner_text()
        if name: shot(name)
        M.up(); wait(900); return s
    def drag(a, c, keys=(), name=None):
        if os.environ.get("DBG"): print("drag", a, c, ev(f"(() => {{ const e = document.elementFromPoint({a[0]}, {a[1]}); return e.className + |+ e.id; }})()".replace("|", "' / '")))
        M.move(*a); M.down(); M.move(a[0] + 6, a[1] + 4, steps=2); M.move(c[0], c[1], steps=10); wait(80)
        if name: shot(name)
        M.up(); wait(600)
    cv = lambda: (lambda r: (r["x"], r["y"], r["w"] / 1920))(R("#stage .canvas")); at = lambda x, y: (cv()[0] + x * cv()[2], cv()[1] + y * cv()[2]); h = lambda k: f'#stage [data-gh="{k}"]'
    loc('[data-ptab="gfx"]').click(); wait(500); shot("1_tab"); ck("그래픽 탭: 모양 14가지", loc("#gfxList .gtile").count() == 14, loc("#gfxList .gtile").count())
    blank = ev("[...document.querySelectorAll('.gtile canvas')].filter(c => !new Uint32Array(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.buffer).some(v => v)).length"); ck("그림 단추가 모두 그려짐", blank == 0, blank)
    # ── 이동 경로를 화면 오른쪽 위에 끌어 놓기
    seek(0); v = R("#vbox"); k0 = v["w"]; s = dnd('[data-gid="route"]', v["x"] + v["w"] * .78, v["y"] + v["h"] * .28, "2_drop_stage"); r = one("route")
    ck("화면에 끌어 놓은 이동 경로", abs(r["s"]) < .01 and r["d"] == 5 and len(r["g"]["pts"]) == 3 and loc("#stage [data-gh]").count() == 3 + 4 + 1, s); X = (r["xf"]["x"] + r["xf"]["w"] / 2) / 1920; ck("놓은 자리에 생김 (오른쪽 위)", .68 < X < .88 and (r["xf"]["y"] + r["xf"]["h"] / 2) / 1080 < .4, f"{X:.2f}"); ck("무비와 소리는 그대로", movies() == m0)
    ck("바로 골라져 오른쪽 칸이 열림", loc("#insTitle").inner_text() == "이동 경로" and loc(".gsr").count() == 3)
    # 막대 끝을 끌어 두 번째 컷 끝까지
    c = R(".lane > .clip.gfx"); pps = ev("__nfcState.pps"); end = ev("__nfcState.v.end") / T; drag((c["x"] + c["w"] - 5, c["y"] + 12), (c["x"] + end * pps - 3, c["y"] + 12)); r = one("route"); ck("막대를 끝까지 늘리기", abs(r["d"] - end) < .05, r["d"])
    # 도착지 표시를 컷이 바뀌는 자리로
    g1 = mid('.gst[data-k="1"]'); c = R(".lane > .clip.gfx"); drag(g1, (c["x"] + cut * pps + 4, g1[1]), name="3_stop_drag"); r = one("route"); a1 = (r["g"]["pts"][1]["at"] - r["src"]) / T; ck("도착지 1이 컷이 바뀌는 시간에 딱 붙음", abs(a1 - cut) < 1e-6, f"{a1:.3f} = {cut:.3f}"); ck("옮긴 표시는 노란 테두리", loc(".gst.fix").count() == 1)
    gx = lambda t: ev(f"(() => {{ const c = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.data.gfx && c.data.gfx.type === 'route'), s = NFCGfx.state(c.data.gfx, c, {int(round(t * 24)) * T // 24}); return [s.go, s.dots]; }})()"); L = ev("(() => { const c = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.data.gfx && c.data.gfx.type === 'route'), l = NFCGfx.polyline(c.data.gfx); return l.at; })()")
    ck("그 시간에 선이 도착지 1에 닿고 점이 남음", abs(gx(cut)[0] - L[1]) < .5 and gx(cut - .1)[1][1] == 0 and gx(cut + .4)[1][1] == 1 and gx(end - .6)[1] == [1, 1, 1], [gx(cut)[0], L[1]]); ck("머무는 동안(0.5초) 선이 멈춤", abs(gx(cut + .45)[0] - L[1]) < .5 and gx(cut + 1.2)[0] > L[1] + 1)
    # 선을 눌러 꺾는 점, 끌기, 다음 도착지, 이름, 지우기
    seek(3); r = one("route"); q = ev("(() => { const c = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.data.gfx && c.data.gfx.type === 'route'), l = NFCGfx.polyline(c.data.gfx); return NFCGfx.cutLine(l, 0, l.at[1] * .5).pop(); })()"); M.click(*at(q[0], q[1])); wait(600); r = one("route"); ck("선을 누르면 꺾는 점", len(r["g"]["pts"]) == 4 and not r["g"]["pts"][1].get("stop")); ck("도착지 시간은 그대로", abs((r["g"]["pts"][2]["at"] - r["src"]) / T - cut) < 1e-6)
    q = [r["g"]["pts"][1]["x"], r["g"]["pts"][1]["y"]]; a = mid(h("p1")); drag(a, (a[0] + 40, a[1] - 30), name="4_bend"); n = one("route")["g"]["pts"][1]; kk = cv()[2]; ck("꺾는 점 끌기", abs(n["x"] - q[0] - 40 / kk) < 3 and abs(n["y"] - q[1] + 30 / kk) < 3, (n, q, kk))
    a = mid(h("plus")); M.click(*a); wait(600); r = one("route"); ck("＋를 누르면 다음 도착지", len(r["g"]["pts"]) == 5 and r["g"]["pts"][4].get("stop")); key("Delete"); wait(500); ck("Delete는 고른 점만 지움", len(one("route")["g"]["pts"]) == 4); key("Control+z"); wait(500); ck("되돌리기", len(one("route")["g"]["pts"]) == 5)
    a = mid(h("p4")); drag(a, (a[0] - 30, a[1] + 50)); I = loc('#gxIns [data-gk="pts.4.name"]'); I.click(); I.fill("서울"); key("Tab"); wait(600); r = one("route"); ck("도착지 이름", r["g"]["pts"][4].get("name") == "서울" and r["name"] == "이동 경로 · 서울"); nx = ev("(() => { const g = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.data.gfx && c.data.gfx.type === 'route').data.gfx, a = NFCGfx.nameLay(g, g.pts[4]).area; return [a.x, a.x + a.w, g.pts[4].x]; })()"); ck("이름이 화면 밖으로 나가지 않음", nx[0] >= 0 and nx[1] <= 1920, nx); seek(14.3); shot("5_route")
    a = mid(h("p1")); page.mouse.click(*a, button="right"); wait(200); page.get_by_text("도착지로 바꾸기").click(); wait(600); ck("꺾는 점을 도착지로", one("route")["g"]["pts"][1].get("stop") == 1 and loc(".gst:not([hidden])").count() == 5)
    b0 = one("route")["xf"]; c0 = at(b0["x"] + b0["w"] / 2, b0["y"] + b0["h"]); a = mid(h("se")); drag(a, (a[0] + 40, a[1] + 40)); b1 = one("route")["xf"]; ck("모서리로 경로 크기 (비율 그대로)", b1["w"] > b0["w"] + 20 and abs(b1["w"] / b1["h"] - b0["w"] / b0["h"]) < .03, [b0, b1])
    # ── 글자: 타임라인에 끌어 넣고 화면에서 고치기
    ln = R("#lanes"); sr = R("#scroller"); pps = ev("__nfcState.pps"); x = R(".lane > .clip.v:not(.gfx)")["x"]; s = dnd('[data-gid="title"]', x + 2 * pps + 3, R(".lane[data-kind='audio']")["y"] + 20, "6_drop_tl"); t = one("text"); ck("제목을 타임라인 2초에", abs(t["s"] - 2) < .1 and t["g"]["text"] == "제목", (t["s"], s)); ck("무비는 여전히 그대로", movies() == m0); ck("경로와 겹치므로 새 트랙", t["tid"] != one("route")["tid"])
    seek(4); f = R(f'#stage [data-gb="{t["id"]}"]'); M.dblclick(f["x"] + f["w"] / 2, f["y"] + f["h"] / 2); wait(400); ck("두 번 누르면 화면에서 글 고치기", loc("#gxEdit").count() == 1); page.keyboard.type("SEOUL 1968"); key("Enter"); page.keyboard.insert_text("침투조의 길"); wait(200); shot("7_typing"); key("Escape"); wait(700); t2 = one("text"); ck("고친 글이 들어가고 가운데가 그대로", t2["g"]["text"] == "SEOUL 1968\n침투조의 길" and abs((t2["xf"]["x"] + t2["xf"]["w"] / 2) - (t["xf"]["x"] + t["xf"]["w"] / 2)) <= 1, t2["xf"])
    a = mid(h("e")); w0 = t2["xf"]; drag(a, (a[0] - 190, a[1])); t3 = one("text"); ck("옆 손잡이: 줄 바꿈 너비 (글자 크기 그대로)", t3["g"]["size"] == t2["g"]["size"] and t3["xf"]["h"] > w0["h"] and t3["xf"]["w"] < w0["w"], t3["xf"]); key("Control+z"); wait(500)
    a = mid(h("se")); drag(a, (a[0] + 60, a[1] + 40)); ck("모서리: 글자 크기", one("text")["g"]["size"] > t2["g"]["size"] * 1.1, one("text")["g"]["size"])
    f = R(f'#stage [data-gb="{t["id"]}"]'); c2 = (f["x"] + f["w"] / 2, f["y"] + f["h"] / 2); ce = at(960, 540); drag(c2, (c2[0] + 30, c2[1] + 120)); drag((c2[0] + 30, c2[1] + 120), (ce[0] + 4, c2[1] + 60), name="8_guide"); t4 = one("text")["xf"]; ck("끌어 옮길 때 화면 가운데에 붙음", abs(t4["x"] + t4["w"] / 2 - 960) <= 1, t4)
    # 속성 칸
    i = loc('#gxIns input[type="number"][data-gk="size"]'); i.fill("80"); i.press("Tab"); wait(600); ck("크기를 숫자로", one("text")["g"]["size"] == 80); loc('#gxIns [data-gt="it"]').click(); wait(500); ck("기울임", one("text")["g"]["it"] == 1)
    ev("(() => { const q = document.querySelector('#gxIns [data-gk=\"color\"]'); q.value = '#ffcc00'; q.dispatchEvent(new Event('input', {bubbles: true})); q.dispatchEvent(new Event('change', {bubbles: true})); })()"); wait(600); ck("색", one("text")["g"]["color"] == "#ffcc00"); nf = loc('#gxIns select[data-gk="font"] option').count(); ck("글꼴 목록", nf > 1, nf)
    loc("#gxIns [data-gbg]").check(); wait(600); ck("뒤에 까는 상자", bool(one("text")["g"].get("bg"))); shot("9_inspector")
    u = ev("__nfcState.v.undo"); ck("되돌리기 이름", u == "그래픽 고치기", u)
    # ── 효과 끌어 놓기: 타임라인 막대 · 화면의 글자
    tb = f'.lane > .clip[data-cid="{t["id"]}"]'; loc('[data-ptab="fx"]').click(); wait(300); dnd('[data-gid="type"]', *mid(tb), "10_fx_drop"); g = one("text")["g"]; ck("타자기를 막대에 놓기", g["fx"]["in"]["k"] == "type", g["fx"]); seek(4); dnd('[data-gid="drift"]', *mid(f'#stage [data-gb="{t["id"]}"]')); g = one("text")["g"]; ck("떠다니기를 화면의 글자에 놓기", g["fx"]["loop"]["k"] == "drift" and g["fx"]["in"]["k"] == "type")
    rb = f'.lane > .clip[data-cid="{one("route")["id"]}"]'; dnd('[data-gid="type"]', *mid(rb)); ck("쓸 수 없는 효과는 넣지 않음 (경로에 타자기)", "fx" not in one("route")["g"])
    for k in ("fade", "reveal", "slide", "grow"): dnd(f'[data-gid="{k}"]', *mid(tb)); f2 = one("text")["g"]["fx"]; ck(f"효과 {k}", f2["in"]["k"] == k == f2["out"]["k"])
    loc('#gxIns [data-gfx="in"]').select_option("type"); wait(600); ck("속성 칸에서 효과 바꾸기", one("text")["g"]["fx"]["in"]["k"] == "type")
    # ── 다른 모양들
    key("Escape")
    loc('[data-ptab="gfx"]').click(); wait(300)
    for k, ty in (("bub2", "bubble"), ("ar1", "arrow"), ("sh3", "shape")): seek(7); loc(f'[data-gid="{k}"]').scroll_into_view_if_needed(); loc(f'[data-gid="{k}"]').dblclick(); wait(900); ck(f"두 번 누르기: {ty}", any(c["g"]["type"] == ty for c in gs()))
    sh = one("shape"); ck("두 번 누르면 재생 위치에", abs(sh["s"] - 7) < .05, sh["s"]); ck("층층이 쌓임", len({c["tid"] for c in gs()}) >= 4, len({c["tid"] for c in gs()})); ar = one("arrow"); ev(f"(() => {{ __nfcState.sel = new Set(['{ar['id']}']); }})()"); seek(8); ev("__nfcGX && 0"); loc(f'.lane > .clip[data-cid="{ar["id"]}"]').click(position={"x": 30, "y": 10}); wait(500); a = mid(h("bend")); drag(a, (a[0] + 10, a[1] + 50)); ck("가운데를 끌면 굽은 화살표", len(one("arrow")["g"]["pts"]) == 3)
    bu = one("bubble"); loc(f'.lane > .clip[data-cid="{bu["id"]}"]').click(position={"x": 30, "y": 10}); wait(500); a = mid(h("t")); drag(a, (a[0] - 120, a[1] + 30)); ck("말풍선 꼬리", one("bubble")["g"]["tail"]["x"] < bu["g"]["tail"]["x"] - 50); seek(8.5); shot("11_all")
    # ── 내 모양
    loc(f'.lane > .clip[data-cid="{t["id"]}"]').click(position={"x": 30, "y": 10}); wait(400); loc('[data-gact="keep"]').click(); wait(600); my = loc('.gtile[data-gid^="my:"]'); ck("내 모양에 저장", my.count() == 1); n0 = len(gs()); my.scroll_into_view_if_needed(); my.dblclick(); wait(900); ck("내 모양을 다시 쓰기", len(gs()) == n0 + 1 and sum(c["g"].get("color") == "#ffcc00" for c in gs()) == 2); key("Control+z"); wait(500)
    # ── 무비를 끼워도 경로가 갈라지지 않음 / 나누면 이어짐 / 저장과 열기
    vid = ev("__nfcState.v.media[1].id"); r0 = one("route"); ev(f"__nfcTest.api.add_to_timeline(['{vid}'], {int(cut * 24 + .5) * T // 24}, null, false).then(__nfcTest.apply)"); wait(900); rr = [c for c in gs() if c["g"]["type"] == "route"]; ck("경로 중간에 무비를 끼워도 한 막대 그대로", len(rr) == 1 and rr[0]["d"] == r0["d"]); key("Control+z"); wait(600)
    ck("미디어 목록에는 보이지 않음", ev("__nfcState.v.media.length") == 2); was = gs(); ev("__nfcTest.api.save().then(() => 0)"); wait(900)
    if os.path.exists(proj): ev("__nfcTest.api.open_project().then(__nfcTest.apply)"); wait(1500); ck("저장하고 다시 열어도 그대로", gs() == was, len(was))
    else: ck("저장 파일", False, os.listdir(data))
    seek(2.5); ev("__nfcTest.api.play(true)"); wait(900); ck("재생하면 편집 화면이 닫힘", loc("#stage").is_hidden()); ev("__nfcTest.api.play(false)"); wait(500); ck("화면 오류 없음", not err, "; ".join(err)[:400]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

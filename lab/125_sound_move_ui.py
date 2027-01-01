"""중간본 61 화면 시험: 전환 탭의 영상·소리 묶음 · 소리 페이드(끌어다 놓기·우클릭·점 끌기) · 두 점 · 배경음악 낮추기 표시와 메뉴 · 다른 트랙·새 트랙으로 옮기기 · 첫 클립 맨 앞.
    python3 lab/125_sound_move_ui.py "a.mp4|b.mp4" 음악.wav [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8825
FILES, MUSIC = sys.argv[1], sys.argv[2]; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_61"; os.makedirs(OUT, exist_ok=True); fails = []


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp()
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), data], env={**os.environ, "NFC_DEV_FILES": FILES + "|" + MUSIC, "NFC_SEAM_AUTO": "0"}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.clips.length >= 2)", timeout=120000)
    page.wait_for_function("Object.keys(__nfcState.waves).length >= 3", timeout=120000); page.wait_for_timeout(1200)
    T = lambda: page.evaluate("__nfcState.v.tracks.map(t => ({id: t.id, kind: t.kind, name: t.name, clips: t.clips.map(c => ({id: c.id, media: c.media, s: c.start / __nfcState.v.tps, d: c.dur / __nfcState.v.tps, link: c.link, fx: Object.fromEntries(c.fx.map(f => [f.kind, f.p]))}))}))")
    TPS = page.evaluate("__nfcState.v.tps")
    med = page.evaluate("Object.fromEntries(__nfcState.v.media.map(m => [m.name, [m.id, m.kind]]))")
    snd = next(v[0] for v in med.values() if v[1] == "audio"); vid = [v[0] for v in med.values() if v[1] == "video"]
    do = lambda js: (page.evaluate(f"(async () => {{ const r = await __nfcTest.api.{js}; __nfcTest.apply(r); return r.ok || r.error; }})()"), page.wait_for_timeout(450))[0]
    clip = lambda i: next(c for t in T() for c in t["clips"] if c["id"] == i)
    box = lambda i: page.locator(f'.lane > .clip[data-cid="{i}"]').bounding_box()
    allc = lambda: [c["id"] for t in T() for c in t["clips"]]

    def mouse(x0, y0, x1, y1, shot=None, drop=True):
        page.mouse.move(x0, y0); page.mouse.down(); page.mouse.move((x0 + x1) / 2, (y0 + y1) / 2, steps=6); page.mouse.move(x1, y1, steps=6); page.wait_for_timeout(450)
        if shot: page.screenshot(path=f"{OUT}/{shot}.png")
        if drop: page.mouse.up(); page.wait_for_timeout(550)

    def menu(i, at=.5, y=12):
        q = box(i); page.mouse.click(q["x"] + q["width"] * at, q["y"] + y, button="right"); page.wait_for_timeout(150); return page.locator("#ctxmenu").inner_text()
    pick = lambda t: (page.locator(f"#ctxmenu button:text-is('{t}')").click(), page.wait_for_timeout(500))

    # 첫 클립은 맨 앞
    do(f"do('delete_clips', {{clip_ids: {allc()}}})"); ck("타임라인 비움", not allc())
    page.locator(f'.mitem[data-mid="{vid[0]}"]').drag_to(page.locator("#scroller"), target_position={"x": 600, "y": 200}); page.wait_for_timeout(600)
    ck("첫 영상을 가운데에 놓아도 맨 앞에", len(allc()) == 2 and all(c["s"] == 0 for t in T() for c in t["clips"]))
    do(f"do('delete_clips', {{clip_ids: {allc()}}})"); page.keyboard.down("Control"); page.locator(f'.mitem[data-mid="{snd}"]').drag_to(page.locator("#scroller"), target_position={"x": 700, "y": 220}); page.keyboard.up("Control"); page.wait_for_timeout(600)
    ck("첫 소리도 (Ctrl로 놓아도) 맨 앞에", len(allc()) == 1 and clip(allc()[0])["s"] == 0)
    do(f"do('delete_clips', {{clip_ids: {allc()}}})"); do(f"add_to_timeline({vid}, 0)"); do("do('add_track', {kind: 'audio', track_id: 'bgm', name: '배경음악'})")
    # 음악: 기본 소리 트랙 뒤의 빈 곳에 놓고(61-1: 놓은 소리 트랙이 비었으면 거기) 끌어 위 트랙으로
    do(f"add_to_timeline(['{snd}'], __nfcState.v.end, __nfcState.v.tracks.find(t => t.kind === 'audio').id)"); m = next(c["id"] for t in T() for c in t["clips"] if c["media"] == snd)
    page.evaluate("__nfcState.pps = 30"); page.keyboard.press("Control+z"); page.wait_for_timeout(300); page.keyboard.press("Control+y"); page.wait_for_timeout(500)
    q, ln = box(m), page.locator('.lane[data-tid="bgm"]').bounding_box(); first = next(c["id"] for t in T() if t["kind"] == "audio" for c in t["clips"])
    gx = q["x"] + 60; before = {i: box(i)["x"] for i in allc() if i != m}
    page.mouse.move(gx, q["y"] + 45); page.mouse.down(); page.mouse.move(gx - 40, ln["y"] + 30, steps=8); page.wait_for_timeout(450)
    f = page.locator("#dragFloat > .clip").first.bounding_box(); ck("소리를 위 트랙으로 끌면 클립이 커서를 따라 올라옴", abs(f["x"] - (q["x"] - 40)) < 2 and abs(f["y"] - (q["y"] + ln["y"] + 30 - q["y"] - 45)) < 2, f"{f['x'] - q['x']:.0f}, {f['y'] - q['y']:.0f}")
    ck("그 사이 다른 클립은 가만히", all(abs(box(i)["x"] - x) < 1 for i, x in before.items())); land = page.locator(".landbox").bounding_box(); page.screenshot(path=f"{OUT}/1_up.png")
    page.mouse.move(box(first)["x"] + 64, ln["y"] + 30, steps=8); page.wait_for_timeout(450); land = page.locator(".landbox").bounding_box(); page.mouse.up(); page.wait_for_timeout(600)
    tr = next(t["id"] for t in T() if m in [c["id"] for c in t["clips"]]); ck("위 트랙에, 미리 본 자리 그대로", tr == "bgm" and abs(box(m)["x"] - land["x"]) < 1.5, f"{clip(m)['s']:.2f}초")
    if clip(m)["s"]: do(f"do('drag_clips', {{clip_ids: ['{m}'], dt: {-round(clip(m)['s'] * TPS)}}})")
    # 영상을 새 트랙으로
    v2 = [c["id"] for t in T() if t["kind"] == "video" for c in t["clips"]][1]; n0, s2 = len(T()), clip(v2)["s"]; q = box(v2); a2 = next(c["id"] for t in T() if t["kind"] == "audio" for c in t["clips"] if c["link"] == clip(v2)["link"])
    top = page.locator("#lanes > .lane").first.bounding_box()
    mouse(q["x"] + 80, q["y"] + 30, q["x"] + 84, top["y"] - 20, shot="2_new_track")
    t = T(); up = next(x for x in t if v2 in [c["id"] for c in x["clips"]]); ck("영상을 맨 위 빈 곳에 놓으면 새 트랙, 시간은 그대로", len(t) == n0 + 1 and up["id"] == t[-1]["id"] and abs(clip(v2)["s"] - s2) < .001, f"{len(t)}트랙 {clip(v2)['s']:.2f}초")
    ck("영상의 소리는 제 트랙에 남음", next(x["id"] for x in T() if a2 in [c["id"] for c in x["clips"]]) != up["id"] and abs(clip(a2)["s"] - s2) < .001)
    page.keyboard.press("Control+z"); page.wait_for_timeout(400); ck("되돌리기 한 번에 트랙까지", len(T()) == n0 and abs(clip(v2)["s"] - s2) < .001)
    q = box(v2); page.mouse.move(q["x"] + 60, q["y"] + 30); page.mouse.down(); page.mouse.move(box(first)["x"] + 20, q["y"] + 20, steps=8); page.wait_for_timeout(450)
    ck("클립 사이에 끼울 때는 세로 선", page.locator(".landline").count() == 1 and abs(page.locator(".landline").bounding_box()["x"] + 2 - box(first)["x"]) < 2); page.screenshot(path=f"{OUT}/3_line.png"); page.keyboard.press("Escape"); page.mouse.up(); page.wait_for_timeout(300)
    # 여러 개 함께 · 트랙이 많을 때 위아래로 넘기기 · 잠근 트랙
    for k in range(6): do(f"do('add_track', {{kind: 'audio', track_id: 'x{k}'}})")
    x1, x2 = [c["id"] for t in T() if t["kind"] == "audio" and t["id"] != "bgm" for c in t["clips"]][:2]
    page.evaluate("document.querySelector('#scroller').scrollTop = 1e6"); page.wait_for_timeout(250)
    for j, i in enumerate((x1, x2)): q = box(i); j and page.keyboard.down("Shift"); page.mouse.click(q["x"] + 50, q["y"] + 8); page.keyboard.up("Shift")
    page.wait_for_timeout(200); gap = clip(x2)["s"] - clip(x1)["s"]; q = box(x1); sr = page.locator("#scroller").bounding_box(); st0 = page.evaluate("document.querySelector('#scroller').scrollTop")
    page.keyboard.down("Alt"); page.mouse.move(q["x"] + 90, q["y"] + 48); page.mouse.down(); page.mouse.move(q["x"] + 150, sr["y"] + 90, steps=6); page.mouse.move(q["x"] + 190, sr["y"] + 46, steps=4)
    page.wait_for_function("document.querySelector('#scroller').scrollTop < 5", timeout=8000); ck("트랙이 많으면 끄는 동안 위로 넘어감", st0 > 40, f"{st0:.0f} → 0")
    tid = page.evaluate("[...document.querySelectorAll('#lanes > .lane')][1].dataset.tid"); ly = page.locator(f'.lane[data-tid="{tid}"]').bounding_box()["y"]; page.mouse.move(q["x"] + 194, ly + 30, steps=3); page.wait_for_timeout(450)
    f = page.locator("#dragFloat > .clip").first.bounding_box(); ck("넘어간 뒤에도 커서 밑 그대로", abs(f["y"] - (ly + 30 - 48)) < 2 and abs(f["x"] - (q["x"] + 104)) < 2, f"{f['y'] - ly + 18:.1f}"); page.screenshot(path=f"{OUT}/3b_many.png"); page.mouse.up(); page.keyboard.up("Alt"); page.wait_for_timeout(600)
    w = {i: next(t["id"] for t in T() if i in [c["id"] for c in t["clips"]]) for i in (x1, x2)}; ck("고른 소리 둘이 간격 그대로 그 트랙으로", set(w.values()) == {tid} and abs(clip(x2)["s"] - clip(x1)["s"] - gap) < .001 and clip(x1)["s"] > 2, f"{w} {clip(x1)['s']:.2f}초"); page.keyboard.press("Control+z"); page.wait_for_timeout(400)
    do("do('set_track', {track_id: 'x5', lock: true})"); page.evaluate("document.querySelector('#scroller').scrollTop = 1e6"); page.wait_for_timeout(200)
    for k in range(6): do(f"do('set_track', {{track_id: 'x{k}', lock: false}})"); do(f"do('remove_track', {{track_id: 'x{k}'}})")
    page.evaluate("document.querySelector('#scroller').scrollTop = 0"); page.wait_for_timeout(200)
    # 전환 탭
    page.locator('.ptab[data-ptab="tr"]').click(); page.wait_for_timeout(200)
    txt = page.locator("#trList").inner_text(); ck("전환 탭: 영상 묶음과 소리 묶음", txt.index("영상") < txt.index("디졸브") < txt.index("페이드 (흰 화면)") < txt.index("소리") < txt.index("페이드 인") < txt.index("페이드 아웃") < txt.index("소리 겹쳐 잇기"), txt.replace("\n", " "))
    page.screenshot(path=f"{OUT}/4_tr_tab.png")
    it = page.locator('.tritem[data-kind="a_fin"]').bounding_box(); q = box(m)
    page.mouse.move(it["x"] + 30, it["y"] + 20); page.mouse.down(); page.mouse.move(q["x"] + q["width"] * .6, q["y"] + 30, steps=10); page.wait_for_timeout(300); page.mouse.move(q["x"] + q["width"] * .6 + 4, q["y"] + 32, steps=3); page.wait_for_timeout(150); print("   상태:", page.locator("#status").inner_text())
    dim = page.evaluate("[...document.querySelectorAll('.lane')].map(x => [x.dataset.kind, x.classList.contains('trno')])"); ck("끄는 동안 소리 트랙만 밝게", dim and all(no == (k != "audio") for k, no in dim), dim)
    ck("놓일 자리 미리 보임", page.locator(".fghost.fin").count() == 1); page.screenshot(path=f"{OUT}/5_fade_drag.png"); page.mouse.up(); page.wait_for_timeout(600)
    ck("클립 가운데에 놓아도 맨 앞에 페이드 인 1초", clip(m)["fx"].get("fade") == {"fin": TPS, "fout": 0}, clip(m)["fx"]); ck("놓은 뒤 어두운 트랙이 남지 않음", page.locator(".lane.trno, .fghost").count() == 0)
    t = menu(m, .6, 40); ck("우클릭: 페이드 아웃 · 페이드 인 빼기", "페이드 아웃" in t and "페이드 인 빼기" in t, t.replace("\n", " / ")[:120]); pick("페이드 아웃"); ck("우클릭으로 페이드 아웃 1초", clip(m)["fx"]["fade"] == {"fin": TPS, "fout": TPS})
    d = page.locator(f'.clip[data-cid="{m}"] .fdot.l').bounding_box(); mouse(d["x"] + 5, d["y"] + 5, d["x"] + 65, d["y"] + 5, drop=False); tip = page.locator("#volTip").inner_text(); page.mouse.up(); page.wait_for_timeout(500)
    ck("점을 끌어 범위 정하기, 초가 보임", abs(clip(m)["fx"]["fade"]["fin"] / TPS - 3) < .1 and "초" in tip, f"{tip} / {clip(m)['fx']['fade']}"); page.screenshot(path=f"{OUT}/6_fades.png")
    menu(m, .6, 40); pick("페이드 인 빼기"); ck("페이드 인 빼기", clip(m)["fx"]["fade"]["fin"] == 0)
    do(f"do('set_audio', {{clip_id: '{m}', fin: 0, fout: 0}})")
    # 영상 전환은 그대로
    SM = lambda: page.evaluate("__nfcState.v.seams.filter(s => s.kind.startsWith('tr_')).map(s => [s.kind, !!s.left, !!s.right])"); q = box(v2)
    def drop_tr(k, x): it = page.locator(f'.tritem[data-kind="{k}"]').bounding_box(); page.mouse.move(it["x"] + 30, it["y"] + 20); page.mouse.down(); page.mouse.move(x, q["y"] + 30, steps=8); page.mouse.move(x + 2, q["y"] + 31, steps=2); page.wait_for_timeout(200); page.mouse.move(x + 1, q["y"] + 30); page.mouse.move(x + 2, q["y"] + 31); page.mouse.up(); page.wait_for_timeout(500)
    drop_tr("tr_dissolve", q["x"] + 34); drop_tr("tr_black", q["x"] + q["width"] - 34); ck("영상 전환: 두 클립 사이 디졸브 · 맨 뒤 검은 화면", sorted(SM()) == [["tr_black", True, False], ["tr_dissolve", True, True]], SM())
    for _ in range(2): page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    # 두 점
    Y = lambda fx: page.evaluate(f"""(() => {{ const v = document.querySelector('.clip[data-cid="{m}"] .vol'), r = v.ownerSVGElement.getBoundingClientRect(), x = {box(m)['width'] * fx}, p = [...v.points]; let i = 1; while (i < p.length - 1 && p[i].x < x) i++; const a = p[i - 1], b = p[i]; return [r.x + x, r.y + a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x)]; }})()""")
    for fx in (.75, .9): page.mouse.dblclick(*Y(fx)); page.wait_for_timeout(600)
    ck("두 번 눌러 점 두 개", len(clip(m)["fx"]["gain"]["pts"]) == 2); x, y = Y(.82); mouse(x, y, x, y + 12); g = clip(m)["fx"]["gain"]["pts"]
    ck("사이의 선을 내리면 그 사이만, 바깥은 0 dB 그대로", len(g) == 4 and g[0][1] == g[3][1] == 0 and g[1][1] == g[2][1] < -5 and abs(g[1][0] - g[0][0] - TPS / 10) < 5, [[round(a / TPS, 2), v] for a, v in g])
    page.screenshot(path=f"{OUT}/7_two_points.png"); q = page.locator(f'.clip[data-cid="{m}"] .vpt').nth(0).bounding_box(); mouse(q["x"] + 2, q["y"] + 5, q["x"] - 40, q["y"] + 8); g2 = clip(m)["fx"]["gain"]["pts"]
    ck("바깥 점을 옆으로 끌면 빠르기만 바뀜 (높이 그대로)", g2[0][0] < g[0][0] - TPS and g2[0][1] == 0 and g2[1:] == g[1:], [[round(a / TPS, 2), v] for a, v in g2])
    menu(m, .82, 30); pick("이 구간 원래 크기로"); ck("우클릭 → 이 구간 원래 크기로", not clip(m)["fx"].get("gain", {}).get("pts"))
    # 배경음악 낮추기
    t = menu(first, .5, 40); ck("대사 클립 우클릭에 낮추기", "이 소리가 날 때 배경음악 낮추기" in t); pick("이 소리가 날 때 배경음악 낮추기"); page.wait_for_timeout(400)
    dk = clip(first)["fx"].get("duck"); marks = page.evaluate("__nfcState.v.duck.length"); ck("걸림: 낮출 트랙은 배경음악", dk and dk["to"] == ["bgm"] and marks >= 1, f"{marks}곳 {dk and dk['db']}dB")
    ck("음악 클립에 낮아진 자리 표시", page.locator(f'.clip[data-cid="{m}"] .dkz').count() == marks and page.locator(f'.clip[data-cid="{m}"] .dkl').count() >= 1); page.screenshot(path=f"{OUT}/8_duck.png")
    page.locator(f'.clip[data-cid="{m}"] .dkb').first.click(); page.wait_for_timeout(200); t = page.locator("#ctxmenu").inner_text(); page.screenshot(path=f"{OUT}/9_duck_menu.png")
    ck("표시를 누르면 세 가지 길", all(x in t for x in ("여기는 낮추지 않기", "이 음악 클립은 낮추지 않기", "배경음악 낮추기 빼기")), t.replace("\n", " / ")); pick("여기는 낮추지 않기"); ck("그 자리만 '그대로'", page.locator(".dkz.skip").count() == 1 and page.evaluate("__nfcState.v.duck.filter(x => x.skip).length") == 1)
    page.locator(".dkb.skip").first.click(); pick("여기도 다시 낮추기"); ck("다시 낮추기", page.locator(".dkz.skip").count() == 0)
    q = box(first); page.mouse.click(q["x"] + 40, q["y"] + 8); page.wait_for_timeout(300); ins = page.locator("#insBody").inner_text(); ck("오른쪽 칸: 정도·시간·낮출 때·낮출 트랙", all(x in ins for x in ("낮추는 정도", "내려가는 시간", "돌아오는 시간", "소리가 나는 동안만", "낮출 트랙", "배경음악")))
    page.evaluate("(() => { const e = document.querySelector('[data-dkv=\"db\"]'); e.value = -20; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); })()"); page.wait_for_timeout(500)
    ck("정도 바꾸기", clip(first)["fx"]["duck"]["db"] == -20 and page.evaluate("__nfcState.v.duck[0].db") == -20); page.locator('[data-dkall="1"]').click(); page.wait_for_timeout(500); ck("클립 내내", clip(first)["fx"]["duck"]["all"] is True and page.evaluate("__nfcState.v.duck.length") == 1)
    page.screenshot(path=f"{OUT}/10_panel.png"); page.locator("[data-dkoff]").click(); page.wait_for_timeout(500); ck("빼기", "duck" not in clip(first)["fx"] and page.locator(".dkz").count() == 0)
    img = next((v[0] for v in med.values() if v[1] == "image"), None)
    if img:
        do(f"do('delete_clips', {{clip_ids: {allc()}}})"); page.locator('.ptab[data-ptab="media"]').click(); page.locator(f'.mitem[data-mid="{img}"]').drag_to(page.locator("#scroller"), target_position={"x": 600, "y": 150}); page.wait_for_timeout(600)
        ck("첫 이미지도 맨 앞에", len(allc()) == 1 and clip(allc()[0])["s"] == 0, [(c["s"], t["name"]) for t in T() for c in t["clips"]])
        page.locator(f'.mitem[data-mid="{img}"]').drag_to(page.locator("#scroller"), target_position={"x": 600, "y": 150}); page.wait_for_timeout(600); ck("두 번째부터는 놓은 자리에", len(allc()) == 2 and max(clip(i)["s"] for i in allc()) > 5)
    ck("화면 오류 없음", not errors, "; ".join(errors)[:300]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

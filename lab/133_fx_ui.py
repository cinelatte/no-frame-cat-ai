"""중간본 63 화면 시험: 텍스트(제목·자막·일반), 점 끌어 크기 바꾸기, 화면에서 바로 쓰기(한글 조합 흉내), 쓰는 중에 뒤에서 다시 그리기, '효과' 탭을 그래픽과 이미지에.
    python3 lab/133_fx_ui.py "a.mp4|b.mp4|그림.png" [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8846; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_63"; os.makedirs(OUT, exist_ok=True); fails = []; T = 705600000


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp(); proj = data + "/시험.nfcp"
srv = subprocess.Popen([PY, HERE + "/devserver2.py", str(PORT), data], env={**os.environ, "NFC_DEV_FILES": sys.argv[1], "NFC_SEAM_AUTO": "0", "NFC_DEV_EXPORT": data, "NFC_DEV_SAVE": proj, "NFC_DEV_OPEN": proj}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1920, "height": 1000}); err = []; page.on("pageerror", lambda e: err.append(str(e)))
    ev, loc, wait, M, key = page.evaluate, page.locator, page.wait_for_timeout, page.mouse, page.keyboard.press; shot = lambda n: page.screenshot(path=f"{OUT}/{n}.png"); cdp = page.context.new_cdp_session(page)
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v"); key("Control+i"); page.wait_for_function("__nfcState.v.media.length === 3", timeout=90000); page.wait_for_function("!__nfcState.jobsBusy", timeout=170000); wait(1000)
    G = lambda t="text": ev(f"__nfcState.v.tracks.flatMap(t => t.clips).filter(c => c.data.gfx && c.data.gfx.type === '{t}').map(c => ({{id: c.id, g: c.data.gfx, xf: c.data.xf}}))")
    pic = lambda: ev("(() => { const m = __nfcState.v.media.find(m => m.kind === 'image').id, c = __nfcState.v.tracks.flatMap(t => t.clips).find(c => c.media === m); return c && {id: c.id, s: c.start, d: c.dur, ani: c.data.ani || null}; })()")
    seek = lambda t: (ev(f"__nfcTest.api.seek({int(t)})"), wait(500)); toast = lambda: ev("document.querySelector('#toasts') ? document.querySelector('#toasts').innerText : document.body.innerText.slice(-300)")
    def dnd(q, x, y, name=None):
        page.wait_for_function("!(__nfcState.compPending || []).length", timeout=120000); wait(400); loc(q).first.scroll_into_view_if_needed(); wait(150)
        r = loc(q).first.bounding_box(); ax, ay = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        M.move(ax, ay); M.down(); M.move(ax + 20, ay + 20, steps=3); M.move(x - 15, y - 10, steps=8); M.move(x, y, steps=3); wait(200); M.move(x, y); wait(200); s = loc("#status").inner_text()
        if name: shot(name)
        M.up(); wait(900); return s
    def pull(h, dx, dy):
        r = loc(f'#stage [data-gh="{h}"]').bounding_box(); x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2; a = G()[0]; M.move(x, y); M.down(); M.move(x + dx, y + dy, steps=10); M.up(); wait(600); return a, G()[0]
    def ime(text, hook=None):
        for i, ch in enumerate(text):
            o = ord(ch) - 0xAC00
            if ch == "\n": key("Enter"); continue
            if not 0 <= o < 11172: page.keyboard.type(ch); continue
            c, v, t = o // 588, o % 588 // 28, o % 28; seq = [CHO[c], chr(0xAC00 + c * 588 + v * 28)] + ([ch] if t else [])
            for j, x in enumerate(seq):
                cdp.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", "windowsVirtualKeyCode": 229, "key": "Process", "code": "KeyG"}); cdp.send("Input.imeSetComposition", {"text": x, "selectionStart": 1, "selectionEnd": 1})
                if hook and j == 1: hook(i)
            cdp.send("Input.insertText", {"text": ch})
    # ① 이름과 항목
    loc('[data-ptab="gfx"]').click(); wait(500); shot("1_tab")
    ck("그래픽 탭: '텍스트'에 제목·자막·일반, 효과는 따로", ev("[...document.querySelectorAll('#gfxList .trh')].map(x => x.textContent)") == ["텍스트", "말풍선", "화살표", "도형", "이동 경로"] and ev("[...document.querySelectorAll('#gfxList .gtile .nm')].map(x => x.textContent).slice(0, 4)") == ["제목", "자막", "일반", "말풍선"])
    # ② 화면으로 끌어 오면 바로 쓰기 → 점으로 크기
    v = loc("#vbox").bounding_box(); dnd('[data-gid="title"]', v["x"] + v["width"] * .5, v["y"] + v["height"] * .4); ck("끌어 놓자마자 바로 쓸 수 있고 점 여덟 개도 보임", loc("#gxEdit").count() == 1 and loc("#stage .gh").count() == 8)
    ime("침투조 이동"); shot("2_type"); a, c = pull("se", 70, 40); ck("쓰던 중에 모서리를 끌면 글은 남고 커짐", c["g"]["text"] == "침투조 이동" and c["g"]["size"] > 130, [c["g"]["text"], c["g"]["size"]])
    for h, dx, dy, big in (("nw", -40, -25, True), ("s", 0, 25, True), ("n", 0, -20, True), ("ne", -60, 40, False)):
        a, c = pull(h, dx, dy); ck(f"점 {h}: 글자 크기", (c["g"]["size"] > a["g"]["size"] * 1.03) == big and abs(c["xf"]["w"] / c["xf"]["h"] - a["xf"]["w"] / a["xf"]["h"]) < .12, [a["g"]["size"], c["g"]["size"]])
    a, c = pull("e", 120, 0); ck("점 e: 상자가 넓어짐 (글자 크기 그대로)", c["xf"]["w"] > a["xf"]["w"] + 100 and c["g"]["size"] == a["g"]["size"] and c["xf"]["x"] == a["xf"]["x"], [a["xf"], c["xf"]])
    a, c = pull("w", 260, 0); ck("점 w: 좁히면 줄이 바뀜", c["xf"]["w"] < a["xf"]["w"] and c["xf"]["h"] > a["xf"]["h"] * 1.5 and abs(c["xf"]["x"] + c["xf"]["w"] - a["xf"]["x"] - a["xf"]["w"]) <= 2, [a["xf"], c["xf"]]); shot("3_wrap")
    tid = c["id"]; mid = lambda q: (lambda r: (r["x"] + r["width"] / 2, r["y"] + r["height"] / 2))(loc(q).first.bounding_box())
    M.click(*mid(f'#stage [data-gb="{tid}"]')); wait(400); ck("골라 둔 텍스트를 한 번 더 누르면 바로 쓰기", loc("#gxEdit").count() == 1); key("End"); ime(" 경로"); key("Escape"); wait(700); ck("이어 쓴 글이 저장됨", G()[0]["g"]["text"].replace("\n", " ").count("경로") == 1 and loc("#gxEdit").count() == 0, G()[0]["g"]["text"])
    a = mid(f'#stage [data-gb="{tid}"]'); x0 = G()[0]["xf"]; M.move(*a); M.down(); M.move(a[0] + 50, a[1] + 30, steps=6); M.up(); wait(600); ck("끌면 옮겨지고 쓰기는 열리지 않음", G()[0]["xf"]["x"] > x0["x"] + 20 and loc("#gxEdit").count() == 0)
    # ③ 쓰는 도중에 뒤에서 작업이 끝나도 끊기지 않음
    q = loc('#gxIns input[type="number"][data-gk="size"]'); q.fill("60"); q.press("Tab"); wait(700)          # 네모가 화면 밖으로 나가지 않게
    S = "휴전선을 넘어 남쪽으로 걷기 시작했다 눈 덮인 산길"
    for kind in ("refresh", "seams"):
        def bg(i, kind=kind):
            if i in (5, 14): ev(f"window.nfc.onEvent({{type: '{kind}'}})"); wait(250)
        M.click(*mid(f'#stage [data-gb="{tid}"]')); wait(400); key("Control+a"); ime(S, bg); key("Escape"); wait(800); ck(f"화면에서 쓰는 중에 뒤에서 다시 그림 ({kind})", G()[0]["g"]["text"] == S, G()[0]["g"]["text"][:30])
        loc('#gxIns textarea[data-gk="text"]').click(); wait(200); key("Control+a"); ime(S + " 끝", bg); ck(f"오른쪽 칸에서 쓰는 중에 다시 그림 ({kind})", ev("document.activeElement.tagName") == "TEXTAREA"); key("Tab"); wait(1000); ck(f"끝까지 저장됨 ({kind})", G()[0]["g"]["text"] == S + " 끝", G()[0]["g"]["text"])
    LONG = ("1968년 1월 17일 밤, 침투조가 눈 덮인 산길을 걸었다.\n값없이 읽고 밟고 넓은 들판 ABC 08:45 (31명)\n" * 3).strip(); M.click(*mid(f'#stage [data-gb="{tid}"]')); wait(400); key("Control+a"); ime(LONG); key("Escape"); wait(900); ck("긴 글", G()[0]["g"]["text"] == LONG, len(LONG))
    ev("__nfcTest.api.undo().then(__nfcTest.apply)"); wait(700); ck("되돌리기", G()[0]["g"]["text"] == S + " 끝")
    # ④ 효과 탭
    loc('[data-ptab="fx"]').click(); wait(500); shot("4_fx"); ck("효과 탭에 여섯 가지", ev("[...document.querySelectorAll('#fxList .nm')].map(x => x.textContent)") == ["페이드", "타자기", "드러나기", "미끄러지기", "커지기", "떠다니기"])
    i = pic(); bar = lambda q: f'.lane > .clip[data-cid="{q}"]'; s = dnd('#fxList [data-gid="slide"]', *mid(bar(i["id"])), "5_drop_img"); i = pic(); ck("이미지 막대에 끌어다 놓기", i["ani"] and i["ani"]["in"]["k"] == "slide" and i["ani"]["out"]["k"] == "slide", [s, i["ani"]])
    ck("오른쪽 칸에 이미지 효과가 나옴", loc('#gxIns [data-gfx="in"]').input_value() == "slide" and loc("#insBody .prop").count() > 0); ck("막대에 효과 표시", loc(bar(i["id"]) + " .gfi").count() == 1)
    seek(i["s"] + T * 2); ck("가운데 화면에 이미지가 보임", loc(f'#stage .simg[data-cid="{i["id"]}"]').count() == 1); dnd('#fxList [data-gid="drift"]', *mid(f'#stage .simg[data-cid="{i["id"]}"]'), "6_drop_stage"); i = pic(); ck("가운데 화면의 이미지에 놓기: 떠다니기가 더해짐", "loop" in i["ani"] and i["ani"]["in"]["k"] == "slide", i["ani"])
    seek(i["s"] + T * .2); tr = ev(f"document.querySelector('#stage .simg[data-cid=\"{i['id']}\"] img:last-child').style.transform"); ck("편집 화면에서도 움직인 모습", "translate(-" in tr, tr); shot("7_stage_img")
    q = loc('#gxIns input[type="number"][data-gk="fx.in.d"]'); q.fill("1.2"); q.press("Tab"); wait(700); ck("길이를 숫자로", pic()["ani"]["in"]["d"] == 1.2); loc('#gxIns [data-gfx="out"]').select_option("grow"); wait(700); ck("사라질 때를 커지기로", pic()["ani"]["out"]["k"] == "grow"); loc('#gxIns [data-gfx="loop"]').select_option(""); wait(700); ck("떠 있는 동안 없음", "loop" not in pic()["ani"])
    was = pic()["ani"]; dnd('#fxList [data-gid="type"]', *mid(bar(i["id"]))); ck("타자기는 이미지에 들어가지 않음", pic()["ani"] == was)
    vid = ev("__nfcState.v.tracks.flatMap(t => t.clips).find(c => __nfcState.v.media.find(m => m.id === c.media && m.kind === 'video')).id"); u = ev("__nfcState.v.undo"); s = dnd('#fxList [data-gid="fade"]', *mid(bar(vid))); ck("영상 막대에는 들어가지 않고 까닭을 알려 줌", ev("__nfcState.v.undo") == u and "전환" in s, s)
    loc('[data-ptab="gfx"]').click(); wait(300); seek(0); dnd('[data-gid="sh1"]', v["x"] + v["width"] * .35, v["y"] + v["height"] * .6); dnd('[data-gid="route"]', v["x"] + v["width"] * .68, v["y"] + v["height"] * .25); loc('[data-ptab="fx"]').click(); wait(300)
    sh, rt = G("shape")[0]["id"], G("route")[0]["id"]; dnd('#fxList [data-gid="grow"]', *mid(bar(sh))); ck("도형에 커지기", G("shape")[0]["g"]["fx"]["in"]["k"] == "grow"); dnd('#fxList [data-gid="reveal"]', *mid(bar(rt))); ck("이동 경로에 드러나기", G("route")[0]["g"]["fx"]["in"]["k"] == "reveal"); loc(bar(rt)).click(position={"x": 40, "y": 10}); wait(400); loc('#fxList [data-gid="slide"]').dblclick(); wait(800); ck("고른 것에 두 번 눌러 넣기: 이동 경로에 미끄러지기", G("route")[0]["g"]["fx"]["in"]["k"] == "slide")
    dnd('#fxList [data-gid="type"]', *mid(bar(tid))); ck("텍스트에 타자기", G()[0]["g"]["fx"]["in"]["k"] == "type"); dnd('#fxList [data-gid="type"]', *mid(bar(sh))); ck("글이 없는 도형에는 타자기가 들어가지 않음", G("shape")[0]["g"]["fx"]["in"]["k"] == "grow"); shot("8_all")
    # ⑤ 나누기 · 저장과 열기
    i = pic(); ev(f"__nfcTest.api.do('split', {{t: {(i['s'] + i['d'] // 2) // (T // 24) * (T // 24)}, clip_ids: ['{i['id']}']}}).then(__nfcTest.apply)"); wait(700); an = ev(f"__nfcState.v.tracks.flatMap(t => t.clips).filter(c => c.data.ani).map(c => Object.keys(c.data.ani))"); ck("이미지를 나누면 앞은 나타날 때만, 뒤는 사라질 때만", an == [["in"], ["out"]], an)
    was = ev("JSON.stringify(__nfcState.v.tracks)"); ev("__nfcTest.api.save().then(() => 0)"); wait(900); ev("__nfcTest.api.open_project().then(__nfcTest.apply)"); wait(1500); ck("저장하고 다시 열어도 그대로", ev("JSON.stringify(__nfcState.v.tracks)") == was)
    # ⑥ 내보내기: 미끄러져 들어오는 이미지의 자리 (밑에 영상이 없어 검은 바탕)
    ev("__nfcTest.api.export_start('video', {size: 'orig'})"); t0 = time.time(); f = None
    while time.time() - t0 < 300 and not f: f = next((data + "/" + x for x in os.listdir(data) if x.endswith(".mp4") and ".part" not in x), None); wait(500)
    def left(t):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t - .002:.4f}", "-i", f, "-frames:v", "1", "-vf", "scale=1920:1080,format=gray,crop=1920:200:0:440", "-f", "rawvideo", "-"], capture_output=True).stdout
        col = [sum(r[x + y * 1920] for y in range(0, 200, 8)) / 25 for x in range(1920)]; on = [x for x, v in enumerate(col) if v > 24]; return on[0] if on else None
    xf = ev(f"__nfcState.v.tracks.flatMap(t => t.clips).find(c => c.id === '{i['id']}').data.xf"); got = [(k, left(i["s"] / T + k / 24), round(xf["x"] - 140 * max(0, 1 - k / 24 / 1.2) ** 3)) for k in (9, 14, 20, 40)]
    ck("내보낸 영상에서도 계산한 자리에 있음", bool(f) and all(a is not None and abs(a - w) <= 2 for _, a, w in got), got)
    ck("화면 오류 없음", not err, "; ".join(err)[:400]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

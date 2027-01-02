"""중간본 61-2 화면 시험: 미디어 여러 개 고르기·끌어 넣기·지우기, 자른 조각 다시 만들기의 구간 표시와 안내, 창 제목의 판 번호.
    python3 lab/129_multi_ui.py "a.mp4|b.mp4" "음악.wav|효과음.wav|비명.wav" 그림.png [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8829
PY = sys.argv[4] if len(sys.argv) > 4 else sys.executable
OUT = "/tmp/nfc_ui_612"; os.makedirs(OUT, exist_ok=True); fails = []


def ck(n, ok, info=""): print(("통과 " if ok else "실패 ") + n + (f" — {info}" if info != "" else ""), flush=True); ok or fails.append(n)


data = tempfile.mkdtemp()
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), data], env={**os.environ, "NFC_DEV_FILES": "|".join(sys.argv[1:4]), "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1"}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 950}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e))); ev, loc, wait = page.evaluate, page.locator, page.wait_for_timeout; shot = lambda n: page.screenshot(path=f"{OUT}/{n}.png")
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.media.length === 6", timeout=120000); wait(2500)
    quiet = lambda: wait(8000)      # 뒤에서 준비하는 동안 다시 그려지면 시험용 끌기(움직임이 한 번뿐)가 끊긴다. 진짜 마우스는 계속 알려 준다
    no = ev("__nfcState.v.build"); ck("창 제목과 화면 위에 판 번호", f"중간본 {no}" in page.title() and loc("#buildNo").inner_text() == f"중간본 {no}", page.title())
    ids = ev("__nfcState.v.media.map(m => m.id)"); kind = ev("Object.fromEntries(__nfcState.v.media.map(m => [m.id, m.kind]))"); V = [i for i in ids if kind[i] == "video"]; A = [i for i in ids if kind[i] == "audio"]; I = [i for i in ids if kind[i] == "image"]
    T = lambda: ev("__nfcState.v.tracks.map(t => ({id: t.id, kind: t.kind, clips: t.clips.map(c => ({id: c.id, media: c.media, s: c.start / __nfcState.v.tps, d: c.dur / __nfcState.v.tps}))}))")
    of = lambda *m: [(i, c["media"], round(c["s"], 2)) for i, t in enumerate(T()) for c in t["clips"] if c["media"] in m and (kind[c["media"]] != "video" or t["kind"] == "video")]
    sel = lambda: [i for i in ids if i in ev("[...__nfcState.poolSel]")]; shown = lambda: [i for i in ids if loc(f'.mitem[data-mid="{i}"].on').count()]
    R = lambda q: ev(f"(() => {{ const r = document.querySelector({q!r}).getBoundingClientRect(); return {{x: r.x, y: r.y, w: r.width, h: r.height}}; }})()"); item = lambda i: f'.mitem[data-mid="{i}"]'
    def clear():
        ev("(async () => { const ids = __nfcState.v.tracks.flatMap(t => t.clips.map(c => c.id)); if (ids.length) __nfcTest.apply(await __nfcTest.api.do('delete_clips', {clip_ids: ids})); })()"); wait(500)
    clear(); ck("타임라인 비움", not any(t["clips"] for t in T()))
    # ── 고르기
    loc(item(ids[0])).click(); ck("누르면 하나", sel() == ids[:1] == shown()); loc(item(ids[2])).click(modifiers=["Control"]); ck("Ctrl+누르기: 더하기", sel() == [ids[0], ids[2]] == shown()); loc(item(ids[0])).click(modifiers=["Control"]); ck("Ctrl로 다시 누르면 빼기", sel() == [ids[2]])
    loc(item(ids[0])).click(); loc(item(ids[3])).click(modifiers=["Shift"]); ck("Shift+누르기: 그 사이까지", sel() == ids[:4] == shown(), loc("#status").inner_text())
    page.keyboard.press("Control+a"); ck("Ctrl+A: 목록 전부", sel() == ids == shown() and ev("__nfcState.sel.size") == 0); page.keyboard.press("Escape"); ck("Esc: 선택 풀기", sel() == [])
    L = R("#poolList"); last = R(item(ids[-1])); a, z = R(item(ids[0])), R(item(ids[1])); x, y = L["x"] + L["w"] - 24, min(L["y"] + L["h"] - 6, last["y"] + last["h"] + 30)
    free = ev(f"(() => {{ const e = document.elementFromPoint({x}, {y}); return !!e && !e.closest('.mitem') && !!e.closest('#poolList'); }})()"); page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x - 40, y - 40, steps=4); page.mouse.move(a["x"] + 20, z["y"] + z["h"] / 2, steps=8); wait(150); shot("1_box"); g = sel(); page.mouse.up()
    hit = [i for i in ids if (lambda r: r["y"] + r["h"] > z["y"] + z["h"] / 2 and r["y"] < y and r["x"] < x and r["x"] + r["w"] > a["x"] + 20)(R(item(i)))]; ck("빈 곳에서 끌면 네모에 닿은 것을 모두", free and g == hit and len(g) >= 3 and sel() == g and loc("#poolBox").count() == 0, f"{len(g)}개")
    # ── 끌어다 놓기
    lane = lambda k: R(f'#lanes > .lane[data-tid="{T()[k]["id"]}"]')
    def drop(i, x, y, name=None):
        r = R(item(i)); page.mouse.move(r["x"] + 30, r["y"] + 14); page.mouse.down(); page.mouse.move(x - 20, y - 8, steps=8); page.mouse.move(x, y, steps=3); wait(300); page.mouse.move(x, y); wait(250); st = loc("#status").inner_text(); n = loc(".landbox.snd").count()
        if name: shot(name)
        page.mouse.up(); wait(800); return st, n
    pick = lambda *q: (loc(item(q[0])).click(), [loc(item(i)).click(modifiers=["Control"]) for i in q[1:]])
    quiet(); pick(*reversed(V)); q = lane(0); st, _ = drop(V[1], q["x"] + 400, q["y"] + 30, "2_drag_two"); c = of(*V); ck("무비 둘을 함께 끌어 놓기: 맨 앞부터 목록 순서로 이어짐", [m for _, m, _ in c] == V and c[0][2] == 0 and "2개" in st, (st, c, V)); u0 = [(i, m, s) for i, m, s in c]
    pick(*A); st, n = drop(A[1], lane(0)["x"] + 2 * ev("__nfcState.pps"), lane(0)["y"] + 30, "3_drag_sounds"); c = of(*A); ck("소리 셋을 함께: 놓은 시간에 층층이", len(c) == 3 and len({i for i, _, _ in c}) == 3 and len({s for _, _, s in c}) == 1 and abs(c[0][2] - 2) < .1 and of(*V) == u0, f"{st} / {c[0][2]}초"); shot("4_sounds")
    ck("넣은 소리 셋이 골라짐", ev("__nfcState.sel.size") == 3); page.keyboard.press("Control+z"); wait(500); ck("Ctrl+Z 한 번에 셋 모두 되돌림", not of(*A))
    clear(); page.keyboard.press("Escape"); loc(item(ids[0])).click(); page.keyboard.press("Control+a"); drop(V[0], lane(0)["x"] + 300, lane(0)["y"] + 30); ck("섞인 여섯 개를 함께: 무비는 이어서, 이미지·소리는 맨 앞에 쌓임", [s for _, m, s in of(*V)][0] == 0 and len(of(*V)) == 2 and {s for _, _, s in of(*A, *I)} == {0} and len(of(*A, *I)) == 4); shot("5_mixed")
    # ── 지우기
    clear(); page.keyboard.press("Escape"); pick(A[0], A[1]); page.keyboard.press("Backspace"); wait(600); ck("Backspace: 고른 둘을 목록에서 (쓰지 않으면 묻지 않음)", ev("__nfcState.v.media.length") == 4 and not loc("#modal.show, .modal.show").count()); page.keyboard.press("Control+z"); wait(600); ck("Ctrl+Z로 돌아옴", ev("__nfcState.v.media.length") == 6)
    loc(item(V[0])).dblclick(); wait(800); loc(item(V[1])).dblclick(); wait(800); ck("두 번 누르기: 맨 뒤에 이어 붙임", [m for _, m, _ in of(*V)] == V)
    pick(V[1], A[0]); page.keyboard.press("Delete"); wait(500); txt = ev("document.body.innerText"); shot("6_ask"); ck("쓰는 것이 섞이면 한 번 묻기", "고르신 2개를 미디어 목록에서 지울까요?" in txt and "원본 파일은 지우지 않습니다" in txt); page.keyboard.press("Escape"); wait(400); ck("취소하면 그대로", ev("__nfcState.v.media.length") == 6)
    pick(V[1], A[0]); page.keyboard.press("Delete"); wait(500); page.keyboard.press("Enter"); wait(700); ck("지우면 타임라인의 클립도 함께", ev("__nfcState.v.media.length") == 4 and [m for _, m, _ in of(*V)] == V[:1]); page.keyboard.press("Control+z"); wait(700); ck("Ctrl+Z 한 번에 모두", ev("__nfcState.v.media.length") == 6 and len(of(*V)) == 2)
    ev("__nfcState.focus = 'timeline'"); loc(f'.clip[data-cid="{T()[0]["clips"][0]["id"]}"]').first.click(); page.keyboard.press("Delete"); wait(600); ck("타임라인을 누른 뒤의 Delete는 클립만", ev("__nfcState.v.media.length") == 6 and len(of(*V)) == 1); page.keyboard.press("Control+z"); wait(500)
    # ── 자른 조각 다시 만들기
    ev("(async () => { const a = __nfcTest.api, v = __nfcState.v; await a.do('split', {t: 3.5 * v.tps}); __nfcTest.apply(await a.do('split', {t: 7 * v.tps})); await a.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false); await a.ai_set('claude', {on: true, limit: 5, notice: true}); })()"); wait(2500)
    cid = T()[0]["clips"][1]["id"]; loc(f'.clip[data-cid="{cid}"]').first.click(button="right"); wait(300); page.get_by_text("이 컷 다시 만들기", exact=False).first.click(); page.wait_for_function("__nfcState.order && __nfcState.order.v && !__nfcState.order.busy", timeout=90000); wait(900)
    PR = "REFERENCES\\n@이미지 1 — the general.\\n\\nTHE SHOT\\nHe raises his right fist. At 5.0 seconds he lowers it.\\nAt 8.5 seconds he turns to the left of the frame.\\n\\nSTYLE\\nReal skin."
    t = loc("#odPart").inner_text(); shot("7_part"); ck("어느 구간인지 보임", "원본 10.0초 중 3.5~7.0초" in t, t.replace("\n", " ")[:120]); w = R("#odPart .bar i")["w"] / R("#odPart .bar")["w"]; ck("구간 그림의 길이", abs(w - .35) < .02, f"{w:.2f}")
    ev(f"(async () => {{ const r = await __nfcTest.api.order_set({{prompt: '{PR}'}}); __nfcState.order.v = r.order; __nfcState.order.step = 2; __nfcTest.od ? __nfcTest.od() : 0; }})()"); wait(700)
    if not loc("#odPart").count() or not loc("#odSame, [data-odsame]").count(): loc("[data-odstep='2'], [data-odgo='2']").first.click(); wait(600)
    shot("8_step2"); ck("원래 글이 전체 길이임을 알림", "AI로 쓰면 이 구간의 동작만 남기고" in loc("#odPart").inner_text())
    loc("#odSame, [data-odsame]").first.click(); wait(600); t = loc("#odAskBox").inner_text(); shot("9_ask"); ck("'원래 프롬프트 그대로'를 누르면 먼저 알림", "10.0초 전체의 글" in t and "그래도 그대로 넣기" in t and not ev("__nfcState.order.v.text"), t.replace("\n", " ")[:160])
    loc("#odAskNo").click(); wait(300); ck("닫으면 아무 일도 없음", not loc("#odAskBox").count() and not ev("__nfcState.order.v.text"))
    loc("#odSame, [data-odsame]").first.click(); wait(400); loc("[data-odwhole]").click(); wait(1500); ck("그래도 그대로 넣기: 전체 글이 들어가고 검사에서 알림", "At 8.5 seconds" in ev("__nfcState.order.v.text") and "전체의 글입니다" in loc("#mBody").inner_text()); shot("10_whole")
    loc("#odSame, [data-odsame]").first.click(); wait(500)
    if loc("#odPartAi").count(): loc("#odPartAi").click(); page.wait_for_function("!__nfcState.order.busy", timeout=60000); wait(1200); shot("11_ai"); ck("AI로 이 구간에 맞추기: 전체 글 알림이 사라짐", "전체의 글입니다" not in loc("#mBody").inner_text() and ev("__nfcState.order.v.how") != "same", ev("__nfcState.order.v.how"))
    else: ck("안내 상자가 다시 열림", False)
    ck("화면 오류 없음", not errors, "; ".join(errors)[:300]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

"""애매한 이음새를 영상으로 보고 고르는 창 시험 (중간본 57). 이어지는데 방법이 갈리는 두 컷이어야 한다 (장군: 새 영상 → scene9 cut4).
    python3 lab/112_seam_pick_ui.py "앞 컷.mp4|뒤 컷.mp4" [pcenv 파이썬]"""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8812; FILES, PY = sys.argv[1], sys.argv[2]
OUT = "/tmp/nfc_ui_pick"; os.makedirs(OUT, exist_ok=True); fails = []; DATA = os.environ.get("KEEP") or tempfile.mkdtemp()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "1", "NFC_DEV_PLAY": "webm"}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
rows = lambda: [json.loads(x) for x in open(DATA + "/labels/picks.jsonl", encoding="utf-8")] if os.path.exists(DATA + "/labels/picks.jsonl") else []
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck = page.locator; wait = lambda ms=600: page.wait_for_timeout(ms); ev = page.evaluate; snap = lambda n: page.screenshot(path=f"{OUT}/{n}.png")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 2)", timeout=120000); wait(1500)
    c = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => c.id)"); L, R = c
    page.wait_for_function("__nfcState.v.seam_ready", timeout=120000); wait(3000)
    ev(f"__nfcTest.api.seam_confirm([{{left:'{L}',right:'{R}',kind:'cont',color:true,sharp:false}}])")
    done = "__nfcState.v.seam_badges.some(b => b.state === 'done')"
    page.wait_for_function(done, timeout=590000); wait(2500)
    d = ev(f"__nfcTest.api.seam_detail('{L}','{R}')")["seam"]; print("  ", d["current"]["method"], d["unsure"], [(m["label"], m["score"], m["ok"]) for m in d["methods"]])
    check("애매한 자리라고 알림", bool(d["unsure"]) and ck('.toast[data-still="ask"]').count() == 1, d["unsure"]); check("타임라인에 '골라 주세요'", "골라 주세요" in ck(".nfcb").first.inner_text()); snap("1_ask")
    ck('.toast[data-still="ask"] button').first.click(); page.wait_for_function("!!__nfcState.pick", timeout=15000); page.wait_for_function("document.querySelectorAll('#pkBox video').length === __nfcState.pick.v.items.length", timeout=30000); wait(1500)
    it = ev("__nfcState.pick.v.items"); print("  ", [(x["id"], x["name"], x["note"], x["rec"], x["now"]) for x in it])
    check("후보가 둘 이상, 추천은 하나", len(it) >= 2 and sum(x["rec"] for x in it) == 1 and sum(x["now"] for x in it) == 1)
    check("영상이 재생됨", ev("(() => { const d = document.querySelector('#pkBox video.on'); return d && !d.paused && d.videoWidth > 600 && d.currentTime > 0 })()")); snap("2_window")
    page.keyboard.press("b"); wait(700); check("B 글쇠로 바뀜", ck("#pkAbc").inner_text() == "B" and ck("[data-pk].on .l").inner_text() == "B"); page.click("#pkSlow"); wait(400); check("느리게", ev("document.querySelector('#pkBox video.on').playbackRate") == .25); snap("3_b")
    other = next(x for x in it if not x["now"]); page.click(f'[data-pk="{other["vi"]}"]'); wait(300); ck("#mBtns button.primary").click(); page.wait_for_function("!__nfcState.pick", timeout=20000)
    page.wait_for_function(f"__nfcState.v.seam_badges.some(b => b.state === 'done' && !b.ask)", timeout=300000); wait(2500)
    d = ev(f"__nfcTest.api.seam_detail('{L}','{R}')")["seam"]; check("고른 방법으로 바뀜", d["current"]["vi"] == other["vi"] and not d["ask"], d["current"]["method"])
    r = rows(); check("고른 것이 기록됨", len(r) == 1 and r[0]["what"] == "pick" and r[0]["vi"] == other["vi"] and len(r[0]["shown"]) == len(it) and len(r[0]["methods"]) >= 4 and len(os.listdir(DATA + "/labels/seams/" + r[0]["clips"])) == len(it), r and {k: r[0][k] for k in ("what", "vi", "rec", "shown", "before")})
    page.keyboard.press("Control+z"); wait(2500); r = rows(); check("되돌린 것도 기록됨", len(r) == 2 and r[1]["what"] == "undo" and r[1]["vi"] == other["vi"], len(r))
    page.keyboard.press("Control+y"); wait(1500); check("다시 하기는 기록하지 않음", len(rows()) == 2)
    ck(".nfcb").first.click(); wait(1200); check("패널에도 단추", ck('[data-nfc="pick"]').count() == 1); snap("4_panel"); ck('[data-nfc="pick"]').click(); page.wait_for_function("!!__nfcState.pick"); wait(1500)
    ck("#mBtns button").nth(1).click(); page.wait_for_function("!__nfcState.pick"); wait(1200); r = rows(); check("그대로 두기도 기록됨", len(r) == 3 and r[2]["what"] == "keep", len(r))
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

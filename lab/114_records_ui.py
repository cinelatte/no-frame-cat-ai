"""기록 관리 시험 (중간본 58). 이어지는 컷 넷이어야 한다 (scene8 cut1~4, 960×540으로 줄인 것이면 빠르다).
    python3 lab/114_records_ui.py "a.mp4|b.mp4|c.mp4|d.mp4" [pcenv 파이썬]"""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8814; FILES, PY = sys.argv[1], sys.argv[2]
OUT = "/tmp/nfc_ui_rec"; os.makedirs(OUT, exist_ok=True); fails = []; DATA = os.environ.get("KEEP") or tempfile.mkdtemp(); EXP = tempfile.mkdtemp()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


log = open("/tmp/nfc114.log", "w"); srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "1", "NFC_DEV_PLAY": "webm", "NFC_DEV_EXPORT": EXP}, stdout=log, stderr=log)
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
P = lambda f: os.path.join(DATA, "labels", f)
rows = lambda f: [json.loads(x) for x in open(P(f), encoding="utf-8")] if os.path.exists(P(f)) else []
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck, ev, wait, snap = page.locator, page.evaluate, (lambda ms=600: page.wait_for_timeout(ms)), (lambda n: page.screenshot(path=f"{OUT}/{n}.png"))
    btn = lambda t: ck("#mBtns button", has_text=t)
    ck('[data-act="records"]').click(); page.wait_for_function("!!__nfcState.rec"); wait(300); check("빈 창: 0곳, 단추는 눌리지 않음", "0곳" in ck("#mBody").inner_text() and ck('[data-rcgo]:not([disabled])').count() == 0); snap("0_empty")
    page.keyboard.press("Escape"); wait(300); check("Esc로 닫힘", ev("!__nfcState.rec && !__nfcState.modal"))
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 4)", timeout=120000); wait(1500)
    c = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => c.id)"); pairs = list(zip(c, c[1:]))
    page.wait_for_function("__nfcState.v.seam_ready", timeout=180000); wait(2000)
    ev("__nfcTest.api.seam_confirm(" + json.dumps([{"left": l, "right": r, "kind": "cont", "color": True, "sharp": False} for l, r in pairs]) + ")")
    page.wait_for_function("__nfcState.v.seam_badges.filter(b => b.state === 'done').length === 3", timeout=590000); wait(3000)
    print("  ", ev("__nfcState.v.seam_badges.map(b => b.state + ' ' + (b.text || ''))"))

    def export():
        n = ev("__nfcState.v.rev || 0"); r = ev("__nfcTest.api.export_start('video', {})"); assert r["ok"], r
        for _ in range(600):
            wait(500); t = open("/tmp/nfc114.log").read() + "".join(open(os.path.join(d, f), encoding="utf-8", errors="ignore").read() for d, _, fs in os.walk(DATA) for f in fs if f == "editor.log")
            if t.count("이음새 기록 ") > export.n: export.n = t.count("이음새 기록 "); return
        raise SystemExit("내보내기가 끝나지 않음")
    export.n = 0; export(); f = rows("final.jsonl"); print("  ", [(x["vi"], x["rec"], x["method"], x["seen"]["kind"], x["seen"].get("scene")) for x in f]); print("  ", [(m["key"], m["jump"], m["score"]["total"]) for m in f[0]["methods"]])
    check("내보내면 이음새 셋이 모두 남음", len(f) == 3 and all(x["vi"] is not None and x["vi"] == x["rec"] for x in f), len(f)); check("한 군데 튐·장면 성격이 있음", all(m["jump"] is not None for x in f for m in x["methods"]) and all({"move", "bright", "talk_a", "talk_b"} <= set(x["seen"]["scene"]) for x in f))
    L, R = pairs[1]; d = ev(f"__nfcTest.api.seam_detail('{L}','{R}')")["seam"]; other = next(m["vi"] for m in d["methods"] if m["vi"] != d["current"]["vi"] and m["key"] != "plain")
    ev(f"__nfcTest.api.seam_choose('{L}','{R}','',null,{{}},{other}).then(r => {{ window.__c = r; }})"); page.wait_for_function("window.__c"); check("방법 바꿈", ev("window.__c.ok"), ev("window.__c.error || ''"))
    page.wait_for_function("__nfcState.v.seam_badges.filter(b => b.state === 'done').length === 3", timeout=300000); wait(4000); export(); f = rows("final.jsonl"); check("다시 내보내도 셋, 하나만 바꿈", len(f) == 3 and sum(x["vi"] != x["rec"] for x in f) == 1, [(x["vi"], x["rec"]) for x in f])
    ck('[data-act="records"]').click() if ck('[data-act="records"]').count() else ev("document.querySelector('body')"); wait(500)
    if not ev("!!__nfcState.rec"): ck("#menus button, .topmenu button, [data-menu='file']").first.click(); wait(300); page.get_by_text("기록 관리…").click(); wait(500)
    t = ck("#mBody").inner_text(); check("첫 화면 숫자", "3곳" in t and "추천 그대로 2" in t and "바꿈 1" in t and "되돌림 0" in t); snap("1_home")
    ck('[data-rcgo="list|seam"]').click(); wait(500); check("목록 셋", ck(".rcI").count() == 3); snap("2_list"); ck('[data-rcst="change"]').click(); wait(200); check("바꿈만 보기", ck(".rcI").count() == 1, ck(".rcI").inner_text().replace("\n", " / "))
    ck("[data-rcclip]").click(); page.wait_for_function("(() => { const v = [...document.querySelectorAll('.rcV video')]; return v.length > 1 && v.every(x => x.videoWidth > 100 && x.currentTime > 0); })()", timeout=20000); check("그때 본 화면이 재생됨", ck(".rcV em").count() == 2, ck(".rcV").inner_text().replace("\n", " ")); snap("3_clips")
    btn("뒤로").click(); wait(400); ck('[data-rcgo="pack|seam"]').click(); wait(500); ck("#rcFull").click(); wait(200); txt = ev("__nfcState.rec.text"); snap("4_pack"); names = [os.path.basename(x) for x in FILES.split("|")]
    check("보여 준 글에 이름·경로가 없음", not any(n in txt or n[:-4] in txt for n in names) and DATA not in txt and ".mp4" not in txt and ck(".rcPre").inner_text().strip() == txt.strip())
    btn("꺼내기").click(); wait(800); q = os.path.join(EXP, "NFC 이음새 기록.txt"); check("보여 준 그대로 저장", os.path.exists(q) and open(q, encoding="utf-8").read() == txt); head, *rs = open(q, encoding="utf-8").read().splitlines(); print("   한 줄:", rs[0][:700]); check("줄마다 읽힘", json.loads(head)["seams"] == 3 and [json.loads(x)["state"] for x in rs].count("as") == 2)
    ck('[data-rcsw="seam"]').click(); wait(400); check("끄기", ck('[data-rcsw="seam"]').get_attribute("aria-checked") == "false" and json.load(open(os.path.join(DATA, "editor_settings.json"), encoding="utf-8"))["notes"]["seam"] is False); btn("닫기").click(); wait(300)
    k0 = len(rows("picks.jsonl")); page.keyboard.press("Control+z"); wait(2500); check("끈 동안 되돌려도 남지 않음", len(rows("picks.jsonl")) == k0, k0); page.keyboard.press("Control+y"); wait(1500); ev("__nfcTest.api.notes_set('seam', true)")
    page.keyboard.press("Control+z"); wait(2500); r = rows("picks.jsonl"); check("켠 뒤 되돌림은 남고, 돌아간 방법도 적힘", len(r) == k0 + 1 and r[-1]["what"] == "undo" and r[-1]["now"] is not None, r[-1].get("now"))
    v = ev("__nfcTest.api.notes_view()")["notes"]["seam"]; check("추천으로 돌아갔으니 추천 그대로 셋", (v["as"], v["change"], v["undo"]) == (3, 0, 0), v)
    ev("__nfcTest.S().sel.clear()"); ck("text=파일").first.click(); wait(300); page.get_by_text("기록 관리…").click(); page.wait_for_function("!!__nfcState.rec"); wait(300); check("파일 메뉴로도 열림", True); ck('[data-rcgo="list|seam"]').click(); wait(400)
    ck("[data-rcdel]").first.click(); wait(200); check("한 번 누르면 묻기만", ck(".rcI").count() == 3 and ck(".rcSure").count() == 1); ck(".rcSure").click(); wait(500); check("한 건 지움", ck(".rcI").count() == 2 and len(rows("final.jsonl")) == 2); btn("뒤로").click(); wait(300); btn("닫기").click(); wait(300)
    export(); check("지운 자리는 다시 내보내도 남지 않음", len(rows("final.jsonl")) == 2)
    ev("__nfcTest.api.notes_view()"); ck("text=파일").first.click(); wait(300); page.get_by_text("기록 관리…").click(); wait(500); ck('[data-rcgo="del|seam"]').click(); wait(200); snap("5_del"); btn("지우기").click(); wait(600); check("모두 지움", "0곳" in ck("#mBody").inner_text() and not rows("final.jsonl") and not rows("picks.jsonl") and not os.path.exists(P("seams")))
    page.set_viewport_size({"width": 1100, "height": 640}); wait(400); snap("6_small"); box = ck("#modal .card").bounding_box(); check("작은 창에서도 화면 안에", box["y"] >= 0 and box["y"] + box["height"] <= 640, box)
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

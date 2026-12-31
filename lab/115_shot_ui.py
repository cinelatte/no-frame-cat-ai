"""장면이 바뀌는 자리에서 잇기 · 체크리스트 저절로 뜨기 · 후보 3개 시험 (중간본 58-1).
뒤 영상이 앞 영상의 장면을 잠깐 되풀이하다 장면이 바뀌는 컷 셋이어야 한다 (scene8 cut1~3, 960×540으로 줄인 것이면 빠르다).
    python3 lab/115_shot_ui.py "a.mp4|b.mp4|c.mp4" [pcenv 파이썬]"""
import glob, json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8815; FILES, PY = sys.argv[1], sys.argv[2]
OUT = "/tmp/nfc_ui_shot"; os.makedirs(OUT, exist_ok=True); fails = []; DATA = os.environ.get("KEEP") or tempfile.mkdtemp(); EXP = tempfile.mkdtemp()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


log = open("/tmp/nfc115.log", "w"); srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "1", "NFC_DEV_PLAY": "webm", "NFC_DEV_EXPORT": EXP}, stdout=log, stderr=log)
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck, ev, wait, snap = page.locator, page.evaluate, (lambda ms=600: page.wait_for_timeout(ms)), (lambda n: page.screenshot(path=f"{OUT}/{n}.png"))
    clips = lambda: ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => c.id)")

    def opened(sec):
        t = time.time(); seen = set()
        while time.time() - t < sec:
            if ev("!!__nfcState.v.cl_open"): return round(time.time() - t, 1), seen
            seen.add(ck("#sbText").inner_text() if ck("#seamBanner").is_visible() else ""); wait(250)
        return None, seen
    page.keyboard.press("Control+i"); t, seen = opened(240); check("처음 불러오면 저절로 뜸", t is not None, t); print("  ", seen)
    c = clips(); pairs = list(zip(c, c[1:])); n0 = ev("__nfcState.v.end")
    ev("__nfcTest.api.checklist(false)"); wait(800)
    ev("__nfcTest.api.seam_confirm(" + json.dumps([{"left": l, "right": r, "kind": "cont", "color": True, "sharp": False} for l, r in pairs]) + ")")
    page.wait_for_function("__nfcState.v.seam_badges.filter(b => b.state === 'done').length === 2", timeout=590000); wait(3000)
    for i, (l, r) in enumerate(pairs):
        d = ev(f"__nfcTest.api.seam_detail('{l}','{r}')")["seam"]; print("  ", [(m["key"], m["score"]) for m in d["methods"]], d.get("skip_why"), d["show"])
        check(f"{i + 1}번째 이음새: 장면이 바뀌는 자리에서 이음", d["current"]["method"] == "shot" and d["current"]["live"], d["current"]["method"]); check("섞는 방법은 시험하지 않음", d["skip_why"] == "shot_ok"); check("이어 볼 후보 3개", d["show"] == 3, d["show"])
        k = ev(f"__nfcTest.api.seam_picks('{l}','{r}')"); k = k.get("picks") or k; print("  ", *[(x["name"], x["note"], x["where"]) for x in k["items"]], sep="\n     ")
    ck(".nfcb").nth(1).click(); wait(1200); check("패널에 새 방법 이름", "장면이 바뀌는 자리에서 잇기" in ck("#inspector, #insp, body").first.inner_text()); snap("1_panel")
    ck('[data-nfc="pick"]').click(); page.wait_for_function("!!__nfcState.pick"); wait(2500); snap("2_pick"); page.keyboard.press("Escape"); wait(400); check("고르는 창 닫힘", ev("!__nfcState.pick"))
    check("짧아진 길이", ev("__nfcState.v.end") < n0, (n0 - ev("__nfcState.v.end")) / ev("__nfcState.v.tps || 1"))
    r = ev("__nfcTest.api.export_start('video', {})"); check("내보내기 시작", r["ok"], r.get("error", ""))
    for _ in range(600):
        wait(500); f = [x for x in glob.glob(EXP + "/**/*.mp4", recursive=True) if "part" not in x]
        if f and "이음새 기록 " in open("/tmp/nfc115.log").read() + "".join(open(x, encoding="utf-8", errors="ignore").read() for x in glob.glob(DATA + "/**/editor.log", recursive=True)): break
    print("   내보낸 파일", f); out = f[0]; subprocess.run(["cp", out, OUT + "/out.mp4"])
    # 목록에서 다시 넣기 · 같은 파일 다시 불러오기
    ev("document.activeElement && document.activeElement.blur(); __nfcTest.S().sel.clear()"); page.keyboard.press("Control+a"); wait(300); page.keyboard.press("Delete"); wait(1500); check("타임라인 비움", len(clips()) == 0, len(clips()))
    page.keyboard.press("Control+i"); wait(1200); q = ck(".toast", has_text="이미 미디어 목록에"); check("같은 파일이면 물어봄", q.count() == 1, q.inner_text() if q.count() else ""); snap("3_again")
    q.locator("button", has_text="타임라인에 넣기").click(); page.wait_for_function("__nfcState.v.tracks.find(t => t.kind === 'video').clips.length === 3", timeout=20000); t, seen = opened(60); check("목록에서 넣어도 체크리스트가 저절로 뜸", t is not None, t)
    ev("__nfcTest.api.checklist(false)"); wait(800); mid = ev("__nfcState.v.media[0].id"); n = len(clips()); ev(f"__nfcTest.api.add_to_timeline(['{mid}'], null)"); wait(1500); t, seen = opened(60); check("하나만 끌어 넣어도 뜸", t is not None, t); print("  ", ev("[__nfcState.v.seam_pending, __nfcState.v.seam_total]"))
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

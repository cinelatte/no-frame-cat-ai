"""펀치 인 화면 시험 (중간본 48). 서버는 스스로 띄운다.
    python3 lab/97_punch_ui.py "앞.mp4|이어지는뒤.mp4|다른컷.mp4" [pcenv 파이썬]"""
import os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8797
FILES = sys.argv[1]; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_punch"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), tempfile.mkdtemp()], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0"},
                       stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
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
    page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === {n})", timeout=120000); page.wait_for_timeout(1500)
    V = lambda: page.evaluate("__nfcState.v.tracks.find(t => t.kind === 'video').clips")
    pi = lambda i: next((f["p"] for f in V()[i]["fx"] if f["kind"] == "punch_in"), None)
    clip = lambda i: page.locator(f'.lane > .clip[data-cid="{V()[i]["id"]}"]')

    def sel(i):
        q = clip(i).bounding_box(); page.mouse.click(q["x"] + min(60, q["width"] / 2), q["y"] + q["height"] / 2); page.wait_for_timeout(350)

    def ruler(t):
        q = clip(0).bounding_box(); k = page.evaluate("__nfcState.pps / __nfcState.v.tps"); r = page.locator("#ruler").bounding_box()
        page.mouse.click(q["x"] + (t - V()[0]["start"]) * k, r["y"] + 10); page.wait_for_timeout(400)
    ck = page.locator

    def until(f, t=25):                                # 뒤 작업이 많으면 늦으므로 될 때까지 기다린다
        t0 = time.time()
        while time.time() - t0 < t and not f(): page.wait_for_timeout(150)
        page.wait_for_timeout(250); return f()
    sel(0); check("넣기 전 단추", ck('[data-pi="hold"]').count() == 1 and ck(".piBox").count() == 0); page.screenshot(path=OUT + "/1_none.png")
    ck('[data-pi="hold"]').click(); page.wait_for_function("document.querySelector('.piBox img')", timeout=20000); page.wait_for_timeout(300)
    q = pi(0); check("확대 → 120%, 기준점은 얼굴", q and q["z0"] == q["z1"] == 1.2 and [q["x"], q["y"]] != [.5, .5], str(q))
    check("타임라인 표시", "120%" in clip(0).locator(".pbadge").inner_text()); page.screenshot(path=OUT + "/2_hold.png")
    # 막대: 끄는 동안은 기록하지 않고, 놓으면 기록
    s = ck('[data-pibar="z"]'); u0 = page.evaluate("__nfcState.v.undo")
    s.evaluate("e => { e.value = 150; e.dispatchEvent(new Event('input', {bubbles: true})); }"); page.wait_for_timeout(250)
    w = page.evaluate("(() => { const a = document.querySelector('.piBox').getBoundingClientRect(), f = document.querySelector('.fr.main').getBoundingClientRect(); return f.width / a.width; })()")
    check("끄는 동안: 틀이 따라 줄고 기록은 그대로", pi(0)["z0"] == 1.2 and abs(w - 1 / 1.5) < .01, f"{w:.3f}")
    s.evaluate("e => e.dispatchEvent(new Event('change', {bubbles: true}))"); page.wait_for_timeout(500)
    check("놓으면 기록", pi(0)["z0"] == pi(0)["z1"] == 1.5)
    # 틀 끌기
    f = ck(".fr.main").bounding_box(); a = ck(".piBox").bounding_box(); old = pi(0)
    page.mouse.move(f["x"] + f["width"] / 2, f["y"] + f["height"] / 2); page.mouse.down(); page.mouse.move(a["x"] - 50, a["y"] - 50, steps=8); page.wait_for_timeout(200); page.screenshot(path=OUT + "/3_drag.png"); page.mouse.up(); page.wait_for_timeout(500)
    check("틀을 왼쪽 위 끝으로 (화면 밖으로는 나가지 않음)", (pi(0)["x"], pi(0)["y"]) == (0, 0), f"{old['x']},{old['y']} → {pi(0)['x']},{pi(0)['y']}")
    ck('[data-pi="face"]').click(); until(lambda: pi(0)["x"] > 0); check("얼굴을 기준으로", abs(pi(0)["x"] - q["x"]) < .02 and abs(pi(0)["y"] - q["y"]) < .02, f"{pi(0)['x']}, {pi(0)['y']}")
    # 움직임
    ck('[data-pi="in"]').click(); page.wait_for_timeout(500); g = pi(0)
    check("당겨 들어가기: 클립 길이만큼", (g["z0"], g["z1"], g["b"] - g["a"]) == (1.0, 1.5, V()[0]["dur"]) and ck("[data-pibar]").count() == 2)
    ck("[data-piease]").check(); page.wait_for_timeout(400); check("천천히 시작하고 멈추기", pi(0)["ease"] is True)
    s = ck('[data-pibar="z0"]'); s.evaluate("e => { e.value = 110; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }"); page.wait_for_timeout(500)
    check("처음 110% → 점선 틀", pi(0)["z0"] == 1.1 and ck(".fr.dash").count() == 1); page.screenshot(path=OUT + "/4_move.png")
    page.keyboard.press("Control+z"); page.wait_for_timeout(400); check("되돌리기", pi(0)["z0"] == 1.0)
    # 나누고 확대
    ruler(V()[2]["start"] + 60 * page.evaluate("__nfcState.v.frame")); m = len(V()); sel(2)
    clip(2).click(button="right", position={"x": 60, "y": 30}); page.wait_for_timeout(200); t = ck("#ctxmenu").inner_text(); page.screenshot(path=OUT + "/5_menu.png")
    check("오른쪽 클릭 메뉴", all(x in t for x in ("120% 확대", "당겨 들어가기", "나누고 뒤를 확대")))
    ck("#ctxmenu >> text=재생 위치에서 나누고 뒤를 확대").click(); page.wait_for_function(f"__nfcState.v.tracks.find(t => t.kind === 'video').clips.length === {m + 1}", timeout=20000); page.wait_for_timeout(500)
    check("나누고 뒤만 확대, 뒤 조각이 골라짐", len(V()) == m + 1 and pi(2) is None and pi(3)["z0"] == 1.2 and page.evaluate("[...__nfcState.sel][0]") == V()[3]["id"], len(V()))
    # 컷 연결 칸
    k = [V()[0]["id"], V()[1]["id"]]; page.locator(f'.nfcb[data-left="{k[0]}"], .nfcb').first.click(); page.wait_for_timeout(900)
    page.screenshot(path=OUT + "/6_seam.png"); print("  ", ck("#insBody").inner_text()[:300].replace("\n", " / ")); check("컷 연결 칸에 단추", ck('[data-nfc="punch"]').count() == 1)
    ck('[data-nfc="punch"]').click(); until(lambda: pi(1)); check("뒤 컷을 확대해서 감추기", pi(1) and pi(1)["z0"] == 1.2 and ck('[data-nfc="punchoff"]').count() == 1, str(pi(1)))
    ck('[data-nfc="punchoff"]').click(); check("컷 연결 칸에서 지우기", until(lambda: pi(1) is None))
    # 여러 개
    page.keyboard.press("Control+a"); page.wait_for_timeout(300); page.locator('.mtop[data-menu="modify"]').click(); page.wait_for_timeout(200); page.locator("#menuPop >> text=펀치 인: 120% 확대").click(); page.wait_for_function("__nfcState.v.tracks.find(t => t.kind === 'video').clips.every(c => c.fx.some(f => f.kind === 'punch_in'))", timeout=20000); page.wait_for_timeout(600)
    check("고른 것 모두", all(pi(i) and pi(i)["z0"] == 1.2 for i in range(len(V()))))
    page.screenshot(path=OUT + "/7_all.png"); check("여러 개 칸", ck("[data-pim]").count() == 4); page.keyboard.press("Escape"); sel(0); page.wait_for_timeout(500); ck('[data-pi="del"]').click(); until(lambda: pi(0) is None); check("지우기", pi(0) is None and pi(1) is not None)
    check("화면 오류 없음", not errors, "; ".join(errors)[:300]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음"))
sys.exit(bool(fails))

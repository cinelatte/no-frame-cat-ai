"""직접적인 말을 그대로 쓰고, 거부되면 그때 바꾸기 · '꼭 찾을 말' 화면 시험 (중간본 59-1, 가짜 AI와 가짜 CLI).
    python3 lab/118_refused_ui.py "앞 컷.mp4|다시 만들 컷.mp4|뒤 컷.mp4" 새영상.mp4 사전폴더 [pcenv 파이썬]"""
import functools, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8818; PY = sys.argv[4] if len(sys.argv) > 4 else sys.executable
OUT = "/tmp/nfc_ui_refused"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); os.makedirs(V); os.makedirs(FAKE); fails = []
files = [shutil.copy(p, T) for p in sys.argv[1].split("|")]; vid = shutil.copy(sys.argv[2], os.path.join(V, "r0.mp4"))
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=web.serve_forever, daemon=True).start()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


def mode(*m): open(os.path.join(FAKE, "mode.txt"), "w").write(",".join(m))
env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": vid, "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_HF_EVERY": "0.5", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": sys.argv[3], "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), os.path.join(T, "data")], env=env, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e))); page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck, ev, wait = page.locator, page.evaluate, lambda ms=600: page.wait_for_timeout(ms); shot = lambda n: page.screenshot(path=f"{OUT}/{n}.png"); od = lambda: ev("__nfcState.order && __nfcState.order.v")
    idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=90000); num = lambda s: float(s.split("$")[1].split()[0].strip(")·,"))
    mode("ok"); ev("__nfcTest.api.dict_folder()"); wait(1500); ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 3)", timeout=120000); wait(1500); page.keyboard.press("Control+s"); wait(900)
    c = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")[1]["id"]
    def menu():
        ck(f'.clip[data-cid="{c}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200); ck("#odAct").count() and not ck("#odAct").input_value() and (ck("#odAct").fill("주먹을 내린다"), wait(900))
    menu(); ck("#odAct").fill("이마에서 피가 한 줄 흘러내린다"); wait(900); page.get_by_text("다음: 프롬프트").click(); wait()
    # 꼭 찾을 말
    check("'꼭 찾을 말' 칸이 보임", ck("#odMust").is_visible()); page.click("#odAi"); idle(); wait(); v = od(); c1 = ck("#odAi").inner_text(); check("비우면 AI가 정한 말만", not any(e["must"] for e in v["refs"]["els"]))
    ck("#odMust").fill("이마의 피, carousel"); wait(1200); c2 = ck("#odAi").inner_text(); check("적으면 다시 찾는 비용이 버튼에 더해짐", num(c2) > num(c1), (c1, c2)); shot("1_must")
    page.click("#odAi"); idle(); wait(); v = od(); els = v["refs"]["els"]; check("적은 말을 맨 앞에서 찾음", [e["name"] for e in els][:2] == ["이마의 피", "carousel"] and els[0]["must"] and els[1]["must"] and not els[2]["must"], [(e["name"], e["n"], e["both"]) for e in els])
    check("영어로 적은 말도 한글로 함께 찾음", "회전목마" in els[1]["ko"] and "forehead" in els[0]["en"] and "이마" in els[0]["ko"], (els[1]["ko"], els[1]["en"]))
    ck(".odRf").last.scroll_into_view_if_needed(); wait(300); shot("2_must_refs")
    # 직접적인 말은 그대로
    t = v["text"].replace("THE SHOT\n", "THE SHOT\nA line of blood runs down his forehead at 1 second.\n"); ck("#odText").fill(t); wait(1300); ch = od()["check"]
    check("직접적인 말을 막지 않음", not [x for x in ch if x["lv"] == "bad"] and any(x["lv"] == "ok" and "blood" in x["hit"] for x in ch), [x["t"][:40] for x in ch if x["hit"] == "blood"]); check("거부되기 전에는 바꾸기 안내가 없음", ck(".odDn").count() == 0)
    # 거부 → 그때 바꾸기
    mode("blood"); ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector(".hfC", timeout=60000); wait(300); check("비용 창에 '고쳐야 할 것'이 없음", ck(".warnNote").count() == 0); ck("#mBtns .primary").click()
    page.wait_for_function("__nfcState.order.v.takes.some(t => t.refused)", timeout=60000); wait(700); check("거부된 영상에 바꾸기 버튼", ck("[data-tksoft]").count() == 1); shot("3_refused")
    page.click("[data-tksoft]"); wait(400); check("거부 안내와 걸린 말", ck(".odDn").is_visible() and "blood" in ck(".odDn").inner_text() and "1개" in ck(".odDn").inner_text(), ck(".odDn").inner_text().replace("\n", " ")); shot("4_notice"); was = od()["text"]
    page.click("#odSoft"); wait(200); check("바꾸는 동안 표시", "바꾸는 중" in ck("#odSoft").inner_text()); idle(); wait(); v = od(); a, z = was.splitlines(), v["text"].splitlines()
    check("그 문장만 바뀜", "A thin dark line runs down his forehead at 1 second." in v["text"] and len(a) == len(z) and sum(x != y for x, y in zip(a, z)) == 1 and not v["denied"] and ck(".odDn").count() == 0); check("영상은 저절로 만들지 않음", len(v["takes"]) == 1); shot("5_softened")
    page.click("#odBack"); idle(); wait(300); check("이전 글로 되돌리면 직접적인 말로", od()["text"] == was and od()["denied"]); page.click("#odBack"); idle(); wait(300)
    page.keyboard.press("Escape"); wait(700); menu(); page.click('[data-odstep="2"]'); wait(300); check("다시 열어도 그대로", "thin dark line" in od()["text"] and od()["refs"]["must"] == "이마의 피, carousel" and ck("#odMust").input_value() == "이마의 피, carousel")
    ck("#odText").fill(was); wait(1300); check("거부된 말을 다시 쓰면 알림", any(x["lv"] == "bad" and x["hit"] == "blood" for x in od()["check"])); ck("#odText").fill(v["text"]); wait(1200)
    mode("blood"); ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector(".hfC", timeout=60000); wait(300); ck("#mBtns .primary").click(); page.wait_for_function("__nfcState.order.v.takes.some(t => t.st === 'done')", timeout=60000); check("바꾼 글은 만들어짐", True)
    # 요청 단계에서 바로 거부
    page.click('[data-odstep="2"]'); wait(300); ck("#odText").fill(was + "\n"); wait(1200); mode("deny"); ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector(".hfC", timeout=60000); wait(300); ck("#mBtns .primary").click(); idle(); wait(700)
    check("요청하자마자 거부되어도 안내", ck(".odDn").count() == 1, (ck("#mBody").inner_text()[:60], od()["denied"])); shot("6_deny"); check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

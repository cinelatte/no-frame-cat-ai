"""영상 생성 화면 시험 (중간본 55, 가짜 CLI). 연결 안내 → 비용 → 4개 만들기 → 비교·이어 보기 → 완료 → 고화질.
    python3 lab/108_generate_ui.py "앞 컷.mp4|뒤 컷.mp4" "새1.mp4|새2.mp4|…" [pcenv 파이썬]"""
import functools, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8808; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_gen"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); os.makedirs(V); os.makedirs(FAKE); fails = []
files = [shutil.copy(p, T) for p in sys.argv[1].split("|")]; vids = [shutil.copy(p, os.path.join(V, f"r{i}.mp4")) for i, p in enumerate(sys.argv[2].split("|"))]
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=web.serve_forever, daemon=True).start()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


def mode(*m): open(os.path.join(FAKE, "mode.txt"), "w").write(",".join(m))
env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": "|".join(vids), "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_HF_EVERY": "0.5", "NFC_DEV_NEW": "|".join(vids[:2]), "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), os.path.join(T, "data")], env=env, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); cx = b.new_context(viewport={"width": 1600, "height": 900}, permissions=["clipboard-read", "clipboard-write"]); page = cx.new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e))); page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck, ev, wait = page.locator, page.evaluate, lambda ms=600: page.wait_for_timeout(ms); shot = lambda n: page.screenshot(path=f"{OUT}/{n}.png"); od = lambda: ev("__nfcState.order && __nfcState.order.v")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 2)", timeout=120000); wait(1200); page.keyboard.press("Control+s"); wait(900)
    clips = lambda: ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")
    def menu(i, text):
        c = clips()[i]["id"]; ck(f'.clip[data-cid="{c}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text(text).last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(900)
    # 연결 안내
    mode("login"); menu(0, "연결 컷 생성… (다음 컷과의 사이)"); page.get_by_text("다음: 프롬프트").click(); wait(300); gen = ck("#mBtns button", has_text="영상 생성…")
    check("글이 없으면 생성할 수 없음", gen.is_disabled()); page.click("#odBase"); t_ = time.time()
    while not gen.is_enabled() and time.time() - t_ < 6: wait(50)
    check("글이 있으면 '영상 생성…'", gen.is_enabled(), f"{time.time() - t_:.2f}초"); shot("1_prompt")
    gen.click(); page.wait_for_selector('[data-hf="login"]', timeout=20000); shot("2_login"); check("로그인 안내: 설치 두 단계는 끝난 것으로", ck(".hfS.ok").count() == 2 and ck(".hfS.now").count() == 1)
    page.click('[data-hf="login"]'); page.wait_for_selector(".hfOk", timeout=20000); shot("3_connected"); check("로그인이 끝나면 저절로 연결됨", "4,331" in ck(".hfOk").inner_text(), ck(".hfOk").inner_text())
    # 비용
    page.get_by_text("영상 생성 계속").click(); page.wait_for_selector(".hfC", timeout=60000); wait(300); check("비용: 1개", "12크레딧" in ck(".hfC").inner_text() and "4,319" in ck(".hfC").inner_text(), ck(".hfC").inner_text().replace("\n", " "))
    page.click('[data-od="count"][data-v="4"]'); wait(300); t = ck(".hfC").inner_text(); check("4개로 바꾸면 합계", "× 4" in t and "48크레딧" in t and "48크레딧으로 4개 만들기" in ck("#mBtns").inner_text(), t.replace("\n", " ")); shot("4_cost")
    mode("nsfw2"); ck("#mBtns .primary").click(); page.wait_for_selector(".tkG", timeout=60000); wait(300); check("만드는 중 네 칸", ck(".tk").count() == 4); shot("5_making")
    page.wait_for_function("__nfcState.order.v.takes.filter(t => t.st === 'done' && t.look).length === 3", timeout=60000); wait(500); ts = od()["takes"]; shot("6_done")
    check("세 개 완성, 한 개는 거부 이유", [t["st"] for t in ts].count("stop") == 1 and "거부" in ck(".tk .err").inner_text(), ck(".tk .err").inner_text().replace("\n", " ")); check("고르기 전에는 완료를 누를 수 없음", ck("#mBtns .primary").is_disabled())
    # 비교
    page.click(f'[data-tk="{ts[0]["id"]}"] .tkI'); page.wait_for_selector("#tkV", timeout=60000); page.wait_for_function("document.querySelector('#tkV').currentTime > .4", timeout=20000)
    check("고르면 이어서 재생", abs(ev("document.querySelector('#tkV').duration") - 8) < .2, ev("document.querySelector('#tkV').duration")); check("구간 막대: 앞 컷 · 1번 · 뒤 컷", ck(".tkS").inner_text().split() == ["앞", "컷", "1번", "뒤", "컷"], ck(".tkS").inner_text().split()); shot("7_play")
    page.click(".tkS span.me"); wait(200); a = ev("document.querySelector('#tkV').currentTime"); check("구간을 누르면 이음 조금 앞으로", 1.3 < a < 2.2, a)
    ev("document.querySelector('#tkV').pause()"); ev("document.querySelector('#tkV').currentTime = 3"); page.click(f'[data-tk="{ts[2]["id"]}"] .tkI'); page.wait_for_function(f"(document.querySelector('#tkV') || {{}}).dataset && document.querySelector('#tkV').dataset.id === '{ts[2]['id']}'", timeout=60000); wait(500); check("3번으로 바꿔 보기", "3번을 타임라인에 넣기" in ck("#mBtns").inner_text())
    page.click("#odNew"); page.wait_for_function("__nfcState.order.v.takes.length === 6 && !__nfcState.order.busy", timeout=60000); wait(2500); check("내려받은 영상 두 개를 한꺼번에", ck(".tk").count() == 6 and od()["pick"] == od()["takes"][4]["id"]); shot("8_files")
    page.click(f'[data-tkwhy="{od()["takes"][5]["id"]}"].x'); wait(300); page.click("#whDrop"); wait(700); check("목록에서 빼도 파일은 그대로", ck(".tk").count() == 5 and os.path.exists(vids[1]))
    page.click(f'[data-tk="{ts[0]["id"]}"] .tkI'); wait(1500); ck("#mBtns .primary").click(); page.wait_for_function("!__nfcState.order", timeout=30000); wait(1000); check("완료: 타임라인에", len(clips()) == 3 and clips()[1]["name"].endswith(" 1.mp4"), [c["name"] for c in clips()]); shot("9_timeline")
    # 고화질
    mode(); menu(1, "초안을 고화질로 완성…"); page.wait_for_selector(".hfC", timeout=60000); wait(300); check("고화질 완성 비용", "64크레딧으로 완성하기" in ck("#mBtns").inner_text(), ck(".hfC").inner_text().replace("\n", " ")); shot("10_final")
    page.click('[data-od="fin"][data-v="4k"]'); page.wait_for_function("__nfcState.order.q && __nfcState.order.q.res === '4K'", timeout=30000); wait(300); check("4K 비용", "112크레딧" in ck(".hfC").inner_text()); page.click('[data-od="fin"][data-v="1080p"]'); page.wait_for_function("__nfcState.order.q && __nfcState.order.q.res === '1080p'", timeout=30000); wait(300)
    ck("#mBtns .primary").click(); page.wait_for_selector(".tkG", timeout=30000); wait(200); ck("#mBtns button").first.click(); wait(500); check("창을 닫음", ck("#modal").is_hidden())
    page.wait_for_selector(".toast:has-text('완성되었습니다')", timeout=30000); shot("11_toast"); page.locator(".toast button", has_text="보기").click(); page.wait_for_function("!!__nfcState.order", timeout=20000); wait(1500); L = od()["takes"][-1]; check("알림에서 바로 열면 완성본이 보임", L["final"] and L["st"] == "done", L["name"])
    page.wait_for_function("__nfcState.order.v.takes.every(t => t.st !== 'done' || t.look)", timeout=60000); page.click(f'[data-tk="{L["id"]}"] .tkI'); page.wait_for_selector("#tkV", timeout=60000); wait(800); shot("12_hd"); ck("#mBtns .primary").click(); page.wait_for_function("!__nfcState.order", timeout=30000); wait(800)
    check("초안 자리에 고화질", len(clips()) == 3 and "고화질" in clips()[1]["name"], [c["name"] for c in clips()])
    # 설치 안내 그림 · 크레딧 부족
    node = [False]; page.route("**/api/hf_state", lambda r: r.fulfill(json={"ok": True, "hf": {"st": "none", "node": node[0], "why": "Higgsfield CLI가 설치되어 있지 않습니다", "spaces": []}})); page.keyboard.press("Escape"); ck("#lanes").click(position={"x": 1200, "y": 20}) if ck("#lanes").count() else None; wait(400)
    if ck('[data-hf="set"]').count():
        ck('[data-hf="set"]').scroll_into_view_if_needed(); page.click('[data-hf="set"]'); wait(600); shot("13_node"); check("설정에서 여는 안내: 1단계 Node.js", ck(".hfS.now").inner_text().startswith("1"))
        node[0] = True; page.get_by_text("다시 확인").last.click(); wait(500); page.click('[data-hf="copy"]'); wait(300); check("2단계 명령 복사", ev("navigator.clipboard.readText()") == "npm install -g @higgsfield/cli"); shot("14_cli"); page.get_by_text("닫기").last.click()
    else: check("프로젝트 칸에 연결 설정", False)
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate(); web.shutdown()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); os._exit(bool(fails))

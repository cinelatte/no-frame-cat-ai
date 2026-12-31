"""60 화면 시험: 아쉬운 점 → 영상과 견주어 그 부분만 고쳐 쓰기 · 이유 남기고 빼기 · 교훈 후보와 승인 · 정리한 교훈 가져오기 · 눈금자 (가짜 AI와 가짜 CLI).
    python3 lab/120_why_ui.py "앞 컷.mp4|다시 만들 컷.mp4|뒤 컷.mp4" 새영상.mp4 사전본문폴더 교훈_모음.txt [pcenv 파이썬]"""
import functools, http.server, json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8820; PY = sys.argv[5] if len(sys.argv) > 5 else sys.executable
OUT = "/tmp/nfc_ui_why"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); D = os.path.join(T, "프롬프트사전"); fails = []
for d in (V, FAKE, os.path.join(D, "실패사례")): os.makedirs(d)
shutil.copytree(sys.argv[3], os.path.join(D, "사전")); shutil.copy(sys.argv[4], os.path.join(D, "실패사례", "교훈_모음.txt")); old = open(sys.argv[4], "rb").read()
files = [shutil.copy(p, T) for p in sys.argv[1].split("|")]; vid = shutil.copy(sys.argv[2], os.path.join(V, "r0.mp4"))
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=web.serve_forever, daemon=True).start()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


open(os.path.join(FAKE, "mode.txt"), "w").write("ok")
env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": vid, "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_HF_EVERY": "0.5", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_LUCK": "1", "NFC_DEV_DICT": D, "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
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
    ev("__nfcTest.api.dict_folder()"); wait(1500); ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 3)", timeout=120000); wait(1500); page.keyboard.press("Control+s"); wait(900)
    # 눈금자
    lab = lambda: [x.inner_text() for x in ck(".tlabel").all()]; a = lab(); check("시간은 필요한 자리만", a and all(re.fullmatch(r"\d+:\d\d", x) for x in a), a[:5])
    st = ev("(() => { const s = getComputedStyle(document.querySelector('.tlabel')), c = getComputedStyle(document.querySelector('.clip .cd')); return [s.fontSize, c.fontSize, document.getElementById('ruler').offsetHeight, document.querySelector('.rulerHead').offsetHeight]; })()"); check("글자 크기와 눈금자 높이", st[:2] == ["12.5px", "11.5px"] and st[2] == st[3], st); shot("0_ruler")
    pps = ev("__nfcState.pps"); ev("__nfcTest.S().pps = 700"); page.mouse.move(800, 760); page.keyboard.press("Control+="); wait(500); a = lab(); check("크게 확대하면 프레임까지", any(re.fullmatch(r"\d+:\d\d:\d\d", x) for x in a), a[:4]); shot("0_zoom")
    ev(f"__nfcTest.S().pps = {pps}"); page.keyboard.press("Control+-"); wait(300)
    c = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")[1]["id"]
    def menu():
        x = ck(f'.clip[data-cid="{c}"]'); x.scroll_into_view_if_needed(); x.click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200)
    def make(n):
        ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector(".hfC", timeout=60000); wait(300); ck("#mBtns .primary").click(); page.wait_for_function(f"__nfcState.order.v.takes.filter(t => t.st === 'done').length === {n}", timeout=90000); idle(); wait(900)
    # 지금 컷의 아쉬운 점 + 원래 프롬프트
    menu(); c0 = od()["ai"]["usd"]; check("이유 일곱 가지", ck("[data-nowwhy]").count() == 7); page.click('[data-nowwhy="act"]'); idle(); wait(300); c1 = od()["ai"]["usd"]; ck("#odOld").fill("THE SHOT\nHe lowers his right hand.\nThe camera is still."); wait(1300); page.click('[data-odstep="2"]'); wait(500); c2 = od()["ai"]["usd"]
    page.click('[data-odstep="1"]'); wait(300); shot("1_now"); page.click('[data-odstep="2"]'); wait(300)
    check("원래 프롬프트가 있을 때만 견주는 비용이 더해짐", c0 == c1 < num(ck("#odAi").inner_text()) + .001 and num(ck("#odAi").inner_text()) > c1, (c0, c1, ck("#odAi").inner_text()))
    page.click("#odAi"); idle(); wait(700); v = od(); check("지금 컷과 견준 결과가 보임", v["mend"] and v["mend"]["take"] == "now" and "지금 컷과 견주어" in ck(".odFd.odFx").inner_text(), ck(".odFd.odFx").inner_text().replace("\n", " ")); shot("2_nowfound"); check("한 번 생긴 일은 후보가 아님", not od()["cands"])
    # 새 영상 → 아쉬운 점 → 그 부분만 고치기
    make(1); shot("3_take"); src = od()["text"]; page.click("[data-tkwhy]:not(.x)"); wait(400); check("고르기 전에는 고쳐 쓰기가 잠기고 빼기는 됨", ck("#whFix").is_disabled() and ck("#whDrop").inner_text() == "그냥 빼기")
    page.click('[data-why="act"]'); wait(200); ck("#whNote").fill("손이 끝까지 내려가지 않음"); wait(200); check("비용이 먼저 보임", "$" in ck("#whFix").inner_text() and ck("#whFix").is_enabled() and ck("#whDrop").inner_text() == "이유를 남기고 빼기", ck("#whFix").inner_text()); shot("4_why")
    page.click("#whFix"); wait(400); shot("4b_busy"); idle(); wait(700); v = od(); a, z = src.splitlines(), v["text"].splitlines()
    check("그 문장만 바뀌고 ②로 돌아옴", len(a) == len(z) and sum(x != y for x, y in zip(a, z)) == 1 and ck("#odText").is_visible() and "이 부분만 고쳤습니다" in ck(".odFd.odFx").inner_text(), [y for x, y in zip(a, z) if x != y]); shot("5_mended"); check("참고한 것이 남음", bool(v["refs"]["els"]))
    page.click("#odBack"); idle(); wait(300); check("이전 글로 되돌릴 수 있음", od()["text"] == src); page.click("#odBack"); idle(); wait(300); check("다시 오면 고친 글", od()["text"] == v["text"] and od()["mend"]); check("지금 컷과 새 영상에서 두 번 되풀이된 일은 후보로", od()["cands"] == 1 and "교훈 후보 1" in ck("#odDic").inner_text(), ck("#odDic").inner_text())
    # 같은 일이 세 번째
    make(2); page.click("[data-tkwhy]:not(.x) >> nth=1"); wait(300); page.click('[data-why="act"]'); wait(200); page.click("#whFix"); idle(); wait(700); check("같은 일은 후보 하나로 합쳐짐", od()["cands"] == 1 and ck("#odText").is_visible())
    # 글이 문제가 아닐 때
    page.click('[data-odstep="3"]'); wait(500); page.click("[data-tkwhy]:not(.x) >> nth=0"); wait(300); page.click('[data-why="act"]'); page.click('[data-why="color"]'); wait(200); ck("#whNote").fill(""); was = od()["text"]; page.click("#whFix"); idle(); wait(600)
    check("글이 맞으면 고치지 않고 알림", od()["text"] == was and "고칠 곳이 보이지 않습니다" in ck(".odW").inner_text() and "그래도 고쳐 쓰기" in ck("#whFix").inner_text(), ck(".odFd").first.inner_text().replace("\n", " ")); shot("6_luck")
    # 교훈 적기는 ③에도, 빼기
    page.click("#odLes"); wait(300); check("③에서도 그 자리에서 적기", ck(".odLs").is_visible()); shot("6b_lesson3"); page.click("#odLesNo"); wait(200); page.click("[data-tkwhy].x >> nth=0"); wait(300); check("전에 고른 이유가 남아 있음", ck("[data-why].on").count() == 1, ck("[data-why].on").count()); n = len(od()["takes"]); page.click("#whDrop"); idle(); wait(500); check("이유를 남기고 빼기", len(od()["takes"]) == n - 1 and ck(".odW").count() == 0)
    tr = [json.loads(x) for r, _, fs in os.walk(os.path.join(T, "data")) for f in fs if f == "tries.jsonl" for x in open(os.path.join(r, f), encoding="utf-8") if x.strip()]; check("기록에 이유가 남고 한 영상에 한 줄", len(tr) == 2 and all(x.get("why_not") for x in tr) and "drop" in [x["st"] for x in tr], [(x["st"], x.get("why_not")) for x in tr])
    # 후보 승인
    page.click('[data-odstep="2"]'); wait(300); page.click("#odDic"); page.wait_for_selector(".lsI.cand"); wait(300); check("후보와 근거", "3번 되풀이됨" in ck(".lsI.cand").inner_text(), ck(".lsI.cand").inner_text().replace("\n", " ")); shot("7_cand")
    page.click("[data-lsedit]"); wait(200); ck('[data-lsed="how"]').fill("2초에 손이 사라진다고 쓰기"); page.click("[data-lsyes]"); page.wait_for_function("!__nfcState.dic.busy"); wait(400); check("고쳐서 추가", ck(".lsI.cand").count() == 0 and "2초에 손이 사라진다고 쓰기" in ck(".lsI").inner_text(), ck(".lsI").inner_text().replace("\n", " "))
    # 정리해 둔 교훈
    page.click("#lsBring"); page.wait_for_function("!__nfcState.dic.busy"); wait(600); n = ck(".lsI.cand").count(); check("정리한 교훈을 후보로", n > 30, n); shot("8_bring"); page.click("[data-lsno] >> nth=0"); page.wait_for_function("!__nfcState.dic.busy"); wait(300); page.click("[data-lsyes] >> nth=0"); page.wait_for_function("!__nfcState.dic.busy"); wait(300); check("하나는 버리고 하나는 추가", ck(".lsI.cand").count() == n - 2 and ck(".lsI:not(.cand)").count() == 2)
    page.click('[data-lsall="1"]'); page.wait_for_function("!__nfcState.dic.busy", timeout=60000); wait(400); check("모두 추가", ck(".lsI.cand").count() == 0 and ck(".lsI").count() == n, ck(".lsI").count()); page.click("#lsBring"); page.wait_for_function("!__nfcState.dic.busy"); wait(400); check("다시 가져와도 겹치지 않음", ck(".lsI.cand").count() == 0)
    check("원본은 그대로", open(os.path.join(D, "실패사례", "교훈_모음.txt"), "rb").read() == old); shot("9_all"); page.keyboard.press("Escape"); wait(700); check("창으로 돌아옴", ck("#odText").is_visible() and bool(od()["text"])); page.click("#odAi"); idle(); wait(700); check("교훈이 많아도 쓰기가 됨", bool(od()["text"]))
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate(); web.shutdown()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

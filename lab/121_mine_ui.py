"""60-1 화면 시험: 생성 기록에서 원래 프롬프트 찾기(이름 · 파일 크기 · 화면) · 연결 전 · 직접 적은 글은 그대로 · 성공한 내 프롬프트 먼저 (가짜 AI와 가짜 CLI).
    python3 lab/121_mine_ui.py "컷1.mp4|컷2.mp4|컷3.mp4" 사전본문폴더 [pcenv 파이썬]"""
import functools, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8821; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_mine"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); D = os.path.join(T, "프롬프트사전"); fails = []
for d in (V, FAKE, D): os.makedirs(d)
shutil.copytree(sys.argv[2], os.path.join(D, "사전")); src = sys.argv[1].split("|")
ID = ["aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222", "cccccccc-3333-4333-8333-333333333333"]
files = [os.path.join(T, "01_다시 압축한 컷.mp4"), os.path.join(T, f"hf_20261231_142647_{ID[1]}.mp4"), os.path.join(T, "zz_이름을 바꾼 컷.mp4")]
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src[0], "-vf", "eq=contrast=1.08:saturation=1.1", "-c:v", "libx264", "-crf", "24", "-preset", "veryfast", "-c:a", "copy", files[0]], check=True)
for a, b in ((src[1], files[1]), (src[2], files[2])): shutil.copy(a, b)
for s, i in zip(src, ID): shutil.copy(s, os.path.join(V, i + ".mp4"))
heads = []


class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_HEAD(self): heads.append(self.path); super().do_HEAD()
    def do_GET(self):                                    # 진짜 저장소처럼 필요한 곳만 나눠 준다
        f = open(os.path.join(V, self.path.strip("/")), "rb").read(); r = self.headers.get("Range"); a, z = (r.split("=")[1].split("-") + [""])[:2] if r else ("0", ""); a = int(a or 0); z = min(int(z) if z else len(f) - 1, len(f) - 1)
        self.send_response(206 if r else 200); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(z - a + 1)); r and self.send_header("Content-Range", f"bytes {a}-{z}/{len(f)}"); self.end_headers()
        try: self.wfile.write(f[a:z + 1])
        except OSError: pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=web.serve_forever, daemon=True).start()
dur = lambda p: float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout)
TXT = ["THE SHOT\nHe lowers his right hand from the lectern slowly, and the camera stays locked on <<<image_1>>> .", "THE SHOT\nThe man on <<<video_1>>> raises his fist and holds it beside the microphone while the camera stays locked.", "THE SHOT\nThe soldier in the fur hat breathes out, his eyes fixed straight ahead, as snow falls past his face."]
json.dump([{"id": i, "status": "completed", "display_name": "Seedance 2.5", "created_at": 1798723847.5 + k * 60, "result_url": f"http://127.0.0.1:{web.server_port}/{i}.mp4", "params": {"prompt": t, "duration": round(dur(s))}} for k, (i, t, s) in enumerate(zip(ID, TXT, src))], open(os.path.join(FAKE, "hist.json"), "w", encoding="utf-8"), ensure_ascii=False)
mode = lambda m: open(os.path.join(FAKE, "mode.txt"), "w").write(m)
cli = lambda: [" ".join(x[:2]) for x in json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))["log"]]
GOOD = {"at": "2026-12-30 10:00", "id": "옛컷", "kind": "redo", "model": "Seedance 2.5", "method": "", "sec": 5, "res": "480p", "action": "주먹을 내리고 앞을 본다", "qa": [], "prompt": "SEEDANCE 2.5 · 480p\n\nREFERENCES\n@이미지 1 — the man.\n\nTHE SHOT\nBy 2.0 s his fist is gone below the lectern and only his still shoulders remain in the frame, the camera locked."}
os.makedirs(os.path.join(T, "data", "orders")); open(os.path.join(T, "data", "orders", "good.jsonl"), "w", encoding="utf-8").write(json.dumps(GOOD, ensure_ascii=False) + "\n")


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


mode("slowlist")
env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": src[1], "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": D, "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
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
    idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=90000); seek = lambda st: page.wait_for_function(f"(__nfcState.order.v.found || {{}}).st === '{st}'", timeout=90000); say = lambda: ck("#odSeek").inner_text().replace("\n", " ")
    ev("__nfcTest.api.dict_folder()"); wait(1500); ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 3)", timeout=120000); wait(1500); page.keyboard.press("Control+s"); wait(900)
    cs = [c["id"] for c in ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")]
    def menu(k):
        x = ck(f'.clip[data-cid="{cs[k]}"]'); x.scroll_into_view_if_needed(); x.click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order && !!document.getElementById('odOld')", timeout=30000)
    def close(): page.keyboard.press("Escape"); page.wait_for_function("!__nfcState.order"); wait(500)
    # 1. 이름에 작업 번호가 있는 컷: 열자마자
    menu(1); seek("hit"); wait(400); v = od(); check("이름의 번호로 바로 찾아 칸에 들어감", ck("#odOld").input_value() == TXT[1].replace("<<<video_1>>>", "@동영상 1") == v["prompt"], ck("#odOld").input_value()[:60]); check("무엇으로 찾았는지 보임", "작업 번호" in say() and "Seedance 2.5" in say(), say())
    check("목록은 부르지 않음, 크레딧 드는 명령도 없음", not any(x in ("generate list", "generate create", "generate cost") for x in cli()), cli()); ck("#odSeek").scroll_into_view_if_needed(); shot("1_id")
    # 2. 성공한 내 프롬프트가 먼저
    page.click('[data-odstep="2"]'); wait(500); page.click("#odAi"); page.wait_for_function("__nfcState.order.busy !== 'ai'", timeout=90000); idle(); wait(500)
    if ck("#odWrite").count() and ck("#odWrite").is_visible():
        for x in ck('[data-odfar="ok"]').all(): x.click(); idle(); wait(300)
        page.click("#odWrite"); idle(); wait(800)
    v = od(); m = v["refs"].get("mine") or []; check("성공한 내 프롬프트를 참고함", len(m) == 1 and m[0]["used"] and m[0]["root"] == "옛컷", m); t = ck("#mBody").inner_text(); check("참고한 것에서 사전보다 위에 보임", 0 < t.index("성공한 내 프롬프트") < t.index("사전에서 가져옴")); ck("text=성공한 내 프롬프트").first.scroll_into_view_if_needed(); shot("2_mine"); close()
    # 3. 이름을 바꾼 컷: 파일 크기로. 그사이 AI 단추는 잠김
    menu(2); wait(300); check("찾는 동안 알림", "찾는 중" in say(), say()); page.click('[data-odstep="2"]'); wait(200); check("찾는 동안 AI로 쓰기는 기다림", ck("#odAi").is_disabled() and "찾는 중" in ck("#odAi").inner_text(), ck("#odAi").inner_text()); shot("3_wait")
    seek("hit"); wait(500); check("끝나면 단추가 풀림", ck("#odAi").is_enabled() and "AI로 쓰기" in ck("#odAi").inner_text(), ck("#odAi").inner_text()); page.click('[data-odstep="1"]'); wait(300); check("파일 크기로 찾음, 잘리지 않은 전문", ck("#odOld").input_value() == TXT[2] and "파일 크기" in say() and heads, say()); ck("#odSeek").scroll_into_view_if_needed(); shot("3_bytes")
    ck("#odOld").fill(TXT[2] + " More."); wait(1300); check("직접 고치면 가져왔다는 말이 사라짐", od()["found"] is None and od()["prompt"].endswith("More.")); close(); n = len(cli()); menu(2); wait(900); check("적어 둔 글이 있으면 다시 찾지 않음", len(cli()) == n and od()["prompt"].endswith("More.")); close()
    # 4. 다시 압축한 컷: 못 찾음 → 화면으로
    menu(0); seek("miss"); wait(400); check("못 찾으면 붙여 넣을 수 있다고 알리고 화면 찾기를 권함", "3개에서 찾지 못" in say() and "화면으로 더 찾기" in say(), say()); ck("#odSeek").scroll_into_view_if_needed(); shot("4_miss"); page.click('[data-odseek="1"]'); seek("hit"); wait(400)
    check("화면이 같은 기록으로 찾음", ck("#odOld").input_value() == TXT[0].replace("<<<image_1>>>", "@이미지 1") and "화면이 같은" in say(), say()); shot("4_look"); ck("#odOld").fill(""); wait(1300)
    # 5. 한 번 찾은 것은 다시 묻지 않음
    close(); n = len(cli()); menu(0); seek("hit"); check("한 번 찾은 것은 기억함", len(cli()) == n and bool(od()["prompt"]))
    # 6. 연결되지 않음 → 연결 → 이어서 찾기
    close(); os.remove(os.path.join(T, "data", "orders", "found.json")); [os.remove(os.path.join(r, f)) for r, _, fs in os.walk(os.path.join(T, "data", "orders")) for f in fs if f not in ("good.jsonl", "takes.json")]; mode("login"); menu(1); seek("off"); wait(300); check("연결 전이면 연결을 권함", "연결하시면" in say(), say()); shot("5_off")
    page.click('[data-odseek="hf"]'); page.wait_for_selector('[data-hf="login"]', timeout=30000); shot("5_login"); page.click('[data-hf="login"]'); page.wait_for_selector(".hfOk", timeout=60000); wait(300); check("연결 뒤에는 '원래 프롬프트 찾기'", "원래 프롬프트 찾기" in ck("#mBtns").inner_text(), ck("#mBtns").inner_text().replace("\n", " ")); page.click("#mBtns .primary"); seek("hit"); wait(400); check("연결하고 이어서 찾음", ck("#odOld").input_value().startswith("THE SHOT"))
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate(); web.shutdown()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

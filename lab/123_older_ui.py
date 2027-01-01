"""60-3 화면 시험: 최근 100개 밖의 기록을 공식 연결로 찾기(업스케일이면 원본까지) · 생성을 막은 까닭이 창 안에 밝게 · 알림이 막 앞에 (가짜 CLI와 가짜 공식 연결).
    python3 lab/123_older_ui.py "컷1.mp4|컷2.mp4|컷3.mp4" 사전본문폴더 [pcenv 파이썬]"""
import functools, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8823; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_older"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); D = os.path.join(T, "프롬프트사전"); fails = []
for d in (V, FAKE, D): os.makedirs(d)
shutil.copytree(sys.argv[2], os.path.join(D, "사전")); src = sys.argv[1].split("|")
ID = ["aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222", "cccccccc-3333-4333-8333-333333333333"]
files = [os.path.join(T, "scene1_1080.mp4"), os.path.join(T, "scene2_1080.mp4"), os.path.join(T, "zz_이름을 바꾼 컷.mp4")]
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src[0], "-vf", "eq=contrast=1.08:saturation=1.1", "-c:v", "libx264", "-crf", "24", "-preset", "veryfast", "-c:a", "copy", files[0]], check=True)
for a, b in ((src[1], files[1]), (src[2], files[2])): shutil.copy(a, b)
for s, i in zip(src, ID): shutil.copy(s, os.path.join(V, i + ".mp4"))
heads = []


class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_HEAD(self): heads.append(self.path); super().do_HEAD()
    def do_GET(self):                                    # 진짜 저장소처럼 필요한 곳만 나눠 준다
        p = os.path.join(V, self.path.strip("/"))
        if not os.path.exists(p): return self.send_error(404)
        f = open(p, "rb").read(); r = self.headers.get("Range"); a, z = (r.split("=")[1].split("-") + [""])[:2] if r else ("0", ""); a = int(a or 0); z = min(int(z) if z else len(f) - 1, len(f) - 1)
        self.send_response(206 if r else 200); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(z - a + 1)); r and self.send_header("Content-Range", f"bytes {a}-{z}/{len(f)}"); self.end_headers()
        try: self.wfile.write(f[a:z + 1])
        except OSError: pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=web.serve_forever, daemon=True).start()
dur = lambda p: float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout)
TXT = """SPATIAL LAYOUT
<<<video_1>>> — the camera and the plan only, 100% as in this video.
<<<image_1>>> — the general's face only: unchanged.
<<<image_2>>> — the lectern, 100% as in this image.
<<<image_3>>> — the hall, 100% as in this image.

SHOT 1 (0–5s)
The general <<<image_1>>> stands at the lectern <<<image_2>>> in the hall <<<image_3>>> .
He lowers his right hand from the lectern slowly, and the camera stays locked as in <<<video_1>>> ."""
WEB = TXT.replace("<<<video_1>>>", "@동영상 1").replace("<<<image_", "@이미지 ").replace(">>>", "")
def pic(path, color, name): subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s=640x360", "-vf", "drawbox=x=220:y=60:w=200:h=240:color=white@0.7:t=fill", "-frames:v", "1", path], check=True); return path
for n, c in ((1, "0x8a5a3a"), (2, "0x3a5a8a")): pic(os.path.join(V, f"ref{n}.png"), c, n)
shutil.copy(src[2], os.path.join(V, "plan.mp4")); NEW = [pic(os.path.join(T, f"{n}.png"), c, n) for n, c in (("강당", "0x446644"), ("새 단상", "0x884466"), ("모자", "0x222266"), ("깃발", "0x662222"))]
u = lambda f: f"http://127.0.0.1:{web.server_port}/{f}"
MED = [{"type": "image", "data": {"id": "1" * 8, "url": u("ref1.png")}}, {"type": "image", "data": {"id": "2" * 8, "url": u("ref2.png")}}, {"type": "image", "data": {"id": "3" * 8, "url": u("gone.png")}}, {"type": "video", "data": {"id": "4" * 8, "url": u("plan.mp4")}}]
UP, NOV = "dddddddd-4444-4444-8444-444444444444", 1794840702.95
shutil.copy(files[0], os.path.join(V, UP + ".mp4")); os.utime(files[0], (NOV + 2.4e5, NOV + 2.4e5))
fill = [{"id": f"{k:08x}-5555-4555-8555-555555555555", "status": "completed", "display_name": "Seedance 2.5", "created_at": 1798723847.5 - k * 600, "result_url": u(f"none{k}.mp4"), "params": {"prompt": "x", "duration": 15}} for k in range(160)]
old = [{"id": UP, "status": "completed", "display_name": "Topaz", "created_at": NOV + 2e5, "result_url": u(UP + ".mp4"), "params": {"duration": round(dur(src[0])), "medias": [{"type": "video", "data": {"id": "9" * 8, "url": u(f"hf_20261116_145142_{ID[0]}.mp4")}}]}},
       {"id": ID[0], "status": "completed", "display_name": "Seedance 2.5", "created_at": NOV, "result_url": u(ID[0] + ".mp4"), "params": {"prompt": TXT, "duration": round(dur(src[0])), "medias": MED}}]
json.dump([dict(x, params=dict({"prompt": ""}, **x["params"])) for x in fill + old], open(os.path.join(FAKE, "hist.json"), "w", encoding="utf-8"), ensure_ascii=False)
sys.path.insert(0, HERE); from fake_hfmcp import Fake
mcp = Fake([{"id": x["id"], "url": x["result_url"], "at": x["created_at"]} for x in fill + old])
mode = lambda m: open(os.path.join(FAKE, "mode.txt"), "w").write(m)
cli = lambda: [" ".join(x[:2]) for x in json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))["log"]]


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": src[1], "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_DEV_REF": f"image={NEW[0]}+{NEW[2]}+{NEW[3]}", "NFC_HF_MCP": mcp.url, "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": D, "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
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
    def menu(k, one=True):
        wait(900); x = ck(f'.clip[data-cid="{cs[k]}"]'); x.scroll_into_view_if_needed(); x.click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order" + (" && !!document.getElementById('odOld')" if one else ""), timeout=30000)
    def close(): page.keyboard.press("Escape"); page.wait_for_function("!__nfcState.order"); wait(500)
    its = lambda: [(x["token"], x.get("tag") or x["id"], bool(x["off"]), bool(x["empty"])) for x in od()["items"]]; text = lambda: od()["text"]; top = lambda: ev("document.querySelector('#mBody .odScroll') && (document.querySelector('#mBody .odScroll').scrollTop = 0)")
    step = lambda n: (page.click(f'[data-odstep="{n}"]'), idle(), wait(400))
    row = lambda key: ck(f'[data-refkey="{key}"]')
    lit = lambda: ev("(() => { const b = document.getElementById('odBar'); if (!b || b.hidden) return ''; const r = b.getBoundingClientRect(), e = document.elementFromPoint(r.left + 60, r.top + r.height / 2); return b.contains(e) && r.bottom <= innerHeight ? b.innerText : ''; })()")
    # 1. 최근 100개에 없음 → 사실대로 알리고, 오래된 기록까지 찾기
    menu(0); seek("miss"); wait(400); check("최근 것에 없다고 알림", "최근 생성 기록 100개에는 없습니다" in say() and "끝까지" not in say() and "로그인" in say(), say()); ck("#odSeek").scroll_into_view_if_needed(); shot("1_miss")
    check("로그인 전에는 공식 연결을 부르지 않음", mcp.log == [], mcp.log)
    page.click('[data-odseek="dig"]'); wait(700); check("로그인을 기다린다고 알림", "브라우저에서 Higgsfield에 로그인" in say(), say()); shot("2_login")
    seek("hit"); page.wait_for_function("!['run'].includes(__nfcState.order.v.found.refs)", timeout=60000); wait(1200)
    check("업스케일한 컷에서 원본의 프롬프트를 찾음", ck("#odOld").input_value() == WEB, say()); check("레퍼런스도 들어옴", len([x for x in its() if x[1].startswith("원래") and not x[3]]) == 3, its()); shot("3_hit")
    n = mcp.log.count("tools/call:show_generations"); check("파일의 날짜부터 찾음", n == 1, mcp.log); L = json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))["log"]; check("업스케일 기록 다음에 원본을 엶", [x[2] for x in L if x[:2] == ["generate", "get"]][:2] == [UP, ID[0]], L[-4:])
    # 2. 빈 레퍼런스로 영상 생성 → ①의 그 칸으로, 창 안에 밝게
    step(2); page.click("#odSame"); idle(); wait(500); ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector("#odBar:not([hidden])", timeout=60000); wait(400)
    check("빈 레퍼런스: 창 안에 밝게", "비어 있는 레퍼런스" in lit() and ck(".odI.hit").count() == 1 and ev("__nfcState.order.step") == 1, lit()); shot("4_void")
    hall = [x["key"] for x in od()["items"] if x["empty"]][0]; ck(f'[data-refswap="{hall}"]').click(); idle(); wait(900); check("채우면 경고가 없어짐", lit() == "" and not ck("#odBar").is_visible())
    # 3. 뺀 레퍼런스를 말하는 문장 → ②의 그 문장을 골라 보여 줌
    lect = [x["key"] for x in od()["items"] if x["token"] == "@이미지 2"][0]; ck(f'[data-refoff="{lect}"]').click(); idle(); wait(600); step(2); ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector("#odBar:not([hidden])", timeout=60000); wait(500)
    sel = ev("(() => { const t = document.getElementById('odText'); return t.value.slice(t.selectionStart, t.selectionEnd); })()"); check("뺀 레퍼런스: 창 안에 밝게, 그 문장을 고름", "말하는 문장" in lit() and sel.startswith("[뺀 레퍼런스:") and sel.endswith("]"), (lit(), sel)); shot("5_gone")
    wait(11000); check("저절로 사라지지 않음", lit() != ""); ck("#odText").fill(text().replace(sel, "")); wait(1200); check("문장을 고치면 없어짐", not ck("#odBar").is_visible())
    # 4. 알림은 막보다 앞에
    step(1); page.click("#odAdd"); wait(300); page.click('[data-odtype="prop"]'); idle(); wait(700); z = ev("[getComputedStyle(document.getElementById('toasts')).zIndex, getComputedStyle(document.getElementById('modal')).zIndex].map(Number)"); r = ev("(() => { const t = [...document.querySelectorAll('.toast')].pop().getBoundingClientRect(), b = document.querySelector('#mBtns button').getBoundingClientRect(); return [t.right, b.left]; })()"); check("알림이 막 앞에, 단추를 가리지 않음", z[0] > z[1] and r[0] < r[1], (z, r)); shot("6_toast")
    close(); menu(0, False); wait(900); check("닫았다 열면 경고는 없음", not ck("#odBar").is_visible()); close()
    # 5. 로그인한 뒤의 다른 컷: 묻지 않고 전체를 견줌 · 로그아웃
    menu(1); page.wait_for_function("['miss', 'hit'].includes((__nfcState.order.v.found || {}).st)", timeout=90000); wait(600); check("전체를 견준 것은 전체라고 말함", "생성 기록 전체(" in say() and mcp.log.count("authorize") == 1, say()); close()
    b0 = ev("__nfcTest.api.hf_state()"); check("연결 창에 로그인 상태", b0["hf"].get("hist") is True, b0); check("로그아웃", ev("__nfcTest.api.hist_out()")["hist"] is False and mcp.log[-1] == "revoke", mcp.log[-2:])
    check("크레딧 드는 명령은 없음", "generate create" not in cli())
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate(); web.shutdown(); mcp.close()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

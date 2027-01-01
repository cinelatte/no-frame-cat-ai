"""60-2 화면 시험: 원래 레퍼런스 가져오기 · 빈칸 · 그대로 다시 뽑기 · 빼기·다시 넣기·교체·끌어다 놓기 · 바꿀 것만 고치기 · 낼 때 최종 목록만 (가짜 AI와 가짜 CLI).
    python3 lab/122_refs_ui.py "컷1.mp4|컷2.mp4|컷3.mp4" 사전본문폴더 [pcenv 파이썬]"""
import functools, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8822; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_refs"; os.makedirs(OUT, exist_ok=True); T = tempfile.mkdtemp(); V = os.path.join(T, "web"); FAKE = os.path.join(T, "fake"); D = os.path.join(T, "프롬프트사전"); fails = []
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
json.dump([{"id": i, "status": "completed", "display_name": "Seedance 2.5", "created_at": 1798723847.5 + k * 60, "result_url": u(i + ".mp4"), "params": {"prompt": TXT, "duration": round(dur(s)), **({"medias": MED} if k == 1 else {})}} for k, (i, s) in enumerate(zip(ID, src))], open(os.path.join(FAKE, "hist.json"), "w", encoding="utf-8"), ensure_ascii=False)
mode = lambda m: open(os.path.join(FAKE, "mode.txt"), "w").write(m)
cli = lambda: [" ".join(x[:2]) for x in json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))["log"]]


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


env = {**os.environ, "NFC_DEV_FILES": "|".join(files), "NFC_SEAM_AUTO": "0", "NFC_DEV_PLAY": "webm", "NFC_HF_CLI": PY + "|" + os.path.join(HERE, "fake_hf.py"), "NFC_FAKE_HF": FAKE, "NFC_FAKE_HF_VIDEO": src[1], "NFC_FAKE_HF_PORT": str(web.server_port),
       "NFC_DEV_REF": f"image={NEW[0]}+{NEW[2]}+{NEW[3]}", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": D, "no_proxy": "127.0.0.1", "NFC_DEV_SAVE": os.path.join(T, "영화.nfcp")}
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
    # 1. 원래 레퍼런스가 프롬프트의 번호대로 들어옴. 받지 못한 것은 빈칸
    menu(1); seek("hit"); page.wait_for_function("!['run'].includes(__nfcState.order.v.found.refs)", timeout=60000); wait(1200); v = od(); key = {x["tag"]: x["key"] for x in v["items"] if x.get("tag")}
    check("앞 컷과 이어지면 앞 컷 영상이 1번, 원래 동영상은 2번", its()[0][:2] == ("@동영상 1", "prev") and its()[-1][0] == "@동영상 2", its()); shot("1_cont"); page.click('[data-od="before"][data-v="shot"]'); idle(); wait(900); v = od()
    check("원래 레퍼런스가 번호대로", [(a, d) for a, b, c, d in its() if not c] == [("@이미지 1", False), ("@이미지 2", False), ("@이미지 3", True), ("@동영상 1", False)], its())
    check("지금 컷의 첫 화면은 빼 둠", [b for a, b, c, d in its() if c] == ["first"] or [b for a, b, c, d in its() if c] == ["시작 화면"], its()); check("받지 못한 것 안내", "빈칸" in say(), say()); check("그림이 보임", ck(".odI:not(.gone) .ofi img").count() == 3, ck(".odI:not(.gone) .ofi img").count()); top(); wait(300); shot("1_refs")
    hall = [x["key"] for x in v["items"] if x["empty"]][0]; ck(f'[data-refswap="{hall}"]').click(); idle(); wait(900); check("빈칸에 파일을 넣음", not any(x[3] for x in its()) and "강당" in ck("#mBody").inner_text(), its())
    # 2. 무엇을 고칠지 알려 주지 않음 → 먼저 묻기 → 그대로 다시 뽑기
    check("안내 문구", "원래 프롬프트대로 안 나온 것을 고르세요." in ck("#mBody").inner_text() and "무엇을 고칠지 둘 중 하나는" in ck("#mBody").inner_text() and "화면으로 더 찾기" not in ck("#mBody").inner_text())
    step(2); page.click("#odAi"); wait(500); check("쓰지 않고 먼저 물음", ck("#odAskBox").count() == 1 and not text() and od()["how"] == "", od()["how"]); shot("2_ask")
    page.click("#odAskBox [data-odsame]"); idle(); wait(600); check("원래 프롬프트와 글자까지 같음", text() == WEB and ck("#odAskBox").count() == 0, text()[:80]); check("검사에 걸리는 것 없음", not [c for c in od()["checks"] if c["lv"] == "bad"] if "checks" in od() else True); shot("3_same")
    # 3. 빼기: 뒤 번호가 당겨지고, 뺀 것을 말하던 문장이 표시됨 → 다시 넣으면 처음과 같음
    step(1); lect = [x["key"] for x in od()["items"] if x["token"] == "@이미지 2"][0]; ck(f'[data-refoff="{lect}"]').click(); idle(); wait(700); t = text()
    check("빼면 번호가 당겨짐", "in the hall @이미지 2 ." in t and "[뺀 레퍼런스:" in t and "@이미지 3" not in t, t[-220:]); check("흐리게 남아 다시 넣을 수 있음", ck(f'[data-refon="{lect}"]').count() == 1); top(); wait(300); shot("4_off"); step(2); wait(400); check("뺀 것을 말하는 문장 표시", "뺀 레퍼런스" in ck("#odCheck").inner_text(), ck("#odCheck").inner_text()[:160].replace("\n", " ")); ck("#odCheck").scroll_into_view_if_needed(); shot("4_check"); r = ev("__nfcTest.api.hf_quote()"); check("어긋난 글은 올리기 전에 막음", "말하는 문장" in str(r.get("error")) and not any(x[0] == "upload" for x in json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))["log"]), r.get("error"))
    step(1); ck(f'[data-refon="{lect}"]').click(); idle(); wait(600); check("다시 넣으면 처음과 같음", text() == WEB, text())
    # 4. 끌어다 놓기: 칸 위면 교체, 빈 곳이면 추가 · 여러 개 고르기
    ev("([k, p]) => { __nfcState.order.dropKey = k; return __nfcTest.odFiles([p]); }", [lect, NEW[1]]); idle(); wait(700); check("칸 위에 놓으면 교체, 번호는 그대로", text() == WEB and "새 단상" in ck("#mBody").inner_text() and len(its()) == 5, its())
    page.click("#odAdd"); wait(300); page.click('[data-odtype="prop"]'); idle(); wait(900); n = [x for x in its() if not x[2]]; check("여러 개를 한꺼번에 추가, 이미 있는 것은 알려 주고 건너뜀", len(n) == 6 and "@이미지 5" in text() and "이미" in ck(".toast").last.inner_text(), ck(".toast").last.inner_text()); top(); wait(300); shot("5_add"); ck("#odAdd").scroll_into_view_if_needed(); wait(300); shot("5b_add"); w = ev("[...document.querySelectorAll('.odI')].every(c => [...c.querySelectorAll('button, .t')].every(b => b.getBoundingClientRect().right <= c.getBoundingClientRect().right + 1))"); check("단추가 칸 밖으로 나가지 않음", w)
    for k in (5, 4): x = [x["key"] for x in od()["items"] if x["token"] == f"@이미지 {k}"][0]; ck(f'[data-refoff="{x}"]').click(); idle(); wait(500)
    # 5. 바꿀 것만 고치기
    ck(f'[data-refoff="{[x["key"] for x in od()["items"] if x["token"] == "@이미지 2"][0]}"]').click(); idle(); wait(500); ck("#odAct").fill("손이 단상 아래로 사라진다"); wait(900); step(2); page.click("#odAi"); page.wait_for_function("__nfcState.order.busy !== 'ai'", timeout=90000); idle(); wait(700)
    if ck("#odWrite").count() and ck("#odWrite").is_visible(): page.click("#odWrite"); idle(); wait(800)
    t = text(); check("바꿀 문장만 바뀜", "By 2.0 s his right hand is gone" in t and "[뺀" not in t and "@동영상 1 — the camera and the plan only, 100% as in this video." in t and not t.startswith("SEEDANCE"), t); check("무엇을 고쳤는지 보임", "이 부분만 고쳤습니다" in ck("#mBody").inner_text()); top(); page.click("#mdMore"); wait(400); shot("6_edit")
    check("고친 글에 걸리는 것 없음", not ck("#odCheck .bad").count(), ck("#odCheck").inner_text()[:200].replace("\n", " "))
    # 6. 견적: 최종 목록만 올라감
    ck("#mBtns button", has_text="영상 생성…").click(); page.wait_for_selector(".hfC", timeout=60000); wait(400); S = json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8")); up = sorted(S["up"].values()); cost = [x for x in S["log"] if x[:2] == ["generate", "cost"]][-1]; shot("7_cost")
    check("뺀 것은 올라가지 않음", len(up) == 3 and not any("단상" in x or "모자" in x for x in up), up); p0 = cost[cost.index("--prompt") + 1]; check("보낼 때는 <<< >>> 번호", "<<<image_2>>>" in p0 and "@이미지" not in p0 and "<<<image_3>>>" not in p0 and cost.count("--image-references") + cost.count("--image_references") == 2, [x[:40] for x in cost])
    check("크레딧 드는 명령은 없음", "generate create" not in cli())
    close(); menu(1, False); wait(900); check("닫았다 열어도 그대로", text() == t and sum(x[2] for x in its()) == 2, its()); close()
    # 7. 기록에 첨부가 없으면 프롬프트에서 빈칸, 같은 프롬프트에 넣었던 파일은 기억
    menu(2); seek("hit"); wait(1500); v = its(); check("같은 프롬프트의 다른 컷: 넣었던 파일을 기억", ("강당" in ck("#mBody").inner_text()) and len([x for x in v if not x[2] and not x[3]]) == 4, v); top(); wait(300); shot("8_memo")
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate(); web.shutdown()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

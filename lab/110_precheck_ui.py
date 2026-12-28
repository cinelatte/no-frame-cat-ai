"""만들기 전 확인 화면 시험 (중간본 56, 가짜 AI). 말하는 도중에 맞닿은 두 컷이어야 한다 (장군 scene9 cut3 → cut4).
    python3 lab/110_precheck_ui.py "앞 컷.mp4|뒤 컷.mp4" [pcenv 파이썬] 시트.png"""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8811
FILES, PY, SHEET = sys.argv[1], sys.argv[2], sys.argv[3]
OUT = "/tmp/nfc_ui_pre"; os.makedirs(OUT, exist_ok=True); fails = []; DATA = tempfile.mkdtemp()
SCAN = {"start": [], "end": [], "issues": [
    {"kind": "prop", "say": "앞 컷의 마이크는 길쭉하고 뒤 컷의 마이크는 둥급니다.", "bad": "움직이는 동안 마이크 모양이 변할 수 있습니다.",
     "fixes": [{"label": "화면 밖으로 내보내기", "do": "길쭉한 마이크가 먼저 화면 오른쪽 밖으로 나가고, 둥근 마이크는 아래에서 연단과 함께 들어옵니다.", "en": "The long ribbed microphone leaves past the right edge of the frame first. The round microphone enters from the bottom of the frame together with the lectern."},
               {"label": "얼굴로 다가가 가리기", "do": "카메라가 얼굴 가까이 다가가 마이크가 화면에 보이지 않습니다.", "en": "The framing tightens on his face."}]},
    {"kind": "angle", "say": "앞 컷은 비스듬한 얼굴이고 뒤 컷은 연단까지 보이는 정면입니다.", "bad": "4초 안에 급하게 돌면 얼굴이 흔들릴 수 있습니다.",
     "fixes": [{"label": "처음부터 고르게 돌기", "do": "카메라가 첫 순간부터 같은 빠르기로 정면까지 돌며 물러납니다.", "en": "The camera starts to arc at once and keeps one even speed until it faces him."}]}]}
READ = {"problems": [{"hit": "He finishes his phrase", "why": "대사가 없는데 말을 마친다고 썼습니다.", "fix": "처음부터 입을 다문다고 쓴다."}]}


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok: fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_SCAN": json.dumps(SCAN, ensure_ascii=False), "NFC_DEV_READ": json.dumps(READ, ensure_ascii=False),
                       "NFC_DEV_REF": f"image={SHEET}", "NFC_DEV_EXPORT": DATA}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try: urllib.request.urlopen(URL, timeout=1); break
    except OSError: time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []; page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck = page.locator; wait = lambda ms=600: page.wait_for_timeout(ms); ev = page.evaluate; snap = lambda n: page.screenshot(path=f"{OUT}/{n}.png")
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 2)", timeout=120000); wait(1500)
    od = lambda: ev("__nfcState.order && __nfcState.order.v"); idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=60000)
    ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    clips = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")
    def menu():
        ck(f'.clip[data-cid="{clips[0]["id"]}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("연결 컷 생성… (다음 컷과의 사이)").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1500)
    menu(); v = od(); check("대사가 있는 자리는 처음부터 '사이에 끼우기'", v["room"] == "add" and ck('.odRm button.on').get_attribute("data-v") == "add" and "먼저 골라 두었습니다" in ck("#mBody").inner_text()); page.wait_for_selector(".odI img", timeout=20000); wait(1500); snap("1_room")
    page.click('[data-od="room"][data-v="keep"]'); idle(); wait(); check("길이 유지로 바꾸면 잘림을 알림", ck("#odPre .odX.bad").count() == 1 and "대사나 큰 소리" in ck("#odPre").inner_text()); wait(1500); snap("2_talk")
    page.click('[data-odstep="2"]'); wait(); page.click("#odAi"); wait(400); check("정하지 않으면 쓰지 않고 까닭을 말함", not od()["text"] and ck(".toast").count() >= 1); snap("3_stop")
    page.click('[data-act="room"]'); idle(); wait(); check("단추 하나로 '사이에 끼우기'", od()["room"] == "add" and ck("#odPre .odX").count() == 0)
    page.click('[data-odstep="1"]'); wait(200); page.click("#odAdd"); page.click('[data-odtype="sheet"]'); idle(); wait(300); check("시트의 칸이 채워져 있음", ck('[data-odadd="0"][data-k="take"]').input_value().startswith("얼굴과"))
    ck('[data-odadd="0"][data-k="take"]').fill(""); wait(900); check("비우면 정해진 글이 흐리게 보임", ck('[data-odadd="0"][data-k="take"]').get_attribute("placeholder").startswith("얼굴과")); wait(1000); snap("4_sheet")
    page.click('[data-odstep="2"]'); wait(); page.click("#odAi"); wait(120); check("견주는 동안 표시", "견주는 중" in ck("#odAi").inner_text(), ck("#odAi").inner_text()); idle(); wait(2500); v = od()
    check("찾은 것에서 멈춤", len(v["scan"]) == 2 and not v["text"] and ck(".odXs .odX").count() == 2 and ck(".odX2 img").count() == 2 and ck(".odX .a .on").count() == 2); snap("5_scan")
    page.click('[data-odfix="1"][data-k="own"]'); idle(); wait(300); ck('[data-odown="1"]').fill("카메라가 2초 동안 멈췄다가 정면으로 돈다"); wait(900); page.click('[data-odfix="0"][data-k="1"]'); idle(); wait(300); v = od()
    check("고르기와 직접 적기가 저장됨", v["scan"][0]["pick"] == 1 and v["scan"][1]["pick"] == "own" and v["scan"][1]["own"].startswith("카메라가 2초")); page.click('[data-odfix="0"][data-k="0"]'); idle(); wait(500); snap("6_own")
    page.click("#odWrite"); seen = set()
    for _ in range(40):
        if ck("#odSay").count(): seen.add(ck("#odSay").inner_text())
        wait(60)
    idle(); wait(); v = od(); check("쓰기 → 다시 읽기 → 고치기를 보여 줌", len(seen) >= 3, seen)
    check("다 쓴 뒤 검사에 결과", v["text"] and any("다시 읽고 1곳" in c["t"] for c in v["check"]) and not [c for c in v["check"] if c["lv"] == "bad"], [c["t"] for c in v["check"] if c["lv"] == "bad"]); check("다 쓰면 접히고 프롬프트가 바로 보임", ck(".odXd").count() == 1 and ck(".odXs").count() == 0 and ck("#odText").bounding_box()["y"] < 520); snap("7_written")
    page.click("#odRescan"); wait(300); page.click('[data-odfix="0"][data-k="-1"]'); idle(); wait(300); check("바꾸면 다시 쓰라고 알리고 단추가 있음", ck("[data-odagain]").count() == 1); ck("[data-odagain]").scroll_into_view_if_needed(); wait(200); snap("8_again")
    page.click("[data-odagain]"); idle(); wait(); check("한 번에 다시 씀", ck("[data-odagain]").count() == 0)
    page.keyboard.press("Escape"); wait(600); menu(); v = od(); check("다시 열어도 그대로", len(v["scan"]) == 2 and v["scan"][1]["pick"] == "own")
    ev("__nfcTest.api.order_set({})")
    ck("#mBtns button.primary").click(); wait(1500); snap("9_hf"); check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

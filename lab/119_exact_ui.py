"""59-2 화면 시험: 무리한 두 화면 카드 · 되는 방법만 · 꼭 찾을 말 한 줄 · 맞는 주의만 · 고친 뒤에도 참고한 것 · 교훈 (가짜 AI). 서버는 스스로 띄운다.
    python3 lab/119_exact_ui.py "앞 컷.mp4|다시 만들 컷.mp4|뒤 컷.mp4" 사전폴더(프롬프트사전처럼 안에 '사전'이 있는 곳) [pcenv 파이썬]"""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8819; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_exact"; os.makedirs(OUT, exist_ok=True); DATA = tempfile.mkdtemp(); fails = []
SCAN = {"start": [], "end": [], "apart": {"yes": True, "why": "얼굴이 가득한 화면에서 하늘 높이 내려다본 화면까지 거리가 너무 멉니다.", "sec": 10}, "issues": [
    {"kind": "costume", "say": "시작 화면의 옷은 갈색인데 끝 화면은 주황색에 가깝습니다.", "bad": "카메라가 멀어지는 동안 옷 색이 변할 수 있습니다.", "fixes": [
        {"label": "끝 화면 옷 색 맞추기", "do": "끝 화면 속 두 사람의 옷을 시작 화면과 같은 차분한 갈색으로 고친 뒤 영상을 만듭니다.", "en": "x"},
        {"label": "안개를 지나며 바뀌기", "do": "짙은 안개를 지나는 동안 색이 가려집니다.", "en": "Thick mist hides the coats while the camera rises."}]},
    {"kind": "angle", "say": "끝 화면은 아주 높은 곳에서 내려다봅니다.", "bad": "중간이 뭉개질 수 있습니다.", "fixes": [{"label": "끝 화면 없이 얼굴만", "do": "얼굴에 머뭅니다.", "en": "x"}]}]}


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": sys.argv[1], "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": sys.argv[2], "NFC_DEV_SCAN": json.dumps(SCAN, ensure_ascii=False),
                       "NFC_DEV_LINE": " The lake is frozen and faint snow falls.", "NFC_DEV_READ": '{"problems": [], "keep": []}', "NFC_DEV_EXPORT": DATA}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try:
        urllib.request.urlopen(URL, timeout=1); break
    except OSError:
        time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e))); page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck, ev, wait = page.locator, page.evaluate, lambda ms=600: page.wait_for_timeout(ms); od = lambda: ev("__nfcState.order && __nfcState.order.v"); idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=90000)
    ev("__nfcTest.api.dict_folder()"); wait(1500); ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    page.keyboard.press("Control+i"); page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === 3)", timeout=120000); wait(1500)
    c = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")[1]["id"]
    ck(f'.clip[data-cid="{c}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200)
    page.click('[data-od="before"][data-v="shot"]'); idle(); page.click('[data-od="after"][data-v="cont"]'); idle(); wait(); page.get_by_text("다음: 프롬프트").click(); wait()
    w, t = ck("#odMust").bounding_box(), ck("#odText").bounding_box(); check("꼭 찾을 말: 프롬프트 칸과 같은 폭의 한 줄", abs(w["width"] - t["width"]) < 3 and w["height"] >= 36, (w["width"], w["height"], t["width"])); page.screenshot(path=OUT + "/1_must.png")
    page.click("#odAi"); idle(); wait(900); v = od(); check("무리라고 알리고 멈춤", v["apart"] and v["apart"]["sec"] == 10 and not v["text"] and ck('[data-odfar]').count() == 3, v["apart"]); page.screenshot(path=OUT + "/2_apart.png")
    check("할 수 없는 방법은 단추로 나오지 않음", ck("[data-odfix]").count() == 5 and "고친 뒤" not in ck("#mBody").inner_text() and "얼굴만" not in ck("#mBody").inner_text(), ck("[data-odfix]").all_inner_texts()); check("그림 이름: 지금 컷의 처음", "지금 컷의 처음" in ck(".odX2").inner_text())
    page.click('[data-odfar="10"]'); idle(); wait(300); v = od(); check("길이 단추: 정말 10초가 되고 카드가 사라짐", v["sec"] == 10 and not v["apart"]); ev("__nfcTest.api.order_set({sec: 6}).then(r => { __nfcState.order.v = r.order; })"); wait(400); page.click('[data-odstep="1"]'); wait(200); page.click('[data-odstep="2"]'); wait(300)
    page.click('[data-odfar="ok"]'); idle(); wait(300); check("그대로 만들기: 접힘", od()["apart"]["ok"] and ck('[data-odfar="undo"]').count() == 1); page.click('[data-odfar="undo"]'); idle(); wait(300)
    page.click('[data-odfar="shot"]'); idle(); wait(300); v = od(); check("끝 화면 단추: 정말 첨부에서 빠짐", v["after"] == "shot" and [x["id"] for x in v["items"]] == ["first"] and not v["apart"] and not v["scan"], [x["title"] for x in v["items"]]); page.screenshot(path=OUT + "/3_shot.png")
    # 쓰기: 상관없는 주의는 접고, 찾아본 것은 나누어
    ck("#odMust").fill("이마의 피, carousel"); wait(1000); page.click("#odAi"); idle(); wait(900); v = od(); ch = v["check"]; fold = [x for x in ch if "접어" in x["t"]]
    check("상관없는 주의는 한 줄로 접힘", fold and "frozen" in fold[0]["hit"] and not [x for x in ch if x["lv"] == "warn" and x["hit"] in ("frozen", "faint")], [(x["lv"], x["t"][:30], x["hit"]) for x in ch])
    txt = ck("#mBody").inner_text(); check("직접 적은 말과 AI가 찾은 것이 나뉨", "직접 적으신 말로 찾음" in txt and "AI가 이 컷에 필요하다고 보고 찾음" in txt and "개 읽음" in txt); ck(".odRf").last.scroll_into_view_if_needed(); wait(300); page.screenshot(path=OUT + "/4_refs.png")
    ck("#odText").fill(v["text"] + "\nHe breathes."); wait(1200); page.click('[data-odstep="1"]'); wait(300); page.click('[data-odstep="2"]'); wait(500); check("직접 고쳐도 참고한 것이 남음", od()["how"] == "hand" and "사전에서 가져옴" in ck("#mBody").inner_text() and "AI가 쓸 때 참고한 것입니다" in ck("#mBody").inner_text())
    # 교훈
    page.click("#odLes"); page.wait_for_selector("#lsWord"); wait(400); check("교훈 적기: 컷 이름이 채워짐", ck("#lsSrc").input_value() == v["name"], ck("#lsSrc").input_value())
    ck("#lsWord").fill("frozen lake"); ck("#lsWhat").fill("호수가 아니라 사람이 굳음"); ck("#lsHow").fill("the ice under them is solid"); page.screenshot(path=OUT + "/5_lesson.png"); page.click("#lsAdd"); page.wait_for_function("!__nfcState.dic.busy"); wait(500)
    check("더한 교훈이 보임", "frozen lake" in ck(".lsI").inner_text(), ck(".lsI").inner_text().replace("\n", " ")); at = ev("__nfcState.dic.v.lesson_at"); check("사전 원본이 아니라 옆의 파일에", os.path.basename(at) == "NFC_교훈.txt" and os.path.dirname(at) == os.path.abspath(sys.argv[2]) and "frozen lake" in open(at, encoding="utf-8-sig").read(), at); page.screenshot(path=OUT + "/6_lesson.png")
    page.click("#lsOpen"); wait(200); page.click('[data-lsgood="1"]'); wait(200); ck("#lsWord").fill("입 다문 얼굴"); ck("#lsWhat").fill("잘 나옴"); page.click("#lsAdd"); page.wait_for_function("!__nfcState.dic.busy"); wait(400); check("잘 된 것도 더함", ck(".lsI").count() == 2 and "잘 됨" in ck(".lsI").nth(1).inner_text())
    page.keyboard.press("Escape"); wait(700); ck("#odText").fill(od()["text"].replace("The lake is frozen", "They stand on a frozen lake")); wait(1200); check("교훈이 검사에 쓰임", any("내 교훈" in x["t"] and x["hit"] == "frozen lake" for x in od()["check"]), [x["t"][:40] for x in od()["check"] if x["lv"] == "warn"])
    page.click("#odDic"); page.wait_for_selector("[data-lsdrop]"); page.click("[data-lsdrop] >> nth=0"); page.wait_for_function("!__nfcState.dic.busy"); wait(400); check("교훈 지우기", ck(".lsI").count() == 1); page.keyboard.press("Escape"); wait(500)
    check("화면 오류 없음", not errors, errors); b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

"""프롬프트 사전 창과 연결 컷 2단계의 '참고한 것' 화면 시험 (중간본 59, 가짜 AI). 서버는 스스로 띄운다.
    python3 lab/117_dict_ui.py "앞 컷.mp4|다시 만들 컷.mp4|뒤 컷.mp4" 사전폴더 [pcenv 파이썬]"""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8817
FILES, DICT = sys.argv[1], sys.argv[2]; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_dict"; os.makedirs(OUT, exist_ok=True); fails = []; DATA = tempfile.mkdtemp(); PACK = os.path.join(DATA, "시험팩.nfcdict")


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_DICT": DICT, "NFC_DEV_PACK": PACK, "NFC_DEV_EXPORT": DATA},
                       stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try:
        urllib.request.urlopen(URL, timeout=1); break
    except OSError:
        time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); cx = b.new_context(viewport={"width": 1600, "height": 900}, permissions=["clipboard-read", "clipboard-write"]); page = cx.new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck = page.locator; wait = lambda ms=600: page.wait_for_timeout(ms); ev = page.evaluate; dic = lambda: ev("__nfcState.dic && __nfcState.dic.v")
    free = lambda: page.wait_for_function("__nfcState.dic && __nfcState.dic.v && !__nfcState.dic.busy", timeout=60000)
    # 사전 창
    page.get_by_text("파일", exact=True).first.click(); wait(300); page.get_by_text("프롬프트 사전…").click(); free(); wait(300)
    v = dic(); check("처음: 폴더를 고르지 않음을 알림", v["owner"] and v["src"] == "folder" and "고르지 않" in v["why"] and ck("#dicMake").is_disabled(), v["why"]); page.screenshot(path=OUT + "/1_first.png")
    page.click("#dicFolder"); free(); wait(500); v = dic(); n = v["count"]; check("폴더를 고르면 항목 수가 보임", n > 1000 and f"{n:,}" in ck("#mBody").inner_text(), n); page.screenshot(path=OUT + "/2_folder.png")
    ck("#dicVer").fill("시험 1판"); r = ev(f"__nfcTest.api.dict_view()"); check("열쇠는 처음엔 없음", not r["dict"]["key"])
    os.environ["x"] = "1"; page.click("#dicMake"); free(); wait(500); made = [f for f in os.listdir(DATA) if f.endswith(".nfcdict")]; check("팩을 만들고 크기를 알림", len(made) == 1 and "사전 팩을 만들었습니다" in ck("body").inner_text(), made); page.screenshot(path=OUT + "/3_made.png")
    if made and made[0] != "시험팩.nfcdict":
        os.rename(os.path.join(DATA, made[0]), PACK)
    page.click('[data-dicsrc="pack"]'); free(); wait(300); check("팩으로 바꾸면 넣은 팩이 없다고 알림", "팩이 없습니다" in dic()["why"], dic()["why"])
    page.click("#dicPack"); free(); wait(300); v = dic(); check("팩을 넣으면 같은 항목 수", v["count"] == n and v["version"] == "시험 1판" and not v["why"], (v["count"], v["version"])); page.screenshot(path=OUT + "/4_pack.png")
    page.click("#dicSw"); free(); wait(200); check("끄기", not dic()["on"]); page.click("#dicSw"); free(); wait(200)
    page.click('[data-dicsrc="folder"]'); free(); wait(300); check("폴더로 돌아옴", dic()["src"] == "folder" and dic()["count"] == n); page.keyboard.press("Escape"); wait(400); check("Esc로 닫힘", ck("#modal").is_hidden() and dic() is None)
    # 팩을 끌어다 놓기
    k = len(FILES.split("|")); page.keyboard.press("Control+i"); page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === {k})", timeout=120000); wait(1500)
    clips = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips"); od = lambda: ev("__nfcState.order && __nfcState.order.v"); idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=90000)
    ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300); ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    ck(f'.clip[data-cid="{clips[1]["id"]}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200); ck("#odAct").count() and not ck("#odAct").input_value() and (ck("#odAct").fill("주먹을 내린다"), wait(900))
    ck("#odAct").fill("장군이 주먹을 내린다"); wait(900); page.get_by_text("다음: 프롬프트").click(); wait()
    c1 = ck("#odAi").inner_text(); page.click("#odDicSw"); idle(); wait(300); c0 = ck("#odAi").inner_text(); num = lambda s: float(s.split("$")[1].split()[0].strip(")·,")); check("사전을 끄면 예상 비용이 줄어듦", num(c0) < num(c1), (c1, c0))
    page.click("#odAi"); idle(); wait(); v = od(); check("사전 없이도 씀: 까닭과 워크숍 자료가 보임", v["refs"]["ready"] and not v["refs"]["items"] and v["refs"]["topics"] and "사전 없이 썼습니다" in ck("#mBody").inner_text(), v["refs"]["topics"]); page.screenshot(path=OUT + "/5_without.png")
    page.click("#odDicSw"); idle(); wait(300); page.click("#odAi"); wait(500); say = ck("#odAi").inner_text(); idle(); wait(); v = od(); r = v["refs"]
    check("사전에서 찾아 씀: 쓴 것과 뺀 것이 나뉨", r["by"] == "ai" and len([x for x in r["items"] if x["used"]]) == 1 and len([x for x in r["items"] if not x["used"]]) == 1 and r["els"][0]["n"] > 5, (say, r["items"], r["els"][0]["n"]))
    check("새로 정한 것·맡긴 것이 보임", r["fresh"] == ["손끝의 떨림"] and r["leave"] == ["표정"] and "모델에 맡김" in ck("#mBody").inner_text()); page.screenshot(path=OUT + "/6_with.png")
    ck(".odRf").last.scroll_into_view_if_needed(); wait(300); page.screenshot(path=OUT + "/6b_with.png")
    c2 = ck("#odAi").inner_text() if ck("#odAi").count() else ck("#odWrite").inner_text(); t0 = time.time(); (ck("#odAi") if ck("#odAi").count() else ck("#odWrite")).click(); idle(); check("같은 컷을 다시 쓰면 찾은 것을 그대로 쓰고 비용이 줄어듦", num(c2) < num(c1), (c1, c2, round(time.time() - t0, 1)))
    page.click("#odDic"); free(); wait(300); check("연결 컷 창에서 사전 창으로", "돌아가기" in ck("#mBtns").inner_text()); page.screenshot(path=OUT + "/7_from_order.png"); page.keyboard.press("Escape"); wait(700); check("돌아오면 쓰던 창 그대로", od() and ck("#odText").count() == 1 and od()["text"] == v["text"])
    ev("__nfcTest.api.order_copy('ask').then(r => { window.__ask = r.text || r; })"); wait(4000); a = ev("window.__ask"); a = a if isinstance(a, str) else json.dumps(a, ensure_ascii=False); check("AI에게 넘기기에도 사전과 자료가 들어감", "프롬프트 사전에서 찾은 항목" in a and "[사전 " in a, len(a))
    page.keyboard.press("Escape"); wait(600); check("화면 오류 없음", not errors, errors)
    b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

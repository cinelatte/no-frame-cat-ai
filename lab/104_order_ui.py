"""연결 컷 생성 화면 시험 (중간본 53~55, 가짜 AI). 서버는 스스로 띄운다.
    python3 lab/104_order_ui.py "앞 컷.mp4|다시 만들 컷.mp4|뒤 컷.mp4" 맞는새영상.mp4 [pcenv 파이썬] 시트.png [소리.wav]
    앞 컷과 다시 만들 컷은 이어지는 컷, 뒤 컷은 다른 장면이어야 한다. 파일 이름 순서대로 놓인다."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8804
FILES, NEW = sys.argv[1], sys.argv[2]; PY = sys.argv[3] if len(sys.argv) > 3 else sys.executable
OUT = "/tmp/nfc_ui_order"; os.makedirs(OUT, exist_ok=True); fails = []
SHEET = sys.argv[4]; SOUND = sys.argv[5] if len(sys.argv) > 5 else ""
DATA = tempfile.mkdtemp()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), DATA], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_GEN": "edge", "NFC_DEV_NEW": NEW,
                       "NFC_DEV_REF": f"image={SHEET};video={NEW};audio={SOUND}", "NFC_DEV_EXPORT": DATA}, stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try:
        urllib.request.urlopen(URL, timeout=1); break
    except OSError:
        time.sleep(.5)
OLD = """SEEDANCE 2.5 · 480p (Draft) · 10 seconds · 24 fps · ONE CONTINUOUS SHOT, no cuts.

REFERENCES
<<<image_1>>> — the first frame.
<<<image_2>>> — the general's face.

THE GENERAL
A male army general, the man in <<<image_1>>> and <<<image_2>>>.

CAMERA
The camera is locked off.

PURE VIDEO, NO SUBTITLES, NO BACKGROUND MUSIC"""
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); cx = b.new_context(viewport={"width": 1600, "height": 900}, permissions=["clipboard-read", "clipboard-write"]); page = cx.new_page(); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    ck = page.locator; wait = lambda ms=700: page.wait_for_timeout(ms); ev = page.evaluate
    n = len(FILES.split("|"))
    page.keyboard.press("Control+i")
    page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === {n})", timeout=120000); wait(1500)
    od = lambda: ev("__nfcState.order && __nfcState.order.v")
    idle = lambda: page.wait_for_function("__nfcState.order && !__nfcState.order.busy", timeout=60000)
    clips = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips"); rev = ev("__nfcState.v.rev")
    ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300)
    ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    ev(f"__nfcTest.api.gen_start(['{clips[1]['id']}'])"); page.wait_for_function("(() => { const g = __nfcState.v.gen; return g.run && !g.run.busy && g.rows.length })()", timeout=60000)
    ev("__nfcTest.api.ai_set('claude', {on: false, limit: 5, notice: true})"); wait(800)

    def menu(i, text):
        ck(f'.clip[data-cid="{clips[i]["id"]}"]').click(button="right", position={"x": 30, "y": 22}); wait(400)
        page.get_by_text(text).last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200)
    # ① 첨부와 설정
    menu(1, "이 컷 다시 만들기…"); v = od()
    check("앞은 이어짐, 뒤는 다른 장면으로 판단", (v["before"], v["after"]) == ("cont", "shot"), (v["before"], v["after"]))
    check("이어 만들기 · 앞 컷 영상 하나", "이어 만들기" in v["method"] and [x["token"] for x in v["items"]] == ["@동영상 1"], [x["title"] for x in v["items"]])
    check("길이는 컷에 맞춰 올림", v["sec"] == max(4, -int(-(v["need"] - .1) // 1)), (v["need"], v["sec"])); check("찾아 둔 결함이 들어옴", len(v["defects"]) == 1)
    page.wait_for_selector(".odI img", timeout=15000); check("첨부 그림", ck(".odI img").count() == 1); page.screenshot(path=OUT + "/1_attach.png")
    page.click('[data-od="model"][data-v="kling"]'); idle(); wait(); v = od()
    check("Kling은 시작 화면 이미지", [x["id"] for x in v["items"]] == ["prevlast"] and v["res"] == "1080p" and not v["can_sound"], v["items"])
    page.screenshot(path=OUT + "/2_kling.png"); page.click('[data-od="model"][data-v="seedance"]'); idle(); wait()
    check("Seedance로 돌아오면 480p 초안", od()["res"] == "480p")
    page.click('[data-od="after"][data-v="cont"]'); idle(); wait(900); v = od(); check("뒤 컷도 이어짐 → 끝 화면이 더해지고 알림", [x["id"] for x in v["items"]] == ["prev", "nextfirst"] and v["notes"], v["notes"])
    page.click('[data-od="after"][data-v="shot"]'); idle(); wait()
    def add(typ):
        page.click("#odAdd"); wait(200); page.click(f'[data-odtype="{typ}"]'); idle(); wait(900)
    page.click("#odAdd"); wait(300); check("첨부 종류 7가지", ck("[data-odtype]").count() == 7); page.screenshot(path=OUT + "/3a_types.png"); page.click("#odAdd"); wait(200)
    add("sheet"); v = od(); check("캐릭터 시트 추가 → @이미지 1", v["items"][1]["token"] == "@이미지 1"); page.wait_for_selector('[data-odpic="add0"] img', timeout=15000)
    ck('[data-odadd="0"][data-k="who"]').fill("장군"); wait(900)
    check("이름 칸에 바로 쓸 수 있음", od()["items"][1]["who"] == "장군")
    page.click("#odAdd"); page.click('[data-odtype="place"]'); idle(); wait(500); check("같은 파일은 다시 넣지 않음", len(od()["items"]) == 2)
    add("motion"); v = od(); check("동작 영상 → @동영상 2, 먼저 올릴 것 알림", v["items"][-1]["token"] == "@동영상 2" and any("맨 먼저" in x for x in v["notes"]), v["items"][-1]["note"])
    if SOUND:
        add("voice"); check("목소리 → @오디오 1", od()["items"][-1]["token"] == "@오디오 1" and ck(".odSnd").count() == 1)
    ck('[data-odadd="1"][data-k="who"]').fill("주먹 내리기"); ck('[data-odadd="1"][data-k="take"]').fill("팔을 내리는 순서만"); wait(1000); x = [q for q in od()["items"] if q.get("add") == 1][0]
    check("잇달아 고친 두 칸이 모두 저장", (x["who"], x["take"]) == ("주먹 내리기", "팔을 내리는 순서만"), x); page.screenshot(path=OUT + "/3b_adds.png")
    ck("#odAct").fill("장군이 주먹을 내린다"); ck("#odOld").fill(OLD); wait(900); check("글 칸은 저절로 저장", od()["action"] == "장군이 주먹을 내린다" and "general" in od()["prompt"])
    page.screenshot(path=OUT + "/3_filled.png")
    # ② 프롬프트
    page.get_by_text("다음: 프롬프트").click(); wait(); check("AI를 끄면 누를 수 없고 이유가 보임", ck("#odAi").is_disabled() and "odAi" and ck(".odG .note").first.is_visible())
    page.click("#odBase"); idle(); wait(); v = od(); t = v["text"]
    check("기본 틀: 머리줄·첨부·결함·원래 글", t.startswith("SEEDANCE 2.5 · 480p (Draft) · 4 seconds · 16:9") and "@동영상 1 — the shot to extend" in t and "THE GENERAL" in t and "10 seconds" not in t and "FAIL TEST" not in t and "POSITIVE CONSTRAINTS" in t and "No music, no music effects, only SFX." in t)
    check("원래 첨부를 가리키는 말을 알림", v["left"] == ["이미지 1", "이미지 2"] and any(c["lv"] == "bad" for c in v["check"]), v["left"]); page.screenshot(path=OUT + "/4_base.png")
    for x in v["left"]:
        ck(f'[data-odswap="{x}"]').select_option(v["items"][0]["token"]); idle(); wait(300)
    v = od(); check("고르면 이번 번호로 바뀌고 고칠 것이 없음", not v["left"] and not [c for c in v["check"] if c["lv"] == "bad"], [c for c in v["check"] if c["lv"] == "bad"])
    ck("#odText").fill(v["text"] + "\nHe walks toward the wall at 9 seconds with blood."); wait(1200)
    lv = [(c["lv"], c["hit"]) for c in od()["check"] if c["lv"] != "ok"]; check("직접 고치면 바로 검사: 시간·직접적인 말·주의할 말", ("bad", "9") in lv and ("ok", "blood") in [(c["lv"], c["hit"]) for c in od()["check"]] and ("warn", "toward") in lv, lv)
    page.screenshot(path=OUT + "/5_check.png"); ck("#odText").fill(v["text"]); wait(1200)
    page.click("#odCopy"); wait(500); c = ev("navigator.clipboard.readText()"); check("복사", c.strip() == v["text"].strip())
    page.click("#odMcp"); wait(500); c = ev("navigator.clipboard.readText()"); check("MCP 표기로 복사", "<<<video_1>>>" in c and "@동영상" not in c)
    # AI
    ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500); page.click('[data-odstep="1"]'); wait(300); ev("__nfcTest.api.order_set({}).then(r => { __nfcState.order.v = r.order; })"); wait(400); page.click('[data-odstep="2"]'); wait(300)
    check("AI를 켜면 비용이 보임", "$" in ck("#odAi").inner_text(), ck("#odAi").inner_text())
    page.click("#odAi"); wait(150); check("쓰는 동안 표시", "쓰는 중" in ck("#odAi").inner_text()); idle(); wait(); v = od()
    check("AI 답: 검사에 걸린 것을 고쳐 다시 받음", "@이미지 9" not in v["text"] and "lowers his right hand" in v["text"] and not [c for c in v["check"] if c["lv"] == "bad"], [c for c in v["check"] if c["lv"] == "bad"])
    check("설명과 물어볼 것", v["about"] and len(v["ask"]) == 2 and v["how"] == "claude" and ck("[data-odans]").count() == 2 and ck("#odAns").is_disabled()); page.screenshot(path=OUT + "/6_ai.png")
    # 답을 넣어 고쳐 쓰기
    was = v["text"]; ck('[data-odans="0"]').fill("청중을 똑바로 본다"); wait(200); check("답을 적으면 누를 수 있음", ck("#odAns").is_enabled()); wait(700); page.screenshot(path=OUT + "/6a_answer.png")
    page.click("#odAns"); wait(150); check("고치는 동안 표시", "고쳐 쓰는 중" in ck("#odAns").inner_text()); idle(); wait(); v = od()
    check("답과 관련된 줄만 바뀜", "looks straight at the audience" in v["text"] and "lowers his right hand" in v["text"] and not v["ask"] and v["qa"] == [{"q": "손을 내린 뒤 시선은 어디인가요?", "a": "청중을 똑바로 본다"}], v["qa"]); page.screenshot(path=OUT + "/6b_answered.png")
    page.click("#odBack"); idle(); wait(300); check("이전 글로: 글과 질문이 돌아옴", od()["text"] == was and len(od()["ask"]) == 2 and ck('[data-odans="0"]').input_value() == "청중을 똑바로 본다")
    page.click("#odBack"); idle(); wait(300); v = od(); check("한 번 더 누르면 다시 새 글", "audience" in v["text"])
    # 폴더
    page.click("#odMake"); idle(); wait(); m = ev("__nfcState.order.made"); d = m["folder"]; names = sorted(os.listdir(d))
    check("폴더: 번호와 같은 이름", "동영상 1.mp4" in names and "프롬프트.txt" in names and "첨부 목록.txt" in names and any(x.startswith("이미지 1.") for x in names) and "동영상 2.mp4" in names, names)
    check("첨부 파일이 타임라인 화면과 같음", all(f["ok"] for f in m["files"]), [f["info"] for f in m["files"]]); page.screenshot(path=OUT + "/7_folder.png")
    check("프롬프트 파일 = 화면의 글", open(os.path.join(d, "프롬프트.txt"), encoding="utf-8-sig").read().strip() == v["text"].strip())
    # ③ 새 영상
    page.get_by_text("새 영상 확인 ›").click(); wait(300); page.click("#odNew"); idle(); wait(); v = od()
    check("맞는 새 영상: 첫 화면이 맞음", v["new"]["join"]["st"] == "same" and ck(".odV img").count() >= 2 and v["pick"] == v["takes"][0]["id"], v["new"]["rows"]); page.screenshot(path=OUT + "/8_new.png")
    check("누르면 바뀔 것을 미리 말함", "갈아 끼웁니다" in v["new"]["plan"] and "휴지통" in v["new"]["plan"], v["new"]["plan"]); check("헷갈리는 기록 버튼이 없음", "쓸 만함" not in ck("#mBody").inner_text() and "기록" not in ck("#mBody").inner_text())
    r = ev(f"__nfcTest.api.order_new({json.dumps(FILES.split('|')[2])})")["order"]["new"]; check("상관없는 영상은 맞지 않는다고 알림", r["join"]["st"] in ("unknown", "jump") and any(x["lv"] == "bad" for x in r["rows"]), r["rows"][0])
    page.keyboard.press("Escape"); wait(600); check("Esc로 닫힘", od() is None and ck("#modal").is_hidden())
    # 다시 열면 그대로
    menu(1, "이 컷 다시 만들기…"); v = od(); check("다시 열면 쓰던 글과 설정이 그대로", "lowers his right hand" in v["text"] and v["action"] == "장군이 주먹을 내린다"); page.keyboard.press("Escape"); wait(600)
    # 연결 컷
    menu(0, "연결 컷 생성… (다음 컷과의 사이)"); check("소리가 있는 자리는 끼우기부터", od()["room"] == "add" and od()["room_by"] == "auto"); page.click('[data-od="room"][data-v="keep"]'); idle(); wait(); v = od(); check("연결 컷: 앞 영상 + 끝 화면, 전체 길이 유지", [x["id"] for x in v["items"]][:2] == ["prev", "nextfirst"] and sum(v["cut"]) == v["sec"] == 4, (v["place"], v["cut"]))
    page.screenshot(path=OUT + "/9_link.png"); page.click('[data-od="room"][data-v="add"]'); idle(); wait(); check("사이에 끼우기", od()["cut"] == [0, 0] and "늘어납니다" in od()["place"], od()["place"])
    page.click('[data-od="room"][data-v="keep"]'); idle(); page.click('[data-od="model"][data-v="kling"]'); idle(); wait(300); page.click('[data-odstep="2"]'); wait(300); page.click("#odBase"); idle(); wait(300)
    check("연결 컷 기본 틀에 고칠 것이 없음", not [c for c in od()["check"] if c["lv"] == "bad"], [c for c in od()["check"] if c["lv"] == "bad"]); page.click("#odMake"); idle(); wait(300); m = ev("__nfcState.order.made")
    check("Kling 첨부: 시작·끝 이미지", [f["file"] for f in m["files"]] == ["이미지 1.png", "이미지 2.png"] and all(f["ok"] for f in m["files"]), m["files"]); page.screenshot(path=OUT + "/10_link_kling.png")
    ck("#mBtns button").nth(1).click(); wait(300); page.click('[data-od="model"][data-v="seedance"]') if ck('[data-od="model"]').count() else None; idle(); wait(300)
    ck("#mBtns button").first.click(); wait(600)
    check("완료 전에는 타임라인이 바뀌지 않음", [(c["id"], c["start"], c["dur"]) for c in ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")] == [(c["id"], c["start"], c["dur"]) for c in clips])
    # 결함 카드에서
    page.click('[data-ptab="diag"]'); wait(); page.click("[data-gdopen]"); wait(1200); check("결함 카드에 버튼", ck("[data-gdorder]").count() == 1); ck("[data-gdorder]").click(); page.wait_for_function("!!__nfcState.order", timeout=30000); check("결함 카드에서 열림", od()["kind"] == "redo")
    page.keyboard.press("Escape"); wait(600)
    # 완료 → 타임라인에
    menu(0, "연결 컷 생성… (다음 컷과의 사이)"); page.click('[data-odstep="3"]'); wait(300); done = page.locator("#mBtns button.primary"); check("새 영상을 고르기 전에는 누를 수 없음", done.is_disabled())
    page.click("#odNew"); idle(); wait(); page.screenshot(path=OUT + "/11_done.png"); done.click(); page.wait_for_function("!__nfcState.order", timeout=30000); wait(1500)
    now = ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips"); page.screenshot(path=OUT + "/12_timeline.png")
    check("창이 닫히고 두 컷 사이에 들어감", ck("#modal").is_hidden() and len(now) == n + 1 and now[1]["dur"] < clips[0]["dur"] and now[-1]["start"] == clips[-1]["start"], [(c["start"], c["dur"]) for c in now])
    check("폴더가 치워짐", not os.path.exists(m["folder"]), m["folder"])
    ck(f'.clip[data-cid="{now[1]["id"]}"]').click(button="right", position={"x": 30, "y": 22}); wait(400); page.get_by_text("이 컷 다시 만들기…").last.click(); page.wait_for_function("!!__nfcState.order", timeout=30000); wait(1200)
    check("넣은 컷을 다시 열면 두 컷 사이로", od()["kind"] == "link" and od()["mid"], od()["place"]); page.keyboard.press("Escape"); wait(600)
    r = ev("__nfcTest.api.notes_save('prompt')"); check("성공한 프롬프트 내보내기", r["ok"] and r["n"] == 1 and "모델: " in open(r["path"], encoding="utf-8-sig").read(), r)
    page.keyboard.press("Control+z"); wait(1200); check("Ctrl+Z 한 번으로 처음 타임라인", [(c["id"], c["start"], c["dur"]) for c in ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")] == [(c["id"], c["start"], c["dur"]) for c in clips])
    check("화면 오류 없음", not errors, errors)
    b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

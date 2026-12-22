"""중간본 42: 컷 체크리스트 줄·컷 연결 패널·알림에 AI 검사 결과가 보이는지 (서버 답을 흉내 냄).
    python lab/79_aiseam_ui.py [http://127.0.0.1:8775] [그림 폴더]"""
import json, os, sys, time
from playwright.sync_api import sync_playwright
U = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8775"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc79"
os.makedirs(OUT, exist_ok=True)
TXT = [("ok", "AI 검사: 문제 없음"), ("ok", "AI 검사: 문제 없음 (겹쳐 보임 → 1번 다시 고침)"),
       ("bad", "AI 검사: 남은 문제 — 겹쳐 보임 (왼쪽 앞 인물 모자 오른쪽 가장자리) · 2번 다시 고쳤지만 남음"),
       ("check", "AI 검사: 확인 필요 — 두 AI의 판단이 다름 (Claude: 가장자리 줄 · ChatGPT: 문제 없음)"),
       ("busy", "AI가 확인하는 중"), ("fix", "AI가 찾은 문제를 다시 고치는 중 (1/2)"),
       ("none", "AI 검사를 하지 못함: Claude API의 이번 달 사용 한도에 닿았습니다."), None]
rows = [{"left": f"a{i}", "right": f"b{i}", "at": i * 10**9, "names": [f"{i + 1:02d}_scene.mp4", f"{i + 2:02d}_scene.mp4"], "prog": "cont", "amb": False,
         "why": "", "lum": 1, "dcol": 1.2, "ready": True, "done": True, "busy": i == 5, "sharp_info": {"gain": 0.2, "by": "얼굴"}, "kind": "cont",
         "color": True, "still": {}, "state": "멈춘 구간 겹치기 · 색 맞춤", "sharp": False, "ai": t and {"state": t[0], "text": t[1]}} for i, t in enumerate(TXT)]
bad = []


def check(n, ok, info=""):
    print("통과" if ok else "실패", n, info)
    ok or bad.append(n)


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 980, "height": 760}); er = []
    pg.on("pageerror", lambda e: er.append(str(e)))
    pg.route("**/api/seam_table", lambda r: r.fulfill(json={"rows": rows}))
    pg.goto(U + "/ui2/checklist.html?dev"); pg.wait_for_selector("#clBody tr"); time.sleep(.4)
    st = pg.eval_on_selector_all("#clBody .st.ai", "e=>e.map(x=>[x.dataset.st,x.textContent])")
    check("줄마다 결과", [s[0] for s in st] == ["ok", "ok", "bad", "check", "busy", "fix", "none"], str(len(st)))
    pg.click('#clBody tr[data-row="2"] td:nth-child(2)'); time.sleep(.3)
    check("누른 줄 설명", "다 고치지 못한 자리" in pg.inner_text("#clInfo"))
    pg.screenshot(path=f"{OUT}/list.png")
    pg = b.new_page(viewport={"width": 1440, "height": 900}); pg.on("pageerror", lambda e: er.append(str(e)))
    det = {"left": "a", "right": "b", "names": ["12.mp4", "13.mp4"], "rife": True, "busy": False, "fail": "", "methods": [], "cands": [], "kind": {}, "skipped": [],
           "current": {"method": "overlap", "pick": 0, "opts": {}, "vi": 0, "info": {}, "live": True, "pre": 0, "post": 0, "cut_a": 3, "cut_b": 0, "grade": True, "fit": ""},
           "ai": {"state": "bad", "text": TXT[2][1]}, "ai_can": True}
    asked = []
    pg.route("**/api/seam_detail", lambda r: r.fulfill(json={"ok": True, "seam": det}))
    pg.route("**/api/seam_ai", lambda r: (asked.append(r.request.post_data), r.fulfill(json={"ok": True})))

    def state(r):                                          # 진짜 상태에 컷 연결 표시 하나를 더한다
        d = r.fetch().json()
        d["view"]["seam_badges"] = [{"left": "a", "right": "b", "t": 2 * 705600000, "state": "done", "label": "멈춘 구간 겹치기", "method": "overlap", "pre": 0, "post": 0}]
        r.fulfill(json=d)
    pg.route("**/api/state", state)
    pg.goto(U + "/ui2/index.html?dev&noparts&nodiag"); pg.wait_for_function("window.__nfcState && window.__nfcState.v"); time.sleep(.6)
    pg.evaluate("Object.assign(window.__nfcState, {nfcSel: {left: 'a', right: 'b'}}); window.nfc.onEvent({type: 'seams'})")
    pg.wait_for_selector(".aisay", timeout=10000)
    check("패널에 결과", pg.locator('.aisay[data-st="bad"]').count() == 1)
    pg.click('button[data-nfc="ai"]'); time.sleep(.3)
    check("AI로 다시 검사", len(asked) == 1 and json.loads(asked[0]) == ["a", "b"], str(asked))
    pg.evaluate("window.nfc.onEvent({type:'aiseam', text:'AI 검사 9곳 끝 — 문제 없음 7곳 · 찾아서 고침 1곳 · 남은 문제 1곳 (약 $0.52)', left:1, err:false})"); time.sleep(.3)
    check("알림", "AI 검사 9곳 끝" in pg.inner_text("#toasts"))
    pg.screenshot(path=f"{OUT}/panel.png")
    pg.click("#toasts button:has-text('컷 체크리스트 보기')", timeout=3000)
    check("알림 버튼이 눌림", pg.locator("#toasts button:has-text('컷 체크리스트 보기')").count() == 0)
    check("화면 오류 없음", not er, str(er))
print("모두 통과" if not bad else f"실패 {bad}")

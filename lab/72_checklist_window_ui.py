"""컷 체크리스트 창 시험 (devserver2 8783, 파일 scene4·5·6, 분석 켬, 주소 ?dev&noparts&nodiag):
편집 창과 체크리스트 창(ui2/checklist.html?dev, 실제로는 따로 뜨는 보통 창)을 함께 연다.
분석이 끝나면 저절로 열림(첫 확인 전 줄을 골라 편집 창이 그 자리로) → 버튼 빨간 점 → 요약·확인 전만 보기 → 줄 누르면 편집 창 이동·설명 →
칸 고치기·바꾼 줄 수·되돌리기 → 버튼으로 끄고 켜기 → 창 닫기(✕)를 눌러도 고친 칸은 남음 → 이대로 작업 → 편집 창 다시 그림 →
Ctrl+Z로 되돌리면 체크리스트에도 바로 반영 · 편집 창에는 타임라인 자리에 펼치는 표가 없음."""
import os
from playwright.sync_api import sync_playwright
BASE = "http://127.0.0.1:8783/ui2/"; OUT = "/tmp/nfc_ui_clwin"; os.makedirs(OUT, exist_ok=True); fails = []
TPS = 705_600_000


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch(); errors = []
    page = b.new_page(viewport={"width": 1600, "height": 900})
    cl = b.new_page(viewport={"width": 1100, "height": 560})
    for pg in (page, cl):
        pg.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "index.html?dev&noparts&nodiag"); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    cl.goto(BASE + "checklist.html?dev"); cl.wait_for_function("window.__clState")
    check("창이 비었을 때 안내", cl.locator("#clEmpty").is_visible())
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.cl_open === true", timeout=900000)
    cl.wait_for_function("__clState.rows.length === 2 && __clState.cur", timeout=20000)
    page.wait_for_timeout(600)
    check("분석이 끝나면 저절로 열림 · 버튼에 빨간 점", page.locator("#bSeamTable .cldot").count() == 1)
    check("편집 창에는 가운데·타임라인 자리 표가 없음", page.locator("#modal").is_hidden() and page.locator("table.seamTable").count() == 0)
    rows = cl.evaluate("__clState.rows.map(r => [r.left, r.right, r.at, r.done])")
    check("첫 확인 전 줄이 골라짐", cl.evaluate("__clState.cur") == f"{rows[0][0]}|{rows[0][1]}")
    check("편집 창이 그 컷 연결 1.5초 앞으로", abs(page.evaluate("__nfcState.pos") - (rows[0][2] - int(1.5 * TPS))) <= TPS // 24, str(page.evaluate("__nfcState.pos")))
    check("요약: 컷 연결 2곳 · 확인 전 2곳", cl.locator("#clTotal").inner_text() == "2" and "확인 전 2곳" in cl.locator("#clPend").inner_text())
    cl.screenshot(path=f"{OUT}/1_open.png"); page.screenshot(path=f"{OUT}/1_main.png")
    cl.locator("#clBody tr[data-row='1'] td").nth(1).click(); page.wait_for_timeout(400)
    check("줄 누르면 편집 창 이동", abs(page.evaluate("__nfcState.pos") - (rows[1][2] - int(1.5 * TPS))) <= TPS // 24)
    check("누른 줄 설명 (큰 글씨)", "2번" in cl.locator("#clInfo").inner_text() and cl.evaluate("parseFloat(getComputedStyle(document.getElementById('clInfo')).fontSize)") >= 13)
    sel = cl.locator("#clBody select[data-i='1'][data-k='kind']")
    before = sel.input_value(); sel.select_option("trans" if before != "trans" else "shot"); cl.wait_for_timeout(200)
    check("칸을 고치면 바꾼 줄 1곳", "바꾼 줄 1곳" in cl.locator("#clChg").inner_text() and cl.locator("#clBody tr.chg").count() == 1)
    cl.locator("#clReset").click(); cl.wait_for_timeout(150)
    check("되돌리기: 처음 상태로", cl.locator("#clChg").inner_text() == "" and cl.locator("#clBody select[data-i='1'][data-k='kind']").input_value() == before)
    cl.locator("#clOnlyPend").check(); cl.wait_for_timeout(100)
    check("확인 전만 보기", cl.locator("#clBody tr").count() == 2)
    cl.locator("#clOnlyPend").uncheck()
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)
    check("버튼으로 끔 (빨간 점 없어짐)", page.evaluate("__nfcState.v.cl_open") is False and page.locator("#bSeamTable .cldot").count() == 0)
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)
    check("버튼으로 다시 켬", page.evaluate("__nfcState.v.cl_open") is True)
    sel = cl.locator("#clBody select[data-i='1'][data-k='kind']"); sel.select_option("trans"); cl.wait_for_timeout(150)
    cl.wait_for_timeout(300)
    cl.evaluate("fetch('/api/_cl_mini', {method: 'POST', body: '[]'})")
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)
    check("'－'로 내려 둔 창에서 버튼 → 다시 앞으로 (닫지 않음)", page.evaluate("__nfcState.v.cl_open") is True)
    cl.evaluate("fetch('/api/_cl_close', {method: 'POST', body: '[]'})"); page.wait_for_timeout(500)
    check("창 닫기(✕): 편집 창 버튼도 꺼짐", page.evaluate("__nfcState.v.cl_open") is False)
    made = cl.evaluate("fetch('/api/_cl_made', {method: 'POST', body: '[]'}).then(r => r.json())")["made"]
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)
    check("다시 버튼 → 창을 새로 띄움", cl.evaluate("fetch('/api/_cl_made', {method: 'POST', body: '[]'}).then(r => r.json())")["made"] == made + 1)
    cl.goto(BASE + "checklist.html?dev"); cl.wait_for_function("window.__clState && __clState.rows.length")   # 새로 뜬 창
    cl.wait_for_timeout(300)
    check("닫았다 다시 열어도 고친 칸은 남음", cl.locator("#clBody select[data-i='1'][data-k='kind']").input_value() == "trans" and "바꾼 줄 1곳" in cl.locator("#clChg").inner_text())
    vis = page.evaluate("""(() => { const sc = document.getElementById('scroller'); sc.scrollLeft = 0;
        const end = __nfcState.v.end; window.nfc.onEvent({type: 'goto', t: Math.round(end * 0.97)});
        const x = parseFloat(document.getElementById('playhead').style.left);
        return [x, sc.scrollLeft, sc.clientWidth]; })()""")
    vis = vis[0] >= vis[1] and vis[0] <= vis[1] + vis[2]
    check("체크리스트 줄로 가면 타임라인도 그 자리로 (재생 바가 화면 안에)", vis)
    th = cl.evaluate("(() => { const th = document.querySelector('#clTable thead th'); return [getComputedStyle(th).position, +getComputedStyle(th).zIndex]; })()")
    check("표 머리줄이 줄 위에 (겹치지 않게)", th[0] == "sticky" and th[1] >= 5)
    cl.locator("#clReset").click()
    cl.locator("#clGo").click()
    page.wait_for_function("__nfcState.v.cl_open === false", timeout=5000)
    check("이대로 작업 → 체크리스트 창이 닫힘", page.evaluate("__nfcState.v.cl_open") is False)
    page.wait_for_function("__nfcState.v.seam_pending === 0", timeout=600000)
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)                # 다시 보려면 버튼
    cl.goto(BASE + "checklist.html?dev"); cl.wait_for_function("window.__clState && __clState.rows.length")
    check("버튼으로 다시 열면 체크리스트가 뜸", page.evaluate("__nfcState.v.cl_open") is True)
    cl.wait_for_function("__clState.rows.every(r => r.done && !r.busy)", timeout=600000)
    check("편집 창 다시 그림 (확인 전 0곳)", page.evaluate("__nfcState.v.seam_pending") == 0)
    cl.wait_for_timeout(300)
    nr = cl.evaluate("__clState.rows.length")
    check("체크리스트: 남은 줄이 모두 작업 끝", f"작업 끝 {nr}곳" in cl.locator("#clDone").inner_text() and cl.locator("#clTotal").inner_text() == str(nr),
          cl.locator("#clDone").inner_text() + " " + str(cl.evaluate("[__clState.rows.map(r => [r.done, r.busy]), __clState.picking, document.activeElement.tagName]")))
    cl.screenshot(path=f"{OUT}/2_done.png")
    page.locator("#tl").click(position={"x": 5, "y": 5}) if page.locator("#tl").count() else None
    page.keyboard.press("Control+z")
    cl.wait_for_function("__clState.rows.some(r => !r.done)", timeout=10000)
    check("편집 창에서 되돌리면 체크리스트에도 바로", True)
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)                # 끄기
    page.evaluate("__nfcState.modal = true; window.nfc.onEvent({type: 'seam_table'})")   # 점검표가 열린 동안 판단이 끝남
    page.wait_for_timeout(900)
    held = page.evaluate("__nfcState.v.cl_open")
    page.evaluate("__nfcState.modal = false")                                     # 점검표 확인
    page.wait_for_timeout(900)
    check("점검표가 열려 있으면 기다렸다가, 확인을 누른 뒤에 체크리스트를 띄움", held is False and page.evaluate("__nfcState.v.cl_open") is True, str(held))
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

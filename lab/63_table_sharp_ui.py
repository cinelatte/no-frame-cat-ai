"""컷 체크리스트 선명도 맞춤·색 겹침 막기 화면 시험 (devserver2 8775, 파일 cut2·cut3 — 다른 숏, 얼굴 잔결 차이 큼):
컷 체크리스트 '선명도 맞춤' 칸(기본 켬·잰 차이) → 색 맞춤도 켜고 작업 → 뒤 클립에 컷 체크리스트 색감·선명도 맞춤 하나 →
우클릭 색감만 맞추기 → 컷 체크리스트 것을 대신함(겹치지 않음) → Ctrl+Z로 다시 컷 체크리스트 것."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8775/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_sharp"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


FX = """() => { const t = __nfcState.v.tracks.find(t => t.kind === 'video'); const c = t.clips[1];
  return (c.fx || []).filter(f => f.on).map(f => [f.id, f.kind, f.p.strength, f.p.sharp]); }"""

with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_selector("table.seamTable", timeout=900000); page.wait_for_timeout(500)
    th = page.locator("table.seamTable thead").inner_text()
    check("컷 체크리스트에 '선명도 맞춤' 칸", "선명도 맞춤" in th, th.replace("\n", " "))
    cell = page.locator("table.seamTable tbody tr").first.inner_text()
    check("잰 차이 표시 (얼굴 잔결 … 배)", "얼굴 잔결 약" in cell and "배 차이" in cell, cell.replace("\n", " ")[:200])
    sh = page.locator("input[data-i='0'][data-k='sharp']")
    check("차이가 크면 선명도 맞춤 기본 켬", sh.is_checked() and not sh.is_disabled())
    check("다른 숏: 색 맞춤 기본 끔", not page.locator("input[data-i='0'][data-k='color']").is_checked())
    page.locator("input[data-i='0'][data-k='color']").check()
    page.screenshot(path=f"{OUT}/1_table.png")
    page.locator("#modal button:has-text('이대로 작업')").click()
    page.wait_for_selector(".toast:has-text('컷 체크리스트대로')", timeout=20000)
    page.wait_for_function("document.querySelectorAll('.nfcb.done').length === 1 && !document.querySelector('.nfcb.busy')", timeout=900000)
    page.wait_for_timeout(1200)
    fx = page.evaluate(FX)
    check("뒤 클립: 컷 체크리스트 색감·선명도 맞춤 하나 (색 1 · 선명도 1)", fx == [["seammatch", "color_match", 1.0, 1.0]], str(fx))
    lab = page.locator(".nfcb.done em").all_inner_texts()
    check("컷 연결: 하드컷 (색감만)", bool(lab) and "하드컷" in lab[0], str(lab))
    clips = page.locator(".lane[data-kind=video] .clip")
    clips.nth(1).click(); page.wait_for_timeout(600)
    ins = page.locator("#insBody").inner_text()
    check("패널: '컷 체크리스트 색감·선명도 맞춤' + 막대", "컷 체크리스트 색감·선명도 맞춤" in ins and page.locator("[data-cmshp]").count() == 1, ins[:160].replace("\n", " "))
    page.screenshot(path=f"{OUT}/2_panel.png")
    # 우클릭 색감만 맞추기 → 컷 체크리스트 것을 대신함
    clips.nth(0).click(button="right"); page.locator("#ctxmenu button:has-text('색감 기준으로')").click()
    clips.nth(1).click(button="right"); page.locator("#ctxmenu button:has-text('색감만 맞추기')").click()
    page.wait_for_function(FX.replace("return (c.fx", "return (c.fx").replace("map(f => [f.id, f.kind, f.p.strength, f.p.sharp]); }",
                           "some(f => f.id === 'colormatch'); }"), timeout=600000)
    page.wait_for_timeout(800)
    fx = page.evaluate(FX)
    check("우클릭이 컷 체크리스트 것을 대신함 (색 맞춤 하나만)", [x[0] for x in fx] == ["colormatch"], str(fx))
    st = page.locator("#status, .toast").all_inner_texts()
    page.keyboard.press("Control+z"); page.wait_for_timeout(800)
    fx = page.evaluate(FX)
    check("Ctrl+Z: 컷 체크리스트 것으로 돌아감", [x[0] for x in fx] == ["seammatch"], str(fx))
    # 컷 체크리스트 다시 열기: 선명도 칸이 지금 상태대로
    page.locator("#bSeamTable").click(); page.wait_for_selector("table.seamTable", timeout=20000); page.wait_for_timeout(400)
    state = page.locator("table.seamTable tbody tr").first.inner_text()
    check("다시 열기: 지금 상태에 '선명도 맞춤'", "색 맞춤 · 선명도 맞춤" in state, state.replace("\n", " ")[:200])
    check("다시 열기: 선명도 칸 켜진 채", page.locator("input[data-i='0'][data-k='sharp']").is_checked())
    page.locator("input[data-i='0'][data-k='sharp']").uncheck()
    page.locator("#modal button:has-text('이대로 작업')").click()
    page.wait_for_function(FX.replace("map(f => [f.id, f.kind, f.p.strength, f.p.sharp]); }",
                           "some(f => f.id === 'seammatch' && f.p.sharp === 0); }"), timeout=900000)
    page.wait_for_timeout(800)
    fx = page.evaluate(FX)
    check("선명도만 끄고 다시 작업: 색 1 · 선명도 0", fx == [["seammatch", "color_match", 1.0, 0.0]], str(fx))
    page.screenshot(path=f"{OUT}/3_redo.png")
    # 창 닫기 X · Esc: 고친 칸이 없으면 바로, 있으면 한 번 묻기
    page.locator("#bSeamTable").click(); page.wait_for_selector("table.seamTable", timeout=20000); page.wait_for_timeout(300)
    check("창에 X 버튼", page.locator("#modal .mClose").is_visible())
    page.locator("#modal .mClose").click(); page.wait_for_timeout(300)
    check("고친 것 없으면 X로 바로 닫힘", page.locator("#modal").is_hidden())
    page.locator("#bSeamTable").click(); page.wait_for_selector("table.seamTable", timeout=20000); page.wait_for_timeout(300)
    page.locator("input[data-i='0'][data-k='color']").uncheck()
    page.locator("#modal .mClose").click(); page.wait_for_timeout(300)
    check("고친 뒤 X: 버리고 닫을지 물음", page.locator("#modal .mConfirm").is_visible() and page.locator("#modal").is_visible())
    page.locator("#modal .mConfirm button[data-k='stay']").click(); page.wait_for_timeout(200)
    check("계속 고치기: 창 그대로 · 고친 칸 그대로", page.locator("#modal").is_visible() and not page.locator("input[data-i='0'][data-k='color']").is_checked())
    page.keyboard.press("Escape"); page.wait_for_timeout(200)
    check("Esc도 같게 물음", page.locator("#modal .mConfirm").is_visible())
    page.locator("#modal .mConfirm button[data-k='drop']").click(); page.wait_for_timeout(500)
    fx = page.evaluate(FX)
    check("버리고 닫기: 창 닫힘 · 작업한 것 그대로", page.locator("#modal").is_hidden() and fx == [["seammatch", "color_match", 1.0, 0.0]], str(fx))
    check("화면 오류 없음", not errors, "; ".join(errors)[:200])
    b.close()
print("결과:", "모두 통과" if not fails else f"실패 {len(fails)}: {fails}")

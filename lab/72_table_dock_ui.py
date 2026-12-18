"""컷 체크리스트를 타임라인 자리에 펼침 (devserver2 8783, 파일 scene4·5·6, 분석 켬):
분석이 끝나면 저절로 열림 → 재생 화면·비교 화면을 가리지 않음 → 줄을 누르면 그 컷 연결 1.5초 앞으로 →
Space로 재생(칸을 고르는 중이 아니면) → 칸 고르기는 그대로 → Esc로 닫으면 원래대로."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8783/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_dock"; os.makedirs(OUT, exist_ok=True); fails = []
TPS = 705_600_000


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def rect(page, sel):
    return page.evaluate(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }})()")


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.locator("#bCompare").click(); page.wait_for_timeout(200)
    page.keyboard.press("Control+i")
    page.wait_for_selector("table.seamTable", timeout=900000); page.wait_for_timeout(600)
    check("분석이 끝나면 저절로 열림 (타임라인 자리)", page.evaluate("document.getElementById('modal').classList.contains('dock') && __nfcState.modalDock === true"))
    card, tl, v1, v2 = rect(page, "#modal .card"), rect(page, "#timeline"), rect(page, "#vbox"), rect(page, "#vbox2")
    check("타임라인 자리에 맞춤", abs(card[1] - tl[1]) < 2 and abs(card[0] - tl[0]) < 2 and abs(card[2] - tl[2]) < 2, f"{card} {tl}")
    check("재생 화면·비교 화면을 가리지 않음", card[1] >= v1[3] - 1 and card[1] >= v2[3] - 1, f"{card} {v1} {v2}")
    check("뒤를 어둡게 덮지 않음", page.evaluate("getComputedStyle(document.getElementById('modal')).backgroundColor") in ("rgba(0, 0, 0, 0)", "transparent"))
    check("표 두 줄·이대로 작업 버튼 보임", page.locator("table.seamTable tbody tr").count() == 2 and page.locator("#mBtns button:has-text('이대로 작업')").is_visible())
    page.screenshot(path=f"{OUT}/1_dock.png")
    right = page.evaluate("(() => { const tr = __nfcState.v.tracks.find(t => t.kind === 'video'); return tr.clips[2].start; })()")
    page.locator("table.seamTable tbody tr[data-row='1'] td").nth(1).click(); page.wait_for_timeout(500)
    pos = page.evaluate("__nfcState.pos")
    check("줄을 누르면 그 컷 연결 1.5초 앞으로", abs(pos - (right - int(1.5 * TPS))) <= TPS // 24, f"{pos} {right}")
    check("누른 줄 표시", page.locator("table.seamTable tbody tr.cur").count() == 1)
    page.keyboard.press("Space"); page.wait_for_timeout(700)
    check("Space로 재생", page.evaluate("__nfcState.playing") is True)
    page.keyboard.press("Space"); page.wait_for_timeout(300)
    sel = page.locator("select[data-i='1'][data-k='kind']")
    before = sel.input_value()
    sel.select_option("cont" if before != "cont" else "shot"); page.wait_for_timeout(200)
    check("칸 고르기는 그대로 됨 (바꾼 줄 표시)", page.locator("table.seamTable tbody tr[data-row='1'].chg").count() in (0, 1) and sel.input_value() != before)
    sel.select_option(before)
    page.keyboard.press("Escape"); page.wait_for_timeout(400)
    check("Esc로 닫힘·원래대로", page.locator("#modal").is_hidden() and page.evaluate("__nfcState.modalDock") is False
          and page.evaluate("document.getElementById('modal').classList.contains('dock')") is False)
    page.locator("#bSeamTable").click(); page.wait_for_selector("table.seamTable", timeout=10000); page.wait_for_timeout(300)
    check("다시 열어도 타임라인 자리", page.evaluate("document.getElementById('modal').classList.contains('dock')"))
    page.locator("#mBtns button:has-text('나중에')").click(); page.wait_for_timeout(300)
    page.locator("#bExport").click(); page.wait_for_selector("#modal:not([hidden]) .xrow", timeout=5000)
    check("다른 창(내보내기)은 원래처럼 가운데", page.evaluate("!document.getElementById('modal').classList.contains('dock') && document.querySelector('#modal .card').style.top === ''"))
    page.keyboard.press("Escape")
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

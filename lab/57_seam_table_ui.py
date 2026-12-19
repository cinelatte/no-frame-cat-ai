"""작업 전 컷 체크리스트 화면 시험 (devserver2 8772, 파일 scene4·scene5·scene6):
불러오면 가벼운 분석만 → 컷 체크리스트 창(ui2/checklist.html?dev를 따로 엶) → 표(판단·색 맞춤·정지 구간) → [이대로 작업] → 이어짐만 방법 시험해 바로 붙이기."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8772/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_table"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    cl = b.new_page(viewport={"width": 1100, "height": 560})             # 컷 체크리스트 창 (실제로는 따로 뜨는 보통 창)
    for pg in (page, cl):
        pg.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    cl.goto(URL.split("index.html")[0] + "checklist.html?dev"); cl.wait_for_function("window.__clState")
    page.keyboard.press("Control+i")
    page.wait_for_selector("#seamBanner:not([hidden])", timeout=120000)
    check("분석 중에도 알림 띠", page.locator("#seamBanner").is_visible(), page.locator("#sbText").inner_text()[:60])
    check("확인 전 컷 연결 표시", page.locator(".nfcb.pend").count() == 2, str(page.locator(".nfcb.pend").count()))
    page.wait_for_function("__nfcState.v.cl_open === true", timeout=900000)
    cl.wait_for_function("__clState.rows.length === 2 && __clState.rows.every(r => r.ready)", timeout=20000); cl.wait_for_timeout(500)
    check("분석이 끝나면 컷 체크리스트 창이 저절로 열림", page.evaluate("__nfcState.v.cl_open") is True)
    check("작업 전에는 컷 연결 처리 없음", page.locator(".nfcb.done").count() == 0)
    check("정지 알림은 따로 안 뜸", page.locator(".toast[data-still]").count() == 0)
    check("위 막대에 '컷 체크리스트 2'", "2" in page.locator("#bSeamTable").inner_text(), page.locator("#bSeamTable").inner_text())
    page.screenshot(path=f"{OUT}/1_auto.png")
    rows = cl.locator("table.seamTable tbody tr")
    check("표에 컷 연결 두 줄", rows.count() == 2, str(rows.count()))
    k1 = cl.locator("select[data-i='0'][data-k='kind']").input_value()
    k2 = cl.locator("select[data-i='1'][data-k='kind']").input_value()
    check("판단: 4→5 이어짐, 5→6 다른 숏", (k1, k2) == ("cont", "shot"), f"{k1} {k2}")
    c1 = cl.locator("input[data-i='0'][data-k='color']").is_checked()
    c2 = cl.locator("input[data-i='1'][data-k='color']").is_checked()
    check("색 맞춤 기본: 이어짐 켬·다른 숏 끔", (c1, c2) == (True, False), f"{c1} {c2}")
    check("4→5 앞 끝 정지 줄 (기본 그대로)", cl.locator("select[data-i='0'][data-still='a']").input_value() == "keep")
    cl.screenshot(path=f"{OUT}/2_table.png")
    cl.locator("#clGo").click()
    page.wait_for_selector(".toast:has-text('컷 체크리스트대로')", timeout=20000)
    page.wait_for_timeout(800)
    check("확인 뒤 알림 띠 닫힘", not page.locator("#seamBanner").is_visible())
    page.wait_for_function("document.querySelectorAll('.nfcb.done').length === 2 && !document.querySelector('.nfcb.busy')", timeout=900000)
    page.wait_for_timeout(1500)
    check("확인 뒤에도 '컷 체크리스트' 버튼 (숫자 없음)", page.locator("#bSeamTable").is_visible() and page.locator("#bSeamTable").inner_text().strip() == "컷 체크리스트",
          page.locator("#bSeamTable").inner_text())
    labels = page.locator(".nfcb.done em").all_inner_texts()
    check("4→5 바로 붙이기, 5→6 그냥 붙이기", len(labels) == 2 and "바로 붙이기" in labels[0] and "그냥 붙이기" in labels[1], str(labels))
    page.locator(".nfcb.done").first.click(); page.wait_for_timeout(1500)
    ins = page.locator("#insBody").inner_text()
    check("4→5 패널: 크기·위치 고정", "크기·위치 고정" in ins, ins[:160].replace("\n", " "))
    check("4→5 패널: 바로 붙이기가 통과해 섞는 방법은 건너뜀 + 다른 방법도 시험 버튼",
          "시험하지 않았습니다" in ins and page.locator("#insBody [data-nfc='more']").count() == 1)
    page.locator("#insBody [data-nfc='more']").click()
    page.wait_for_function("document.querySelector('#insBody') && document.querySelector('#insBody').innerText.includes('모두 시험해')", timeout=900000)
    ins = page.locator("#insBody").inner_text()
    check("다른 방법도 시험 → 모핑·디졸브도 목록에, 지금 방법은 그대로", "모핑" in ins and "디졸브" in ins and "바로 붙이기" in ins and "· 지금" in ins)
    page.screenshot(path=f"{OUT}/3_done.png", full_page=True)
    # ── 컷 체크리스트 다시 열기: 5→6 다른 숏을 '이어짐'으로 (앱 판단과 다름) ──
    page.locator("#bSeamTable").click(); page.wait_for_timeout(300)             # 창을 한 번 닫았다가 패널에서 다시 열기
    page.locator("#insBody [data-nfc='table']").click(); page.wait_for_timeout(1200)
    check("다시 열기: 작업한 두 줄과 지금 상태", page.evaluate("__nfcState.v.cl_open") is True and cl.locator("table.seamTable tbody tr.done").count() == 2
          and "바로 붙이기" in cl.locator("table.seamTable tbody tr").nth(0).inner_text(), cl.locator("table.seamTable tbody").inner_text()[:200].replace("\n", " "))
    check("패널에서 열면 그 줄을 골라 줌", cl.locator("table.seamTable tr.cur").count() == 1 and cl.locator("table.seamTable tr.cur").get_attribute("data-row") == "0")
    cl.locator("select[data-i='1'][data-k='kind']").select_option("cont"); cl.wait_for_timeout(200)
    check("바꾼 줄 표시 + 판단과 다른 선택 안내", "chg" in (cl.locator("tr[data-row='1']").get_attribute("class") or "")
          and cl.locator("tr[data-row='1'] .rowWarn").is_visible() and "다른 숏" in cl.locator("tr[data-row='1'] .rowWarn").inner_text())
    cl.screenshot(path=f"{OUT}/4_reopen.png")
    cl.locator("#clGo").click()
    cl.wait_for_selector("#clAsk:not([hidden]) :text('앱 판단과 다르게 고른 곳이 1곳')", timeout=10000)
    cl.locator("#clAsk button:has-text('이대로 작업')").click()
    page.wait_for_function("(() => { const b = (window.__nfcState.v.seam_badges || []); return b.length === 2 && b.every(x => x.state === 'done') && !document.querySelector('.nfcb.busy') && window.__nfcState.v.seam_badges[1].method !== 'plain'; })()", timeout=900000)
    page.wait_for_timeout(1000)
    m2 = page.evaluate("window.__nfcState.v.seam_badges[1].method")
    check("다시 고른 줄만 다시 작업 (5→6), 섞는 방법은 안 씀", m2 in ("cut", "hardcut", "plain"), m2)
    page.locator(".nfcb.done").nth(1).click(); page.wait_for_timeout(1200)
    check("5→6 패널: 판단과 달리 이어짐 → 섞는 방법 자동으로 안 씀 안내 (또는 바로 붙이기 계열)",
          "자동으로 쓰지 않았습니다" in page.locator("#insBody").inner_text() or m2 in ("cut", "hardcut"))
    page.keyboard.press("Escape"); page.mouse.click(700, 300)
    page.keyboard.press("Control+z"); page.wait_for_timeout(1500)
    m2u = page.evaluate("window.__nfcState.v.seam_badges[1].method")
    check("Ctrl+Z 한 번 → 다시 고르기 전(그냥 붙이기)으로", m2u == "plain", str(m2u))
    page.keyboard.press("Control+z"); page.wait_for_timeout(1500)
    check("Ctrl+Z 한 번 더 → 컷 체크리스트 작업 전부 풀림 (확인 전 2곳)", page.evaluate("window.__nfcState.v.seam_pending") == 2
          and page.locator("#seamBanner").is_visible())
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

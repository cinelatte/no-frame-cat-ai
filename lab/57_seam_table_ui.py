"""작업 전 확인표 화면 시험 (devserver2 8772, 파일 scene4·scene5·scene6):
불러오면 가벼운 분석만 → 확인표 알림 → 표(판단·색 맞춤·정지 구간) → [이대로 작업] → 이어짐만 방법 시험해 바로 붙이기."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8772/ui2/index.html?dev"; OUT = "/tmp/nfc_ui_table"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    t = page.wait_for_selector(".toast[data-still='seamtable']", timeout=900000)
    check("확인표 알림 하나", page.locator(".toast[data-still='seamtable']").count() == 1, t.inner_text()[:80])
    check("작업 전에는 이음매 처리 없음", page.locator(".nfcb.done").count() == 0)
    check("정지 알림은 따로 안 뜸", page.locator(".toast[data-still]:not([data-still='seamtable'])").count() == 0)
    check("위 막대에 '이음매 확인 2'", page.locator("#bSeamTable").is_visible() and "2" in page.locator("#bSeamTable").inner_text(),
          page.locator("#bSeamTable").inner_text())
    page.screenshot(path=f"{OUT}/1_toast.png")
    t.query_selector("button:has-text('확인표 열기')").click()
    page.wait_for_selector("table.seamTable", timeout=20000); page.wait_for_timeout(500)
    rows = page.locator("table.seamTable tbody tr")
    check("표에 이음매 두 줄", rows.count() == 2, str(rows.count()))
    k1 = page.locator("select[data-i='0'][data-k='kind']").input_value()
    k2 = page.locator("select[data-i='1'][data-k='kind']").input_value()
    check("판단: 4→5 이어짐, 5→6 다른 숏", (k1, k2) == ("cont", "shot"), f"{k1} {k2}")
    c1 = page.locator("input[data-i='0'][data-k='color']").is_checked()
    c2 = page.locator("input[data-i='1'][data-k='color']").is_checked()
    check("색 맞춤 기본: 이어짐 켬·다른 숏 끔", (c1, c2) == (True, False), f"{c1} {c2}")
    check("4→5 앞 끝 정지 줄 (기본 그대로)", page.locator("select[data-i='0'][data-still='a']").input_value() == "keep")
    page.screenshot(path=f"{OUT}/2_table.png")
    page.locator("#modal button:has-text('이대로 작업')").click()
    page.wait_for_selector(".toast:has-text('확인표대로')", timeout=20000)
    check("확인 뒤 확인표 알림 닫힘", page.locator(".toast[data-still='seamtable']").count() == 0)
    page.wait_for_function("document.querySelectorAll('.nfcb.done').length === 2 && !document.querySelector('.nfcb.busy')", timeout=900000)
    page.wait_for_timeout(1500)
    check("확인 뒤 위 막대 버튼 숨김", not page.locator("#bSeamTable").is_visible())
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
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

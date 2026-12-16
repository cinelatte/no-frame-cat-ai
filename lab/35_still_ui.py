"""정지 구간 줄이기 화면 시험 (확인표 흐름). 끝에 정지가 있는 영상과 시작에 정지가 있는 다른 숏 영상(16·17번 컷)으로 띄운다."""
import os
import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8770/ui2/index.html?dev"
OUT = "/tmp/nfc_ui_still"
os.makedirs(OUT, exist_ok=True)
fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    # 확인표 흐름: 정지 구간은 따로 알리지 않고 확인표에 나온다
    t = page.wait_for_selector(".toast[data-still='seamtable']", timeout=900000)
    check("정지 알림 대신 확인표 알림", page.locator(".toast[data-still]:not([data-still='seamtable'])").count() == 0)
    t.query_selector("button:has-text('확인표 열기')").click()
    page.wait_for_selector("table.seamTable", timeout=20000)
    sa = page.locator("select[data-i='0'][data-still='a']"); sb = page.locator("select[data-i='0'][data-still='b']")
    check("확인표에 앞 끝·뒤 시작 정지 (기본 그대로)", sa.count() == 1 and sb.count() == 1 and sa.input_value() == "keep" and sb.input_value() == "keep")
    page.screenshot(path=f"{OUT}/1_table.png")
    sb.select_option("cut")
    end0 = page.evaluate("window.__nfcState.v.end")
    page.locator("#modal button:has-text('이대로 작업')").click()
    page.wait_for_function(f"window.__nfcState.v.end < {end0}", timeout=300000)
    check("확인표에서 뒤 시작 줄이기 → 타임라인 짧아짐", True)
    page.wait_for_selector(".nfcb.done", timeout=300000); page.wait_for_timeout(800)
    check("정한 정지는 이음매 표시에 안 남음", page.locator(".nfcb .stl").count() == 0)
    page.locator(".nfcb").first.click()
    page.wait_for_selector("#insBody h4:has-text('정지 구간')", timeout=20000)
    page.wait_for_timeout(500)
    ins = page.locator("#insBody").inner_text()
    check("패널: 뒤 시작 줄임 표시·되돌리기", "줄임" in ins and page.locator("#insBody [data-act='undo']").count() == 1, ins[:200])
    end1 = page.evaluate("window.__nfcState.v.end")
    page.locator("#insBody [data-side='a'][data-act='cut']").click()
    page.wait_for_function(f"window.__nfcState.v.end < {end1}", timeout=120000)
    page.wait_for_timeout(800)
    check("패널에서 앞 끝 줄이기", page.locator("#insBody [data-act='undo']").count() == 2)
    ins = page.locator("#insBody").inner_text()
    check("패널: 확인표대로 붙임·방법 시험은 누를 때만", "시험은 하지 않았습니다" in ins and "후보를 찾고" not in ins
          and page.locator("#insBody [data-nfc='try']").count() == 1, ins[-160:].replace("\n", " "))
    page.screenshot(path=f"{OUT}/2_panel.png")
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패: " + ", ".join(fails) if fails else "모두 통과")

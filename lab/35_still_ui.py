"""정지 구간 줄이기 화면 시험. 끝에 정지가 있는 영상과 시작에 정지가 있는 다른 숏 영상으로, 자동 처리를 켜고 띄운다."""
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
    page.wait_for_selector(".nfcb.done", timeout=600000)
    page.wait_for_selector(".toast:has-text('정지 화면')", timeout=120000)
    page.wait_for_timeout(800)
    toasts = page.locator(".toast:has-text('정지 화면')")
    check("정지 알림 두 개 (제안·질문)", toasts.count() == 2, str(toasts.count()))
    page.screenshot(path=f"{OUT}/1_toasts.png")
    check("이음매 표시에 정지 표시", page.locator(".nfcb .stl").count() == 1)
    end0 = page.evaluate("window.__nfcState.v.end")
    page.locator(".toast:has-text('줄일까요') button:has-text('줄이기')").click()
    page.wait_for_function(f"window.__nfcState.v.end < {end0}", timeout=120000)
    check("질문에서 줄이기 → 타임라인 짧아짐", True)
    page.wait_for_timeout(500)
    check("질문 알림은 닫힘", page.locator(".toast:has-text('줄일까요')").count() == 0)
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
    page.screenshot(path=f"{OUT}/2_panel.png")
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패: " + ", ".join(fails) if fails else "모두 통과")

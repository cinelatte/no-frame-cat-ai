"""새 이음매 판단 화면 시험: scene4·5를 불러오면 자동으로 이어진 시점에서 바로 붙이고,
알림·이음매 패널에 '크기·위치 고정'과 방법별 검사가 나오는지. (devserver2 8772, 파일 scene4·scene5)"""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8772/ui2/index.html?dev"; OUT = "/tmp/nfc_ui_fit"; os.makedirs(OUT, exist_ok=True); fails = []
def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok: fails.append(name)
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    t = page.wait_for_selector(".toast:has-text('이음매 정리')", timeout=900000)
    txt = t.inner_text(); check("자동 적용 알림에 고정 보정", "바로 붙이기" in txt and "맞춤" in txt and "크기" in txt, txt)
    page.screenshot(path=f"{OUT}/1_toast.png")
    page.locator(".nfcb").first.click(); page.wait_for_timeout(1500)
    ins = page.locator("#insBody").inner_text()
    check("패널: 맞춘 것에 크기·위치 고정", "크기·위치 고정" in ins, ins[ins.find("맞춘 것"):][:80].replace("\n", " "))
    check("패널: 검사 통과 못 한 방법 표시", "검사 통과 못 함" in ins)
    check("패널: 이어진 시점 후보", "이어진 시점" in ins)
    page.screenshot(path=f"{OUT}/2_panel.png", full_page=True)
    check("화면 오류 없음", not errors, "; ".join(errors))
    b.close()
print("실패:", fails if fails else "없음")

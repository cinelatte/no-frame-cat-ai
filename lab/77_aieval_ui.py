"""중간본 41: 'AI 검사 시험' 화면 시험 (모델 둘 비교) (가짜 AI). devserver2를 NFC_DEV_FAKE_AI=1, NFC_DEV_FOLDER=<시험 묶음>,
NFC_DEV_EXPORT=<보고서 폴더>로 먼저 띄운다.

    python lab/77_aieval_ui.py [주소] [보고서 폴더] [그림 폴더]
"""
import glob
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8780/ui2/index.html?dev&noparts&nodiag"
REP = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_rep"
OUT = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nfc_ev"
KEY = "sk-ant-fake-0123456789abcdefTEST"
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
    time.sleep(1)
    ev = page.locator('button[data-act="ai_eval"]')
    check("'AI 검사 시험' 버튼", ev.count() == 1)
    ev.click()
    page.wait_for_selector("#mBody h3")
    check("묶음 없으면 폴더 고르기 안내", "폴더" in page.inner_text("#mBody"))
    page.click("#mBtns button.primary")                       # 폴더 고르기 → NFC_DEV_FOLDER
    page.wait_for_function("document.querySelector('#mBody').innerText.includes('컷 연결 눈 검사')", timeout=10000)
    t = page.inner_text("#mBody")
    check("꺼져 있으면 이유와 '설정 열기', 시작 버튼 없음", "꺼져 있습니다" in t and page.locator("[data-evset]").count() == 1
          and "시험 시작" not in page.inner_text("#mBtns"), t[-300:-200])
    page.screenshot(path=f"{OUT}/01_off.png")
    page.click("[data-evset]")                                # 설정 열기 → 키 넣고 켜기 → 시험 창으로 돌아옴
    page.wait_for_selector("#clKey")
    page.fill("#clKey", KEY)
    page.fill("#clLimit", "100")
    page.click("#clOn")
    page.click("#mBtns button.primary")
    page.wait_for_selector("#clAgree:not([hidden])")
    page.click("#clAgreeOk")
    page.wait_for_function("document.querySelector('#mBtns').innerText.includes('시험 시작')", timeout=10000)
    check("켜면 시험 창으로 돌아옴", True)
    page.wait_for_function("document.querySelector('[data-aist=\"claude\"]').dataset.st === 'ok'", timeout=8000)
    check("저장만 해도 연결을 확인해 켜짐", True)
    n = page.locator("[data-ev]").count()
    check("시험할 모델 여러 개", n >= 6, str(n))
    for e in page.locator("[data-ev]:checked").all():
        e.uncheck()
    check("아무것도 안 고르면 시작 못 함", page.locator("#mBtns button.primary").is_disabled())
    page.check('[data-ev="claude|claude-sonnet-5-6"]')
    page.check('[data-ev="claude|claude-opus-5-6"]')
    t = page.inner_text("#evSum")
    check("예상 비용·남은 한도", "모델 2개" in t and "예상 비용 약 $" in t and "$100" in t, t)
    page.screenshot(path=f"{OUT}/02_ready.png")
    page.locator("#mBtns button.primary").click()
    page.wait_for_function("document.querySelector('#mBody') && document.querySelector('#mBody').innerText.includes('시험 결과')",
                           timeout=120000)
    t = page.inner_text("#mBody")
    check("결과 표", "Sonnet 5.6" in t and "Opus 5.6" in t and "① 컷 연결 눈 검사" in t and "비용" in t, t[:300])
    check("결과 창은 넓게", page.evaluate("document.getElementById('modal').classList.contains('wide')"))
    page.screenshot(path=f"{OUT}/03_result.png")
    page.click("#mBtns button.primary")                       # 보고서 저장
    time.sleep(1.0)
    files = glob.glob(os.path.join(REP, "*.txt"))
    check("보고서 저장됨", len(files) == 1, str(files))
    if files:
        txt = open(files[0], encoding="utf-8").read()
        check("보고서에 키·장면 없음", KEY not in txt and "base64" not in txt and "/cases/" not in txt)
        check("보고서 자료 칸", "----- 자료" in txt)
    check("닫은 뒤 넓은 창 풀림", not page.evaluate("document.getElementById('modal').classList.contains('wide')"))
    check("화면 오류 없음", not errors, str(errors[:3]))
    b.close()
print("실패 " + ", ".join(fails) if fails else "모두 통과")

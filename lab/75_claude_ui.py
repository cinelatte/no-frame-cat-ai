"""중간본 39: AI API(Claude·ChatGPT) 설정 창 시험. 시험용 서버(devserver2)를 먼저 띄운다.

    python lab/75_claude_ui.py [주소] [자료 폴더] [그림 폴더]
키는 가짜 값 — 보내기는 하지 않는다(연결 확인 제외). 자료 폴더 어디에도 키가 남지 않는지 본다.
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8775/ui2/index.html?dev&noparts&nodiag"
DATA = sys.argv[2] if len(sys.argv) > 2 else ""
OUT = sys.argv[3] if len(sys.argv) > 3 else "/tmp/nfc_cl"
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
    btn = page.locator('button[data-act="ai_claude"]')
    check("프로젝트 칸에 'Claude API 설정'", btn.count() == 1 and btn.inner_text() == "Claude API 설정")
    gb = page.locator('button[data-act="ai_openai"]')
    check("옆에 'ChatGPT API 설정'", gb.count() == 1 and gb.inner_text() == "ChatGPT API 설정")
    check("두 버튼 노캣 빨강", page.eval_on_selector('button[data-act="ai_openai"]', "e=>getComputedStyle(e).backgroundColor") == "rgb(238, 43, 63)")
    page.screenshot(path=f"{OUT}/00_panel.png", clip={"x": 1140, "y": 330, "width": 300, "height": 280})
    check("처음엔 꺼짐", "꺼짐" in page.locator("#insBody, .ins, body").first.inner_text())
    btn.click()
    page.wait_for_selector("#clKey")
    check("키 칸은 가려져 있음", page.get_attribute("#clKey", "type") == "password")
    page.screenshot(path=f"{OUT}/01_dialog.png")
    page.fill("#clKey", KEY)
    page.keyboard.press("Escape")                       # Esc = 닫기 (키 지우기가 아님)
    time.sleep(0.3)
    check("Esc는 닫기", page.locator("#modal").is_hidden())
    btn.click()
    page.wait_for_selector("#clKey")
    check("닫으면 키를 넣지 않음", "없음" in page.inner_text("#mBody"))
    page.fill("#clKey", KEY)
    if page.is_enabled("#clRem"):
        page.uncheck("#clRem")
    page.check("#clOn")
    page.fill("#clLimit", "3")
    page.click("#mBtns button.primary")                 # 저장 → 안내
    page.wait_for_function("document.querySelector('#mBody').innerText.includes('보내는 내용 안내')")
    page.screenshot(path=f"{OUT}/02_notice.png")
    page.click("#mBtns button.primary")                 # 확인하고 켜기
    page.wait_for_function("window.__nfcState.settings.claude_on === true", timeout=5000)
    check("켜짐으로 바뀜", True)
    btn.click()
    page.wait_for_selector("#clKey")
    t = page.inner_text("#mBody")
    check("키 끝 4자리만 보임", "····TEST" in t and KEY not in t, t[:120])
    check("한도 3달러", page.input_value("#clLimit") in ("3", "3.0"))
    page.screenshot(path=f"{OUT}/03_on.png")
    check("화면에 키 원문 없음", KEY not in page.content())
    page.keyboard.press("Escape")
    time.sleep(0.3)
    # ChatGPT: 키는 따로, 둘 다 묻기 고르기
    gb.click()
    page.wait_for_selector("#clKey")
    t = page.inner_text("#mBody")
    check("ChatGPT 창: 키는 따로(없음)", "ChatGPT API" in t and "없음" in t and "OpenAI" in t)
    check("ChatGPT 모델 기본 Sol", page.input_value("#clModel") == "sol")
    page.keyboard.press("Escape")
    time.sleep(0.3)
    page.select_option("#aiUse", "both")
    page.wait_for_function("window.__nfcState.settings.ai_use === 'both'", timeout=5000)
    time.sleep(0.3)
    check("둘 다 + ChatGPT 꺼짐 안내", "켜진 쪽만" in page.inner_text("body"))
    page.screenshot(path=f"{OUT}/05_both.png", clip={"x": 1140, "y": 330, "width": 300, "height": 330})
    check("화면 오류 없음", not errors, str(errors[:3]))
    b.close()

if DATA:
    for root, _d, fs in os.walk(DATA):
        for f in fs:
            with open(os.path.join(root, f), "rb") as fh:
                if KEY.encode() in fh.read():
                    fails.append("파일에 키: " + f)
    check("자료 폴더 어디에도 키 없음", not any(x.startswith("파일에 키") for x in fails))
print("실패 " + ", ".join(fails) if fails else "모두 통과")

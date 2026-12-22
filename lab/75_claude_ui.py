"""중간본 41: AI API 설정 창·켜짐 표시 시험 (가짜 AI). devserver2를 NFC_DEV_FAKE_AI=1 로 먼저 띄운다.

    python lab/75_claude_ui.py [주소] [자료 폴더] [그림 폴더]
본다: 어느 버튼을 눌러도 값이 저장되는지, 꺼져 있으면 '지금 켜기'가 나오는지, 연두색 표시, 새 모델, 한도 막대·안내, 키가 남지 않는지.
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
    time.sleep(0.8)
    st = lambda pv="claude": page.get_attribute(f'[data-aist="{pv}"]', "data-st")          # noqa: E731
    txt = lambda s: page.inner_text(s)                                                       # noqa: E731
    btn = page.locator('button[data-act="ai_claude"]')
    btn.scroll_into_view_if_needed()
    check("처음엔 꺼짐", st() == "off" and st("openai") == "off")
    btn.click()
    page.wait_for_selector("#clKey")
    check("키 칸은 가려져 있음", page.get_attribute("#clKey", "type") == "password")
    ids = page.eval_on_selector_all("#clModel option", "o=>o.map(x=>x.value)")
    check("새 모델이 목록에", all(m in ids for m in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-fable-5-2")), str(ids))
    check("키가 없을 때는 켜기 안내 없음", page.locator("#clHint").is_hidden())
    page.screenshot(path=f"{OUT}/01_first.png")
    # 지난번 문제: 한도와 키를 넣고 '연결 확인'만 누름 → 모두 저장되어야 하고, 켜라는 안내가 보여야 한다
    page.fill("#clKey", KEY)
    page.fill("#clLimit", "50")
    page.select_option("#clModel", "claude-opus-5-6")
    page.click("#mBtns button:has-text('연결 확인')")
    page.wait_for_function("document.querySelector('#clNote').innerText.includes('연결됐습니다')", timeout=10000)
    check("연결 확인이 창 안에 나옴", "Opus 5.6" in txt("#clNote") and "아직 꺼져" in txt("#clNote"), txt("#clNote"))
    check("창이 닫히지 않음", page.locator("#modal").is_visible())
    check("'지금 켜기' 안내", page.locator("#clHint").is_visible())
    check("키 끝 4자리만", "····TEST" in txt("#clKeyT") and page.input_value("#clKey") == "")
    check("새 모델이 저절로 더해짐", "claude-sonnet-6" in page.eval_on_selector_all("#clModel option", "o=>o.map(x=>x.value)")
          and "가격 미확인" in txt("#clModel"))
    page.screenshot(path=f"{OUT}/02_tested_off.png")
    page.keyboard.press("Escape")
    time.sleep(0.3)
    check("저장된 뒤라 바로 닫힘", page.locator("#modal").is_hidden())
    btn.click()
    page.wait_for_selector("#clKey")
    check("한도 50이 저장됨", float(page.input_value("#clLimit")) == 50 and "한도 $50.00" in txt("#clBar"), txt("#clBar"))
    check("모델이 저장됨", page.input_value("#clModel") == "claude-opus-5-6")
    page.click("#clNow")
    page.wait_for_selector("#clAgree:not([hidden])")
    page.screenshot(path=f"{OUT}/03_agree.png")
    page.click("#clAgreeOk")
    page.wait_for_function("window.__nfcState.settings.claude_on === true", timeout=5000)
    time.sleep(0.4)
    check("켜짐: 연두색 표시", st() == "ok" and page.locator("#clHint").is_hidden(), st())
    col = page.eval_on_selector('.aist[data-aist="claude"]', "e=>getComputedStyle(e).color")
    check("글자가 연두색", col == "rgb(166, 240, 74)", col)
    page.screenshot(path=f"{OUT}/04_on.png")
    # 저장하지 않고 닫기 → 한 번 물어봄
    page.fill("#clLimit", "70")
    page.keyboard.press("Escape")
    time.sleep(0.2)
    check("저장 안 한 변경은 닫기 전에 알림", page.locator("#modal").is_visible() and "저장하지 않은" in txt("#clNote"))
    page.click("#mBtns button.primary")
    time.sleep(0.5)
    check("저장하면 닫힘", page.locator("#modal").is_hidden())
    btn.scroll_into_view_if_needed()
    bb = btn.bounding_box()
    page.screenshot(path=f"{OUT}/05_panel.png", clip={"x": 1140, "y": max(0, bb["y"] - 150), "width": 300, "height": 230})
    check("오른쪽 칸도 켜짐", st() == "ok" and "켜짐" in txt('[data-aist="claude"]'))
    # 한도가 찼을 때: 멈춤 표시와 안내, 올리면 바로 켜짐
    btn.click()
    page.wait_for_selector("#clKey")
    page.fill("#clLimit", "0.01")
    page.click("#mBtns button.primary")
    page.wait_for_function("document.querySelector('[data-aist=\"claude\"]').dataset.st === 'limit'", timeout=5000)
    check("한도가 차면 주황 표시와 이유", "올리면 바로 이어서" in txt('[data-aiwhy="claude"]'))
    btn.click()
    page.wait_for_selector("#clKey")
    check("창에도 한도 안내", "한도를 다 썼습니다" in txt("#clBar"))
    page.screenshot(path=f"{OUT}/06_limit.png")
    page.fill("#clLimit", "100")
    page.click("#mBtns button.primary")
    page.wait_for_function("document.querySelector('[data-aist=\"claude\"]').dataset.st === 'ok'", timeout=5000)
    check("한도를 올리면 바로 이어짐", True)
    # 잘못된 키
    btn.click()
    page.wait_for_selector("#clKey")
    page.fill("#clKey", "sk-ant-BAD-0123456789abcdefBADB")
    page.click("#mBtns button:has-text('연결 확인')")
    page.wait_for_function("document.querySelector('#clNote').innerText.includes('키가 맞지 않습니다')", timeout=10000)
    check("틀린 키: 확인 필요 표시", st() == "bad", st())
    page.screenshot(path=f"{OUT}/07_bad.png")
    page.fill("#clKey", KEY)
    page.click("#mBtns button:has-text('연결 확인')")
    page.wait_for_function("document.querySelector('#clNote').innerText.includes('연결됐습니다')", timeout=10000)
    page.click("#clOn")
    page.click("#mBtns button.primary")
    page.wait_for_function("window.__nfcState.settings.claude_on === false", timeout=5000)
    time.sleep(0.2)
    check("스위치로 끄면 꺼짐, 창에 남은 안내", st() == "off" and "아직 꺼져" in txt("#clNote"))
    page.keyboard.press("Escape")
    time.sleep(0.3)
    gb = page.locator('button[data-act="ai_openai"]')
    gb.click()
    page.wait_for_selector("#clKey")
    check("ChatGPT 창: 키는 따로", "ChatGPT API" in txt("#mBody") and "없음" in txt("#clKeyT"))
    check("ChatGPT 모델 기본 Sol", page.input_value("#clModel") == "gpt-6.2-sol")
    page.keyboard.press("Escape")
    time.sleep(0.3)
    check("화면에 키 원문 없음", KEY not in page.content())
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

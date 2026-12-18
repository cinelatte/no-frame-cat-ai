"""기다리는 작업 알림 시험 (devserver2 8777, 파일 scene4·scene5, 시험 부품 /tmp/fp 를 천천히 받기 NFC_PARTS_TEST_DELAY):
# 시험 전: rm -rf ~/NoFrameCat_parts (받기 창의 기본 폴더 — 이미 있으면 바로 끝나 말풍선이 안 보임)
부품 받기 → 노캣 말풍선 'Downloading n%'(로고 아래) · 오른쪽 아래 카드 '부품 받는 중'(영상과 안 겹침) →
말풍선 누르면 사라지고 카드 열림 → 로고 누르면 다시 → 여러 작업이면 '3 tasks running' 뒤 3초마다 차례로 →
카드 닫기 → 새 큰 작업이면 다시 → 다 끝나면 'Done!' 2초 → 영상 불러오면 '컷 연결 분석 중 · n / N곳'."""
import os
import time
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8777/ui2/index.html?dev&nodiag"; OUT = "/tmp/nfc_ui_tasks"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def box(page, sel):
    return page.evaluate(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }})()")


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.wait_for_selector("#modal:not([hidden])", timeout=5000)
    page.locator("#mBtns button:has-text('받기')").click()
    page.wait_for_function("document.getElementById('bubble') && !document.getElementById('bubble').hidden && /Downloading/.test(document.getElementById('bubble').textContent)", timeout=20000)
    check("말풍선: Downloading n%", True, page.locator("#bubble").inner_text())
    lg, bu = box(page, "#logo"), box(page, "#bubble")
    check("말풍선은 로고 아래", bu[1] >= lg[3] and bu[0] < lg[2], f"logo {lg} bubble {bu}")
    page.wait_for_selector("#tcard:not([hidden])", timeout=5000)
    check("카드: 부품 받는 중", "부품 받는 중" in page.locator("#tcard").inner_text(), page.locator("#tcard").inner_text().replace("\n", " "))
    cd, vb = box(page, "#tcard"), box(page, "#vbox")
    check("카드가 영상과 안 겹침", cd[0] >= vb[2] or cd[1] >= vb[3], f"card {cd} video {vb}")
    check("카드 크기 작게 (폭 240 이하, 높이 80 이하)", cd[2] - cd[0] <= 240 and cd[3] - cd[1] <= 80, f"{cd[2]-cd[0]:.0f}×{cd[3]-cd[1]:.0f}")
    page.evaluate("window.nfc.onEvent({type: 'toast', text: '컷 체크리스트대로 작업합니다 (시험 알림)'})")
    page.wait_for_timeout(300)
    tb = box(page, "#toasts > .toast")
    cd = box(page, "#tcard")
    check("알림 창은 카드 위로 쌓임 (안 겹침)", tb[3] <= cd[1] + 1, f"toast {tb} card {cd}")
    check("아래 상태 줄의 작업 글은 없음", page.locator("#jobs").inner_text().strip() == "", page.locator("#jobs").inner_text())
    page.screenshot(path=f"{OUT}/1_download.png")
    page.locator("#bubble").click(force=True); page.wait_for_timeout(300)
    check("말풍선 누르면 사라짐", page.locator("#bubble").is_hidden())
    check("그래도 카드는 보임", page.locator("#tcard").is_visible())
    page.wait_for_timeout(1200)
    check("작업이 계속돼도 말풍선은 숨은 채", page.locator("#bubble").is_hidden())
    page.locator("#logo").click(); page.wait_for_timeout(300)
    check("로고 누르면 말풍선 다시", page.locator("#bubble").is_visible())
    page.wait_for_function("__nfcState.v.parts && __nfcState.v.parts.ok", timeout=60000)
    page.wait_for_timeout(600)
    # 여러 작업 (화면에 직접 넣어 차례 확인)
    T = [{"id": "parts", "big": True, "bubble": "Downloading 42%", "title": "부품 받는 중", "detail": "PyTorch · 1.0GB / 2.5GB", "f": 0.42, "stop": "parts"},
         {"id": "bgm", "big": True, "bubble": "Removing BGM 58%", "title": "배경음악 없애는 중", "detail": "scene5", "f": 0.58, "stop": "bgm"},
         {"id": "cutscan", "big": True, "bubble": "Analyzing cuts 3/10", "title": "컷 연결 분석 중 · 3 / 10곳", "detail": "약 2분 남음", "f": 0.3}]
    page.evaluate("t => __nfcTest.onTasks(t)", T)
    page.evaluate("__nfcState.bubI = 0"); page.evaluate("__nfcTest.onTasks(arguments[0])" if False else "1")
    page.wait_for_timeout(100)
    seen = []
    for _ in range(5):
        seen.append(page.locator("#bubble").inner_text())
        page.wait_for_timeout(3050)
    check("여러 작업: tasks running → 1 → 2 → 3 차례로", seen[:4] == ["3 tasks running", "Downloading 42%", "Removing BGM 58%", "Analyzing cuts 3/10"] or
          any(seen[k:k + 4] == ["3 tasks running", "Downloading 42%", "Removing BGM 58%", "Analyzing cuts 3/10"] for k in range(2)), " / ".join(seen))
    ct = page.locator("#tcard").inner_text()
    check("카드는 첫 큰 작업 + 다른 작업 수", "부품 받는 중" in ct and "다른 작업 2개" in ct, ct.replace("\n", " "))
    page.screenshot(path=f"{OUT}/2_multi.png")
    page.locator("#tcard [data-tc='close']").click(); page.wait_for_timeout(200)
    check("카드 닫기", page.locator("#tcard").is_hidden())
    page.evaluate("t => __nfcTest.onTasks(t)", T)
    check("같은 작업이면 닫힌 채", page.locator("#tcard").is_hidden())
    page.evaluate("t => __nfcTest.onTasks(t)", T + [{"id": "cutwork", "big": True, "bubble": "Processing cuts 1/4", "title": "컷 연결 처리 중 · 2 / 4곳", "f": 0.25}])
    check("새 큰 작업이 오면 카드 다시", page.locator("#tcard").is_visible())
    page.evaluate("__nfcTest.onTasks([])"); page.wait_for_timeout(150)
    check("다 끝나면 Done!", page.locator("#bubble").inner_text() == "Done!" and "끝났습니다" in page.locator("#tcard").inner_text())
    page.wait_for_timeout(2300)
    check("2초 뒤 둘 다 사라짐", page.locator("#bubble").is_hidden() and page.locator("#tcard").is_hidden())
    # 진짜 작업: 영상 불러오기 → 컷 연결 분석
    page.keyboard.press("Control+i")
    got = ""
    t0 = time.time()
    while time.time() - t0 < 120:
        txt = page.locator("#tcard").inner_text() if page.locator("#tcard").is_visible() else ""
        bt = page.locator("#bubble").inner_text() if page.locator("#bubble").is_visible() else ""
        if "컷 연결 분석 중" in txt:
            got = txt + " | " + bt
            break
        page.wait_for_timeout(200)
    check("영상을 불러오면 카드: 컷 연결 분석 중 · n / N곳", "/ 1곳" in got, got.replace("\n", " "))
    page.screenshot(path=f"{OUT}/3_cutscan.png")
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))

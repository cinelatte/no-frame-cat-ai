"""기다리는 작업 알림 시험 (devserver2 8777, 파일 scene4·scene5, 시험 부품 /tmp/fp 를 천천히 받기 NFC_PARTS_TEST_DELAY):
# 시험 전: rm -rf ~/NoFrameCat_parts (받기 창의 기본 폴더 — 이미 있으면 바로 끝나 말풍선이 안 보임)
부품 받기 → 노캣 말풍선 'Downloading n%'(로고 아래) · 오른쪽 아래 카드 '부품 받는 중'(영상과 안 겹침) →
말풍선 누르면 사라지고 카드 열림 → 로고 누르면 다시 → 여러 작업이면 '3 tasks running' 뒤 3초마다 차례로 →
카드 닫기 → 새 큰 작업이면 다시 → 다 끝나면 'Done!' 2초 → 영상 불러오면 컷 연결 자리마다 카드 '컷 연결 1번 · 판단 중'."""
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
    page.wait_for_selector("#tcards:not([hidden]) .tcc", timeout=5000)
    check("카드: 부품 받는 중", "부품 받는 중" in page.locator("#tcards .tcc").first.inner_text(), page.locator("#tcards").inner_text().replace("\n", " "))
    cd, vb = box(page, "#tcards"), box(page, "#vbox")
    check("카드가 영상과 안 겹침", cd[0] >= vb[2] or cd[1] >= vb[3], f"card {cd} video {vb}")
    c1 = box(page, "#tcards .tcc")
    check("카드 크기 작게 (폭 240 이하, 높이 80 이하)", c1[2] - c1[0] <= 240 and c1[3] - c1[1] <= 80, f"{c1[2]-c1[0]:.0f}×{c1[3]-c1[1]:.0f}")
    page.evaluate("window.nfc.onEvent({type: 'toast', text: '컷 체크리스트대로 작업합니다 (시험 알림)'})")
    page.wait_for_timeout(300)
    tb = box(page, "#toasts > .toast")
    cd = box(page, "#tcards")
    check("알림 창은 카드 위로 쌓임 (안 겹침)", tb[3] <= cd[1] + 1, f"toast {tb} card {cd}")
    check("아래 상태 줄의 작업 글은 없음", page.locator("#jobs").inner_text().strip() == "", page.locator("#jobs").inner_text())
    page.screenshot(path=f"{OUT}/1_download.png")
    page.locator("#bubble").click(force=True); page.wait_for_timeout(300)
    check("말풍선 누르면 사라짐", page.locator("#bubble").is_hidden())
    check("그래도 카드는 보임", page.locator("#tcards").is_visible())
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
    names = page.locator("#tcards .tcc .tct").all_inner_texts()
    check("작업마다 카드 (받은 차례 그대로 — 나중에 시작한 작업이 위)", names == ["부품 받는 중", "배경음악 없애는 중", "컷 연결 분석 중 · 3 / 10곳"], str(names))
    check("머리줄: 작업 3개 진행 중", "작업 3개 진행 중" in page.locator("#tcards .tchead").inner_text())
    page.screenshot(path=f"{OUT}/2_multi.png")
    T4 = [{"id": "cutwork", "big": True, "bubble": "Processing cuts 1/4", "title": "컷 연결 처리 중 · 2 / 4곳", "f": 0.25}] + T
    page.evaluate("t => __nfcTest.onTasks(t)", T4); page.wait_for_timeout(150)
    lst = page.evaluate("(() => { const l = document.querySelector('#tcards .tclist'); return [l.children.length, l.clientHeight, l.scrollHeight]; })()")
    check("4장이면 3장만 보이고 칸 안에서 스크롤", lst[0] == 4 and lst[2] > lst[1] + 20 and lst[1] <= 3 * 62 + 2 * 6 + 2, str(lst))
    page.locator("#tcards .tchead").click(); page.wait_for_timeout(150)
    check("내려두기: 카드 숨고 작은 줄 하나", page.locator("#tcards .tclist").is_hidden() and "작업 4개 ·" in page.locator("#tcards .tchead").inner_text(), page.locator("#tcards .tchead").inner_text())
    page.evaluate("t => __nfcTest.onTasks(t)", [{"id": "export", "big": True, "bubble": "Exporting 5%", "title": "영상 내보내는 중", "f": 0.05, "stop": "export"}] + T4)
    page.wait_for_timeout(150)
    check("내려둔 동안 새 작업: 숫자만 바뀜", page.locator("#tcards .tclist").is_hidden() and "작업 5개 ·" in page.locator("#tcards .tchead").inner_text())
    page.locator("#tcards .tchead").click(); page.wait_for_timeout(150)
    check("올리면 다시 다 보임", page.locator("#tcards .tclist").is_visible() and page.locator("#tcards .tcc").count() == 5)
    page.locator("#tcards .tcc").first.locator("[data-tc='close']").click(); page.wait_for_timeout(150)
    check("카드 하나 닫기", page.locator("#tcards .tcc").count() == 4)
    page.evaluate("t => __nfcTest.onTasks(t)", T); page.wait_for_timeout(150)
    check("끝난 작업 카드는 Done!", page.locator("#tcards .tcc.done").count() == 1 and "Done!" in page.locator("#tcards .tcc.done").inner_text())
    page.evaluate("__nfcTest.onTasks([])"); page.wait_for_timeout(150)
    check("다 끝나면 Done!", page.locator("#bubble").inner_text() == "Done!" and page.locator("#tcards .tcc.done").count() == 4)
    page.locator("#tcards .tchead").click(); page.wait_for_timeout(100)        # 내려둔 채로 끝남
    page.wait_for_timeout(2300)
    check("2초 뒤 둘 다 사라짐", page.locator("#bubble").is_hidden() and page.locator("#tcards").is_hidden())
    page.evaluate("t => __nfcTest.onTasks(t)", T[:1]); page.wait_for_timeout(150)
    check("다 끝난 뒤 다음 작업은 펼친 채로", page.locator("#tcards .tclist").is_visible())
    page.evaluate("__nfcTest.onTasks([])"); page.wait_for_timeout(2300)
    T5 = [{"id": "cut:a-b", "big": True, "title": "컷 연결 2번 · 처리 중", "detail": "scene4 → scene5 · 선명도 맞추는 중", "f": 0.6},
          {"id": "cut:b-c", "big": True, "title": "컷 연결 3번 · 처리 중", "detail": "기다리는 중", "f": 0.0},
          {"id": "cutwork", "big": False, "bubble": "Processing cuts 1/3"}]
    page.evaluate("t => __nfcTest.onTasks(t)", T5); page.wait_for_timeout(150)
    check("컷 연결은 자리마다 카드 한 장", page.locator("#tcards .tcc").count() == 2 and "작업 2개 진행 중" in page.locator("#tcards .tchead").inner_text())
    check("노캣 말풍선은 묶음 하나 (끝난 곳 수)", page.locator("#bubble").inner_text() == "Processing cuts 1/3", page.locator("#bubble").inner_text())
    page.evaluate("t => __nfcTest.onTasks(t)", [T5[1], {"id": "cutwork", "big": False, "bubble": "Processing cuts 2/3"}]); page.wait_for_timeout(150)
    check("한 자리가 끝나면 그 카드만 Done!", page.locator("#tcards .tcc.done").count() == 1 and page.locator("#bubble").inner_text() == "Processing cuts 2/3")
    page.evaluate("__nfcTest.onTasks([])"); page.wait_for_timeout(2300)
    # 진짜 작업: 영상 불러오기 → 컷 연결 분석
    page.keyboard.press("Control+i")
    got = ""
    t0 = time.time()
    while time.time() - t0 < 120:
        txt = page.locator("#tcards").inner_text() if page.locator("#tcards").is_visible() else ""
        bt = page.locator("#bubble").inner_text() if page.locator("#bubble").is_visible() else ""
        if "컷 연결 1번" in txt:
            got = txt + " | " + bt
            break
        page.wait_for_timeout(200)
    check("영상을 불러오면 카드: 컷 연결 1번 (자리마다) · 말풍선 끝난 곳 수", "컷 연결 1번" in got and ("scene4" in got or "→" in got), got.replace("\n", " "))
    page.screenshot(path=f"{OUT}/3_cutscan.png")
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))

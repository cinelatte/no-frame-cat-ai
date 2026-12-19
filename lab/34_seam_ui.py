"""컷 연결 처리 화면 시험 (컷 체크리스트에서 이어짐으로 확인한 뒤). 시험용 서버를 이어 생성한 영상 2개(scene1·2)로 띄워 두고 실행한다."""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev&noparts&nodiag"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_ui_seam"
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
    cl = b.new_page(viewport={"width": 1100, "height": 560})             # 컷 체크리스트 창 (실제로는 따로 뜨는 보통 창)
    cl.goto(page.url.split("index.html")[0] + "checklist.html?dev"); cl.wait_for_function("window.__clState")
    page.keyboard.press("Control+i")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 2", timeout=20000)
    check("불러오면 컷 연결 표시가 바로 생김", page.locator(".nfcb").count() == 1)
    # 컷 체크리스트 흐름: 표를 열어 '이어짐'으로 확인해야 방법을 시험해 적용한다
    page.wait_for_function("__nfcState.v.cl_open === true", timeout=900000); cl.wait_for_function("__clState.rows.length && __clState.rows.every(r => r.ready)", timeout=30000)     # 분석이 끝나면 컷 체크리스트가 저절로 열림
    cl.locator("select[data-i='0'][data-k='kind']").select_option("cont")
    cl.locator("#clGo").click()
    page.wait_for_selector(".nfcb.done", timeout=900000)
    time.sleep(1)
    check("확인 뒤 적용 알림", "컷 연결 정리" in page.locator("#toasts").inner_text() or "컷 체크리스트대로" in page.locator("#toasts").inner_text(),
          page.locator("#toasts").inner_text())
    page.screenshot(path=f"{OUT}/01_applied.png")
    page.locator(".nfcb").click()
    page.wait_for_selector(".nfcm", timeout=60000)
    txt = page.locator("#insBody").inner_text()
    check("눌러서 방법 순위·이유", "추천" in txt and "그냥 붙이기" in txt, txt[:200])
    check("지금 고른 방법 표시", page.locator(".nfcm.on").count() == 1)
    page.screenshot(path=f"{OUT}/02_inspector.png")
    before = page.evaluate("window.__nfcState.v.end")
    page.locator('.nfcm[data-m="plain"]').click()
    page.wait_for_function("window.__nfcState.v.seam_badges[0].method === 'plain'", timeout=30000)
    check("그냥 붙이기로 바꾸면 처음 길이", page.evaluate("window.__nfcState.v.end") >= before)
    page.keyboard.press("Control+z")
    page.wait_for_function("window.__nfcState.v.seam_badges[0].method !== 'plain'", timeout=30000)
    check("되돌리기 한 번에 돌아옴", True)
    # 처리 전 비교
    page.locator(".nfcb").click()
    page.wait_for_selector('[data-nfc="bypass"]', timeout=60000)
    page.locator('[data-nfc="bypass"]').click()
    page.wait_for_function("window.__nfcState.v.cmp && window.__nfcState.v.cmp.mode === 'ba'", timeout=10000)
    check("처리 전 비교 켜기 (비교 화면 전·후)", page.evaluate("window.__nfcState.v.bypass") is False)
    page.locator('[data-nfc="bypass"]').click()
    page.wait_for_function("window.__nfcState.v.cmp === null", timeout=10000)
    # 무음 → 같은 구간 Shift+S로 풀기
    page.evaluate("""() => { const S = window.__nfcState; S.range = { t0: S.v.frame * 10, t1: S.v.frame * 30 }; }""")
    page.keyboard.press("Shift+S")
    page.wait_for_function("window.__nfcState.v.tracks[1].clips[0].fx.some(x => x.kind === 'mute')", timeout=10000)
    page.evaluate("""() => { const S = window.__nfcState; S.range = { t0: S.v.frame * 15, t1: S.v.frame * 20 }; }""")
    page.keyboard.press("Shift+S")
    page.wait_for_function("window.__nfcState.v.undo === '무음 풀기'", timeout=10000)
    r = page.evaluate("window.__nfcState.v.tracks[1].clips[0].fx.find(x => x.kind === 'mute').p.ranges.length")
    check("무음 구간 일부를 다시 Shift+S → 그 부분만 풀림", r == 2, str(r))
    check("화면 오류 없음", not errors, str(errors[:3]))
    b.close()
print("실패:", fails or "없음")

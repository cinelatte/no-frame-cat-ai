"""진단 시험 (devserver2 8781, 파일 /tmp/dg/a.mp4·b.mp4 — 흰 번쩍·디지털 무음·튀는 소리·시작 어두운 프레임·컷 소리 끊김,
NFC_SEAM_AUTO=0, 주소 ?dev&noparts): 불러오기 질문 창(진단할 것 3가지 · 다음부터 묻지 않기, 작은 영상이면 편집 방식 없음) →
왼쪽 '진단' 탭 목록(시간 순·숫자 표시) → 누르면 그 자리로·오른쪽 자세히·적용/비교/무시 → 비교 화면(캡션·소리 고르기) →
적용(목록에서 빠짐·비교 꺼짐·Ctrl+Z로 돌아옴) → 무시(다시 진단해도 안 나옴) → 컷 연결 한 줄."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8781/ui2/index.html?dev&noparts"; OUT = "/tmp/nfc_ui_diag"; os.makedirs(OUT, exist_ok=True); fails = []
TPS = 705_600_000


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_selector("#modal:not([hidden]) [data-dck]", timeout=30000)
    check("불러오기 질문: 진단할 것 3가지, 모두 켜짐", page.locator("#mBody [data-dck]:checked").count() == 3)
    check("작은 영상이면 편집 방식은 묻지 않음", page.locator("#mBody input[name='dh']").count() == 0)
    check("다음부터 묻지 않기", page.locator("#dnoask").count() == 1)
    page.screenshot(path=f"{OUT}/1_ask.png")
    page.locator("#mBtns button:has-text('확인')").click()
    page.locator(".ptab[data-ptab='diag']").click()
    page.wait_for_function("document.querySelectorAll('#diagList [data-did]').length >= 5", timeout=60000)
    rows = page.evaluate("__nfcState.diag.rows.map(r => [r.kind, r.t0])")
    check("목록: 흰 번쩍·무음·튀는 소리·소리 끊김·어두운 프레임", {"flash", "silence", "pop", "adrop", "dark"} <= {k for k, _ in rows}, str(rows))
    check("시간 순", [t for _, t in rows] == sorted(t for _, t in rows))
    check("탭 숫자", page.locator("#diagCount").inner_text().strip() == str(len(rows)), page.locator("#diagCount").inner_text())
    check("미디어 목록은 숨김", page.locator("#poolList").is_hidden())
    page.screenshot(path=f"{OUT}/2_list.png")
    fl = page.evaluate("__nfcState.diag.rows.find(r => r.kind === 'flash')")
    page.locator(f"#diagList [data-did='{fl['id']}']").click(); page.wait_for_timeout(400)
    check("누르면 그 자리로", page.evaluate("__nfcState.pos") == fl["t0"], str(page.evaluate("__nfcState.pos")))
    check("오른쪽: 적용·비교·무시", page.locator("#insBody [data-dfix]").count() == 1 and page.locator("#insBody [data-dcmp]").count() == 1 and page.locator("#insBody [data-dign]").count() == 1,
          page.locator("#insBody").inner_text().replace("\n", " ")[:200])
    page.locator("#insBody [data-dcmp]").click(); page.wait_for_timeout(500)
    check("비교 화면 켜짐", page.evaluate("!!__nfcState.settings.compare && __nfcState.v.cmp && __nfcState.v.cmp.id") == fl["id"] and page.locator("#vwR").is_visible())
    check("비교 캡션: 고친 내용 · 소리 고르기", "그 프레임 빼기" in page.locator("#cmpCap").inner_text() and page.locator("#cmpCap [data-ear]").count() == 2 and page.locator("#cmpEmpty").is_hidden())
    check("비교 중 표시", "비교 중" in page.locator("#insBody [data-dcmp]").inner_text())
    page.locator("#cmpCap [data-ear='cmp']").click(); page.wait_for_timeout(300)
    check("수정 예시 소리로", page.evaluate("__nfcState.v.cmp.ear") == "cmp")
    check("진단 제안: 왼쪽 지금 편집, 오른쪽 제안 적용", page.evaluate("document.getElementById('vbox').getBoundingClientRect().right <= document.getElementById('vbox2').getBoundingClientRect().left + 1"))
    page.screenshot(path=f"{OUT}/3_compare.png")
    end0 = page.evaluate("__nfcState.v.end")
    page.locator("#insBody [data-dfix]").click(); page.wait_for_timeout(600)
    check("적용: 1프레임 짧아짐", end0 - page.evaluate("__nfcState.v.end") == TPS // 24)
    check("적용: 목록에서 빠지고 비교 꺼짐", page.locator(f"#diagList [data-did='{fl['id']}']").count() == 0 and page.evaluate("__nfcState.v.cmp") is None and page.locator("#cmpEmpty").is_visible())
    page.keyboard.press("Control+z"); page.wait_for_timeout(700)
    check("Ctrl+Z: 되돌리기 한 번으로 돌아옴", page.evaluate("__nfcState.v.end") == end0 and page.locator(f"#diagList [data-did='{fl['id']}']").count() == 1)
    pop = page.evaluate("__nfcState.diag.rows.find(r => r.kind === 'pop')")
    page.locator(f"#diagList [data-did='{pop['id']}']").click(); page.wait_for_timeout(300)
    check("튀는 소리: 고침 두 가지", page.locator("#insBody [data-dfix]").count() == 2)
    page.locator("#insBody [data-dign]").click(); page.wait_for_timeout(600)
    check("무시: 목록에서 빠짐", page.locator(f"#diagList [data-did='{pop['id']}']").count() == 0)
    page.evaluate("__nfcTest.api.diag_answer({video: true, deform: true, audio: true}, null, true)"); page.wait_for_timeout(800)
    check("다시 진단해도 무시한 것은 안 나옴", page.locator(f"#diagList [data-did='{pop['id']}']").count() == 0)
    page.evaluate("__nfcState.v.seam_total = 3; __nfcState.v.seam_pending = 1; __nfcTest.renderDiag()")
    check("컷 연결 한 줄", "컷 연결 3곳" in page.locator("#diagList .seamrow").inner_text())
    # 큰 영상: 편집 방식도 묻는다
    page.evaluate("void __nfcTest.diagAsk({ids: [], big: true, checks: {video: true, deform: false, audio: true}, ask: true, heavy: 'light'})")
    page.wait_for_selector("#modal:not([hidden]) input[name='dh']", timeout=3000)
    check("큰 영상이면 편집 방식(가벼운 사본/원본 그대로)", page.locator("#mBody input[name='dh']").count() == 2 and page.locator("#mBody [data-dck='deform']:checked").count() == 0)
    page.screenshot(path=f"{OUT}/4_ask_big.png")
    page.locator("#mBody input[name='dh'][value='orig']").check(); page.locator("#dnoask").check()
    page.locator("#mBtns button:has-text('확인')").click(); page.wait_for_timeout(600)
    st = page.evaluate("__nfcTest.api.diag_list().then(r => r.settings)")
    check("답 저장: 원본 그대로 · 묻지 않기 · 모양 변형 끔", st["heavy"] == "orig" and st["ask"] is False and st["checks"]["deform"] is False, str(st))
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

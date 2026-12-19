"""색감만 맞추기 화면 시험 (devserver2 8774, 파일 cut2·cut3):
cut2를 기준으로 정하고 cut3 우클릭 → 색감만 맞추기 → 패널에 방식·색 차이·색감/선명도 막대·비교 버튼."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8774/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_color"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def fx(page):
    return page.evaluate("""() => { for (const t of __nfcState.v.tracks) for (const c of t.clips)
        { const x = (c.fx || []).find(f => f.kind === 'color_match'); if (x) return x.p; } return null; }""")


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    cl = b.new_page(viewport={"width": 1100, "height": 560})             # 컷 체크리스트 창 (실제로는 따로 뜨는 보통 창)
    cl.goto(page.url.split("index.html")[0] + "checklist.html?dev"); cl.wait_for_function("window.__clState")
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.cl_open === true", timeout=900000); cl.wait_for_function("__clState.rows.length && __clState.rows.every(r => r.ready)", timeout=30000); page.wait_for_timeout(400)
    clips = page.locator(".lane[data-kind=video] .clip")
    print("clip names", page.locator(".clip").all_inner_texts()[:6], flush=True)
    check("영상 클립 둘", clips.count() >= 2, str(clips.count()))
    clips.nth(0).click(button="right"); page.locator("#ctxmenu button:has-text('색감 기준으로')").click()
    clips.nth(1).click(button="right")
    item = page.locator("#ctxmenu button:has-text('색감만 맞추기')")
    check("기준을 정하면 맞출 클립 메뉴에 '색감만 맞추기'", item.count() == 1)
    item.click(); page.wait_for_timeout(1500); page.screenshot(path=f"{OUT}/0_clicked.png")
    page.wait_for_function("""() => { for (const t of __nfcState.v.tracks) for (const c of t.clips)
        if ((c.fx || []).some(f => f.kind === 'color_match')) return true; return false; }""", timeout=300000)
    page.wait_for_timeout(800)
    toast = page.locator(".toast:has-text('색감 맞춤')").all_inner_texts()
    check("알림: 방식·색 차이·선명도", bool(toast) and "영역별" in toast[0] and "→" in toast[0] and "선명도" in toast[0], (toast or [""])[0][:120])
    clips.nth(1).click(); page.wait_for_timeout(600)
    ins = page.locator("#insBody").inner_text()
    check("패널: 방식과 색 차이", "영역별" in ins and "색 차이" in ins, ins[:200].replace("\n", " "))
    check("패널: 색감·선명도 막대", page.locator("[data-cmstr]").count() == 1 and page.locator("[data-cmshp]").count() == 1)
    check("선명도 막대 켜짐 (차이가 큼)", not page.locator("[data-cmshp]").is_disabled())
    page.screenshot(path=f"{OUT}/1_panel.png")
    s = page.locator("[data-cmshp]"); s.fill("40"); s.dispatch_event("change"); page.wait_for_timeout(800)
    check("선명도 40% 저장", abs((fx(page) or {}).get("sharp", 0) - 0.4) < 1e-6, str(fx(page) and fx(page).get("sharp")))
    s = page.locator("[data-cmstr]"); s.fill("70"); s.dispatch_event("change"); page.wait_for_timeout(800)
    check("색감 70% 저장 (선명도는 그대로)", fx(page) and abs(fx(page)["strength"] - 0.7) < 1e-6 and abs(fx(page)["sharp"] - 0.4) < 1e-6)
    page.locator("[data-cmba]").click(); page.wait_for_timeout(600)
    check("비교 버튼: 비교 화면에 맞추기 전 모습 (왼쪽은 그대로)", page.evaluate("__nfcState.v.cmp && __nfcState.v.cmp.mode") == "ba" and page.evaluate("__nfcState.v.bypass") is False)
    page.locator("[data-cmba]").click(); page.wait_for_timeout(600)
    check("다시 누르면 비교 화면 끔", page.evaluate("__nfcState.v.cmp") is None)
    page.keyboard.press("Control+z"); page.wait_for_timeout(600)
    check("Ctrl+Z: 색감 70% 되돌림", fx(page) and abs(fx(page)["strength"] - 1.0) < 1e-6)
    page.screenshot(path=f"{OUT}/2_after.png")
    check("화면 오류 없음", not errors, "; ".join(errors)[:200])
    b.close()
print("결과:", "모두 통과" if not fails else f"실패 {len(fails)}: {fails}")

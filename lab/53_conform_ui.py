"""프레임 정리 알림 화면 시험: scene4·scene5를 불러오면 알림이 뜨고, 미디어 목록 설명과 속성 창 설명이 보이는지."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8771/ui2/index.html?dev&nodiag"; OUT = "/tmp/nfc_ui_conform"; os.makedirs(OUT, exist_ok=True); fails = []
def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok: fails.append(name)
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    t = page.wait_for_selector(".toast:has-text('프레임 정리')", timeout=120000)
    txt = t.inner_text(); check("불러올 때 알림", "복사 프레임 30장" in txt and "다섯 장 중 한 장" in txt, txt)
    page.screenshot(path=f"{OUT}/1_toast.png")
    tip = page.locator(".mitem").nth(1).get_attribute("title") or ""
    check("미디어 목록 설명", "복사 프레임 30장" in tip, tip.split("\n")[1] if "\n" in tip else tip)
    cid = page.evaluate("(() => { const t = window.__nfcState.v.tracks.find(t => t.kind === 'video'); return t.clips[1].id; })()")
    page.locator(f".clip[data-cid='{cid}']").first.click(); page.wait_for_timeout(500)
    ins = page.locator("#insBody, .ins, #inspector").first.inner_text()
    check("속성 창 설명 (영상 클립)", "실제로는 24fps로 만든 영상" in ins, ins[ins.find("프레임 정리"):][:120].replace("\n", " "))
    aid = page.evaluate("(() => { const t = window.__nfcState.v.tracks.find(t => t.kind === 'audio'); return t.clips[1].id; })()")
    page.locator(f".clip[data-cid='{aid}']").first.click(); page.wait_for_timeout(500)
    ins2 = page.locator("#insBody, .ins, #inspector").first.inner_text()
    check("소리 클립에는 설명 없음", "프레임 정리" not in ins2)
    page.screenshot(path=f"{OUT}/2_inspector.png")
    check("화면 오류 없음", not errors, "; ".join(errors))
    b.close()
print("실패:", fails if fails else "없음")

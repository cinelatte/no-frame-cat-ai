"""소리 손질(NO BGM CAT 통합) 화면 시험 (devserver2 8776, 파일 scene4 하나, NFC_NBC_FAKE=1 — 분리는 흉내,
NFC_PARTS_MANIFEST=/tmp/fp/manifest.json — 64_make_parts.py 의 시험 부품을 8790 에서, NFC_DEV_FOLDER=/tmp/fpr4):
처음 실행 → 부품 받기 창(나중에) → 소리 클립 우클릭 → 배경음악 없애기 → 부품 받기 창(폴더 바꾸기 → 받기) → '부품 대기' → 'BGM 없음' 배지 · 속성의 소리 손질(더 강하게) → 파형 위 끌기 = 이 트랙만의 구간 →
비슷한 배경 소리로 채우기 → 확대 파형에서 구간 → 무음 → 목록에서 지우기 → 되돌리기 → 영상 우클릭(이 영상 소리)."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8776/ui2/index.html?dev&nodiag"; OUT = "/tmp/nfc_ui_sound"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


AUD = "() => __nfcState.v.tracks.find(t => t.kind === 'audio').clips[0]"
FX = f"() => {{ const c = ({AUD})(); return (c.fx || []).map(f => [f.kind, JSON.stringify(f.p)]); }}"
ST = f"() => {{ const c = ({AUD})(); const s = (__nfcState.v.sound || {{}})[c.id]; return s ? s.state : ''; }}"

with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.wait_for_selector("#modal:not([hidden])", timeout=5000)
    body = page.locator("#mBody").inner_text()
    check("처음 실행: 부품 받기 창 (받을 양·폴더)", "부품 받기" in body and "NoFrameCat_parts" in body, body.replace("\n", " ")[:160])
    page.locator("#mBtns button:has-text('나중에')").click()
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'audio' && t.clips.length)", timeout=60000)
    page.wait_for_selector(".clip.a canvas.wave", timeout=60000, state="attached")
    a = page.locator(".clip.a").first
    bb = a.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] * 0.5, bb["y"] + 8, button="right")
    items = page.locator("#ctxmenu").inner_text()
    check("소리 클립 우클릭: 배경음악 없애기·소리 손질", "배경음악 없애기" in items and "소리 손질" in items, items.replace("\n", " / "))
    page.locator("#ctxmenu >> text=배경음악 없애기").first.click()
    page.wait_for_selector("#modal:not([hidden])", timeout=5000)
    check("부품이 없으면 받기 창이 다시 뜸", "부품 받기" in page.locator("#mBody").inner_text())
    page.locator("#ppick").click(); page.wait_for_timeout(400)
    check("폴더 바꾸기", page.locator("#ppath").inner_text() == "/tmp/fpr4/NoFrameCat_parts", page.locator("#ppath").inner_text())
    page.wait_for_selector(".clip.a .sbadge", timeout=10000, state="attached")
    check("받기 전: '부품 대기' 배지", page.locator(".clip.a .sbadge").inner_text() == "부품 대기", page.locator(".clip.a .sbadge").inner_text())
    page.locator("#mBtns button:has-text('받기')").click()
    page.wait_for_function("__nfcState.v.parts && __nfcState.v.parts.ok", timeout=60000)
    check("부품을 다 받음 (고른 폴더)", os.path.exists("/tmp/fpr4/NoFrameCat_parts/installed.json"))
    page.wait_for_selector(".toast:has-text('부품을 다 받았습니다')", timeout=10000)
    page.wait_for_function(f"({ST})() === 'done'", timeout=120000)
    page.wait_for_timeout(800)
    check("끝나면 'BGM 없음'", page.locator(".clip.a .sbadge").inner_text() == "BGM 없음")
    fx = page.evaluate(FX)
    check("효과: nobgm (기본 세기)", fx and fx[0][0] == "nobgm" and '"strong":false' in fx[0][1], str(fx))
    wk = page.evaluate("document.querySelector('.clip.a canvas.wave').dataset.media")
    check("파형이 손질한 소리의 것으로 바뀜", wk.startswith("s:"), wk)
    page.screenshot(path=f"{OUT}/1_done.png")
    # 속성: 소리 손질
    page.mouse.click(bb["x"] + bb["width"] * 0.5, bb["y"] + 8)
    page.wait_for_selector("#sndBox", timeout=5000)
    check("속성에 소리 손질 · 배경음악 없애기 켜짐", page.locator("#sndBox input[data-snd='on']").is_checked())
    page.locator("#sndBox button[data-sndw='1']").click()
    page.wait_for_function(f"({FX})().some(f => f[0] === 'nobgm' && f[1].includes('\"strong\":true'))", timeout=5000)
    page.wait_for_function(f"({ST})() === 'done'", timeout=120000)
    check("더 강하게 → 다시 손질해 끝남", page.evaluate(ST) == "done")
    page.locator("#sndBox input[data-snd='voice']").check()
    page.wait_for_function(f"({FX})().some(f => f[0] === 'nobgm' && f[1].includes('\"voice\":true'))", timeout=5000)
    check("대사만 남기기 켬", True)
    # 눈금자 Shift+끌기 → 이 트랙만의 구간 → 채우기
    bb = page.locator(".clip.a").first.bounding_box()
    y = page.locator("#ruler").bounding_box()["y"] + 10          # 소리 클립을 고른 채 눈금자를 Shift+끌기
    page.keyboard.down("Shift")
    page.mouse.move(bb["x"] + bb["width"] * 0.20, y); page.mouse.down()
    page.mouse.move(bb["x"] + bb["width"] * 0.30, y, steps=6); page.mouse.up(); page.keyboard.up("Shift")
    rng = page.evaluate("__nfcState.range || null") if page.evaluate("'range' in window.__nfcState") else None
    title = page.locator("#insTitle").inner_text()
    check("눈금자 Shift+끌기 = 소리 트랙 하나의 구간", "고른 구간 · " in title, title)
    check("구간 표시가 그 트랙 높이만", page.evaluate("document.getElementById('range').classList.contains('one')"))
    vfx = page.evaluate("(__nfcState.v.tracks.find(t => t.kind === 'video').clips[0].fx || []).length")
    page.locator("#insBody button[data-act='fillRange']").click()
    page.wait_for_function(f"({FX})().some(f => f[0] === 'fill')", timeout=5000)
    check("채우기 구간이 소리 클립에만", page.evaluate("(__nfcState.v.tracks.find(t => t.kind === 'video').clips[0].fx || []).length") == vfx)
    page.wait_for_selector(".clip.a .fr", timeout=5000)
    check("타임라인에 채운 구간 표시", page.locator(".clip.a .fr").count() == 1)
    page.wait_for_function(f"({ST})() === 'done'", timeout=120000)
    # 확대 파형에서 구간 → 무음
    page.mouse.click(bb["x"] + bb["width"] * 0.6, bb["y"] + 8)
    page.wait_for_selector("#sndWave", timeout=5000)
    check("확대 파형에 목록 1줄 (배경 소리)", page.locator("#sndBox .fl").count() == 1)
    wv = page.locator("#sndWave").bounding_box()
    page.mouse.move(wv["x"] + wv["width"] * 0.6, wv["y"] + 40); page.mouse.down()
    page.mouse.move(wv["x"] + wv["width"] * 0.7, wv["y"] + 40, steps=5); page.mouse.up()
    check("구간을 고르면 버튼이 켜짐", not page.locator("#sndBox button[data-sndf='mute']").is_disabled())
    page.mouse.move(wv["x"] + wv["width"] * 0.5, wv["y"] + 40); page.mouse.wheel(0, -300); page.wait_for_timeout(200)
    zoom = page.evaluate("(() => { const c = (" + AUD + ")(); return c.dur / (window.__nfcState.sw.v1 - window.__nfcState.sw.v0); })()") if page.evaluate("'sw' in window.__nfcState") else None
    page.locator("#sndBox button[data-sndf='mute']").click()
    page.wait_for_function(f"({FX})().some(f => f[0] === 'mute')", timeout=5000)
    page.wait_for_timeout(300)
    check("확대 파형 → 무음 (목록 2줄)", page.locator("#sndBox .fl").count() == 2, str(page.evaluate(FX)))
    page.screenshot(path=f"{OUT}/2_inspector.png")
    page.locator("#sndBox [data-sndx^='fill']").click()
    page.wait_for_function(f"!({FX})().some(f => f[0] === 'fill')", timeout=5000)
    check("목록에서 채우기 지우기", True)
    page.keyboard.press("Control+z"); page.wait_for_function(f"({FX})().some(f => f[0] === 'fill')", timeout=5000)
    check("되돌리기로 채우기 다시", True)
    # 영상 우클릭
    v = page.locator(".clip.v").first.bounding_box()
    page.mouse.click(v["x"] + v["width"] * 0.5, v["y"] + v["height"] * 0.5, button="right")
    items = page.locator("#ctxmenu").inner_text()
    check("영상 우클릭: 이 영상 소리 배경음악 없애기 끄기", "이 영상 소리: 배경음악 없애기 끄기" in items, items.replace("\n", " / "))
    page.locator("#ctxmenu >> text=이 영상 소리: 배경음악 없애기 끄기").click()
    page.wait_for_function(f"!({FX})().some(f => f[0] === 'nobgm')", timeout=5000)
    page.wait_for_timeout(500)
    check("끄면 배지가 '채움' (채우기만 남음)", page.locator(".clip.a .sbadge").inner_text() in ("채움", "대기") or "%" in page.locator(".clip.a .sbadge").inner_text(),
          page.locator(".clip.a .sbadge").inner_text())
    # 메뉴바 수정 메뉴
    page.locator('.mtop[data-menu="modify"]').dispatch_event("mousedown"); page.wait_for_timeout(200)
    mi = page.locator("#menuPop").inner_text()
    check("수정 메뉴에 배경음악 없애기·구간 채우기", "배경음악 없애기" in mi and "구간을 배경 소리로 채우기" in mi)
    page.keyboard.press("Escape")
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))

"""확대 파형·크게 여는 소리 편집 시험 (devserver2 8778, 파일 scene4 하나, 주소 ?dev&noparts):
오른쪽 확대 파형 버튼(+ − 전체)·스크롤 막대·Shift+휠 · 자세한 파형(확대하면 따로 받음) · 버튼 한 줄 ·
무음 구간은 흐린 파형 + 가운데 납작한 선 · 채우기 만드는 중 빗금 → 결과는 주황 · 크게 열기 → 같은 보기 · 구간 고르기 → 무음 · Esc 닫기."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8778/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_wave"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


AUD = "__nfcState.v.tracks.find(t => t.kind === 'audio').clips[0]"
SPAN = "(__nfcState.sw.v1 - __nfcState.sw.v0)"
PIX = """(([id, fx, fy]) => { const cv = document.getElementById(id); const g = cv.getContext('2d');
  const x = Math.round(cv.width * fx), y = Math.round(cv.height * fy); const d = g.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2], d[3]]; })"""

with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_selector(".clip.a canvas.wave", timeout=60000, state="attached")
    bb = page.locator(".clip.a").first.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] * 0.5, bb["y"] + 8)
    page.wait_for_selector("#sndWave", timeout=5000)
    full = page.evaluate(f"{AUD}.dur")
    check("처음은 전체 보기", abs(page.evaluate(SPAN) - full) < 2, page.locator("#sndBox .swzv").inner_text())
    rows = [page.locator(f"#sndBox .btnRow button:nth-child({i})").bounding_box()["height"] for i in (1, 2, 3)]
    check("구간 버튼 글씨 한 줄", max(rows) < 32 and page.locator("#sndBox [data-sndf='play']").inner_text() == "▶ 듣기", str(rows))
    page.locator("#sndBox [data-swz='in']").click(); page.locator("#sndBox [data-swz='in']").click(); page.wait_for_timeout(200)
    check("+ 두 번 = 4배", abs(full / page.evaluate(SPAN) - 4) < 0.05, page.locator("#sndBox .swzv").inner_text())
    v0 = page.evaluate("__nfcState.sw.v0")
    page.locator("#sndWave").scroll_into_view_if_needed()
    wv = page.locator("#sndWave").bounding_box()
    page.mouse.move(wv["x"] + wv["width"] / 2, wv["y"] + 40)
    page.keyboard.down("Shift"); page.mouse.wheel(0, 200); page.keyboard.up("Shift"); page.wait_for_timeout(150)
    check("Shift+휠로 좌우로", page.evaluate("__nfcState.sw.v0") > v0)
    page.locator("#sndBox .sbar").scroll_into_view_if_needed()
    sb = page.locator("#sndBox .sbar").bounding_box()
    page.mouse.click(sb["x"] + 2, sb["y"] + sb["height"] / 2); page.wait_for_timeout(150)
    check("스크롤 막대 왼쪽 끝을 누르면 처음으로", page.evaluate(f"__nfcState.sw.v0 - {AUD}.src_in") < 1)
    page.locator("#sndWave").scroll_into_view_if_needed(); wv = page.locator("#sndWave").bounding_box()
    for _ in range(14):
        page.mouse.move(wv["x"] + wv["width"] * 0.3, wv["y"] + 40); page.mouse.wheel(0, -300)
    page.wait_for_timeout(500)
    ms = page.evaluate(f"{SPAN} / __nfcState.v.tps * 1000 / document.getElementById('sndWave').width")
    check("가장 크게: 1칸 0.5ms", abs(ms - 0.5) < 0.05, f"{ms:.3f}ms/칸")
    page.wait_for_function("__nfcState.wdet && __nfcState.wdet.sndWave && __nfcState.wdet.sndWave.ok", timeout=10000)
    check("확대하면 자세한 파형을 받아 그림", page.evaluate("__nfcState.wdet.sndWave.mn.length") == page.evaluate("document.getElementById('sndWave').width"))
    page.locator("#sndBox [data-swz='all']").click(); page.wait_for_timeout(200)
    check("전체 버튼", abs(page.evaluate(SPAN) - full) < 2)
    # 무음 구간 그리기
    page.locator("#sndWave").scroll_into_view_if_needed(); wv = page.locator("#sndWave").bounding_box()
    page.mouse.move(wv["x"] + wv["width"] * 0.40, wv["y"] + 40); page.mouse.down()
    page.mouse.move(wv["x"] + wv["width"] * 0.60, wv["y"] + 40, steps=5); page.mouse.up()
    page.locator("#sndBox [data-sndf='mute']").click()
    page.wait_for_function(f"({AUD}.fx || []).some(f => f.kind === 'mute')", timeout=5000); page.wait_for_timeout(600)
    mid = page.evaluate(PIX, ["sndWave", 0.5, 0.5])
    top = page.evaluate(PIX, ["sndWave", 0.46, 0.25])          # 0.5는 재생 위치 선
    check("무음: 가운데 납작한 선 (밝음)", mid[0] > 150 and mid[1] > 150, str(mid))
    out = page.evaluate(PIX, ["sndWave", 0.2, 0.5])
    check("무음 구간 파형은 흐림 (밖보다 어두움)", sum(top[:3]) < sum(out[:3]) or top[3] < 200, f"in {top} out {out}")
    page.screenshot(path=f"{OUT}/1_panel.png")
    # 크게 열기
    page.locator("#sndBox [data-act='bigOpen']").click()
    page.wait_for_selector("#bigWave", timeout=3000)
    bw, vb = page.locator("#bigSnd").bounding_box(), page.evaluate("(() => { const r = document.getElementById('vbox').getBoundingClientRect(); return r.bottom; })()")
    check("크게 열기: 타임라인 자리 (영상 아래)", bw["y"] >= vb - 1 and bw["width"] > 1200, f"{bw}")
    page.locator("#bigSnd [data-swz='in']").click(); page.wait_for_timeout(150)
    check("크게 연 화면과 오른쪽이 같은 보기", page.locator("#bigSnd .swzv").inner_text() == page.locator("#sndBox .swzv").inner_text(), page.locator("#bigSnd .swzv").inner_text())
    g = page.locator("#bigWave").bounding_box()
    page.mouse.move(g["x"] + g["width"] * 0.1, g["y"] + 30); page.mouse.down()
    page.mouse.move(g["x"] + g["width"] * 0.2, g["y"] + 30, steps=5); page.mouse.up()
    check("구간을 고르면 시각 표시", "~" in page.locator("#bsRange").inner_text(), page.locator("#bsRange").inner_text())
    page.locator("#bigSnd [data-sndf='fill']").click()
    page.wait_for_function(f"({AUD}.fx || []).some(f => f.kind === 'fill')", timeout=5000)
    page.wait_for_timeout(300)
    page.screenshot(path=f"{OUT}/2_big.png")
    page.wait_for_function(f"(__nfcState.v.sound[{AUD}.id] || {{}}).state === 'done'", timeout=60000); page.wait_for_timeout(1200)
    page.screenshot(path=f"{OUT}/3_big_done.png")
    check("채우기 끝나면 표시가 바뀜 (빗금 없음)", page.locator(".clip.a .fr.pend").count() == 0)
    page.keyboard.press("Escape"); page.wait_for_timeout(200)
    check("Esc로 닫기", page.locator("#bigSnd").count() == 0)
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))

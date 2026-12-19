"""비교 화면 시험 (devserver2 8782, 파일 scene4·5·6, NFC_SEAM_AUTO=0, 주소 ?dev&noparts&nodiag,
NFC_DEV_SAVE=/tmp/nfcdev_cmp/비교.nfcp): 비교 켜기 → 전·후/기준 고르기 → 기준: 앞 컷 끝·뒤 컷 처음(재생 위치를 따라 바뀜)·저장한 기준(저장·지우기) →
색감 맞춤이 걸린 클립을 고르면 그 맞춤의 기준 컷으로 자동 → '맞추기 전과 비교'는 비교 화면 전·후 → 다른 클립을 골라도 그대로."""
import os
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8782/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_cmp"; SAVE = "/tmp/nfcdev_cmp/비교.nfcp"; os.makedirs(OUT, exist_ok=True); fails = []
TPS = 705_600_000


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def seek(page, sec):
    page.evaluate(f"__nfcTest.api.seek({int(sec * TPS)}).then(() => {{ __nfcState.pos = {int(sec * TPS)}; }})")
    page.wait_for_timeout(150)
    page.evaluate("document.dispatchEvent(new Event('x'))")


with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.tracks.some(t => t.clips.length >= 3)", timeout=30000)
    if page.locator("#bCompare").get_attribute("class") is None or "on" not in (page.locator("#bCompare").get_attribute("class") or ""):
        page.locator("#bCompare").click()
    page.wait_for_timeout(300)
    check("비교 켜면 왼쪽에 비교 화면(안내), 오른쪽에 지금 편집", page.locator("#vwR").is_visible() and page.locator("#cmpEmpty").is_visible()
          and page.evaluate("document.getElementById('vbox2').getBoundingClientRect().right <= document.getElementById('vbox').getBoundingClientRect().left + 1"))
    page.evaluate(f"__nfcState.pos = {int(1 * TPS)}; __nfcTest.api.seek({int(1 * TPS)}); __nfcTest.apply({{ok: true}})")
    page.locator("#cmpCap [data-cmode='ref']").click()
    page.wait_for_function("document.getElementById('cmpRefMsg').textContent.includes('앞 컷이 없습니다')", timeout=10000)
    check("컷 1에서 앞 컷 끝: 가운데에 크게 안내", page.locator("#cmpRefMsg").is_visible() and "뒤 컷 처음" in page.locator("#cmpRefMsg").inner_text())
    page.screenshot(path=f"{OUT}/1b_nocut.png")
    page.locator("#cmpCap [data-cmode='ref']").click(); page.wait_for_timeout(300)
    check("캡션에 전·후 / 기준", page.locator("#cmpCap [data-cmode]").count() == 2)
    page.screenshot(path=f"{OUT}/1_on.png")
    # 기준: 앞 컷 끝
    page.locator("#cmpCap [data-cmode='ref']").click(); page.wait_for_timeout(400)
    check("기준 보기 (처음엔 앞 컷 끝)", page.evaluate("__nfcState.v.cmp && __nfcState.v.cmp.mode") == "ref" and page.locator("#cmpRef").input_value() == "prev")
    page.locator("#tlScroll, #timeline").first.click(position={"x": 5, "y": 5}) if False else None
    page.evaluate(f"__nfcState.pos = {int(7 * TPS)}; __nfcTest.api.seek({int(7 * TPS)}); __nfcTest.apply({{ok: true}})")
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('scene4')", timeout=10000)
    check("컷 2에서: 앞 컷 끝 = scene4 그림", page.evaluate("document.getElementById('cmpImg').src.startsWith('data:image/jpeg')") and not page.locator("#cmpImg").is_hidden())
    check("기준 그림은 왼쪽 화면, 지금 편집은 오른쪽 (재생 화면과 겹치지 않음)", page.evaluate("(() => { const a = document.getElementById('cmpImg').getBoundingClientRect(), v = document.getElementById('vbox').getBoundingClientRect(); return a.right <= v.left + 1; })()"))
    check("기준 그림도 지금 편집 화면과 같은 크기 (맞춤 여백 6%)", page.evaluate("""(() => { const b = document.getElementById('vbox').getBoundingClientRect(), im = document.getElementById('cmpImg').getBoundingClientRect();
        const fit = 0.94 * Math.min((b.width - 2) / 1920, (b.height - 2) / 1080); return Math.abs(im.width - 1920 * fit) < 1.5 && Math.abs(im.height - 1080 * fit) < 1.5; })()"""),
          page.evaluate("JSON.stringify([document.getElementById('vbox').getBoundingClientRect(), document.getElementById('cmpImg').getBoundingClientRect()])"))
    check("두 화면 크기·높이가 같음", page.evaluate("(() => { const a = document.getElementById('vbox').getBoundingClientRect(), b = document.getElementById('vbox2').getBoundingClientRect(); return Math.abs(a.width - b.width) < 1 && Math.abs(a.height - b.height) < 1 && Math.abs(a.top - b.top) < 1; })()"),
          page.evaluate("JSON.stringify([document.getElementById('vbox').getBoundingClientRect(), document.getElementById('vbox2').getBoundingClientRect()])"))
    page.screenshot(path=f"{OUT}/2_ref_prev.png")
    page.evaluate(f"__nfcState.pos = {int(12 * TPS)}; __nfcTest.api.seek({int(12 * TPS)}); __nfcTest.apply({{ok: true}})")
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('scene5')", timeout=10000)
    check("재생 위치를 컷 3으로 옮기면 기준도 scene5로", True)
    page.locator("#cmpRef").select_option("next"); page.wait_for_timeout(300)
    page.wait_for_function("document.getElementById('cmpRefMsg').textContent.includes('뒤 컷')", timeout=10000)
    check("뒤 컷 처음: 마지막 컷이면 가운데에 크게 '뒤 컷이 없습니다'", "뒤 컷이 없습니다" in page.locator("#cmpRefMsg").inner_text() and page.locator("#cmpRefMsg").is_visible(), page.locator("#cmpRefMsg").inner_text())
    page.evaluate(f"__nfcState.pos = {int(7 * TPS)}; __nfcTest.api.seek({int(7 * TPS)}); __nfcTest.apply({{ok: true}})")
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('scene6')", timeout=10000)
    check("컷 2에서 뒤 컷 처음 = scene6", True)
    # 저장한 기준
    page.locator("#cmpCap [data-refsave]").click()
    page.wait_for_function("__nfcState.refs.length === 1", timeout=10000)
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('저장한 기준')", timeout=10000)
    check("＋ 저장: 저장한 기준 1장, 그것을 보여 줌", page.locator("#cmpRef option").count() == 3 and page.locator("#cmpCap [data-refdel]").count() == 1)
    page.evaluate(f"__nfcState.pos = {int(12 * TPS)}; __nfcTest.api.seek({int(12 * TPS)}); __nfcTest.apply({{ok: true}})"); page.wait_for_timeout(500)
    check("저장한 기준은 재생 위치를 옮겨도 그대로", "저장한 기준" in page.locator("#cmpRefLbl").inner_text())
    saved = page.evaluate("__nfcState.v.cmp.ref")
    page.evaluate("__nfcTest.api.save(false).then(r => __nfcTest.apply(r))"); page.wait_for_timeout(800)
    page.evaluate("__nfcTest.api.new_project().then(r => __nfcTest.apply(r))"); page.wait_for_timeout(800)
    check("새 프로젝트: 앞 프로젝트의 저장한 기준은 목록에 없음 (앞 컷 끝으로)", page.evaluate("__nfcState.refs.length") == 0
          and page.locator("#cmpRef option").count() == 2 and page.evaluate("__nfcState.v.cmp && __nfcState.v.cmp.ref") == "prev")
    page.evaluate(f"__nfcTest.api.open_project({SAVE!r}).then(r => __nfcTest.apply(r))")
    page.wait_for_function("__nfcState.refs.length === 1", timeout=10000)
    check("그 프로젝트를 다시 열면 저장한 기준이 저절로 목록에", page.locator("#cmpRef option").count() == 3)
    page.locator("#cmpRef").select_option(saved); page.wait_for_timeout(300)
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('저장한 기준')", timeout=10000)
    check("저장한 기준을 고르면 그 그림", page.locator("#cmpCap [data-refdel]").count() == 1)
    page.locator("#cmpCap [data-refdel]").click(); page.wait_for_timeout(500)
    check("지우기: 앞 컷 끝으로 돌아옴", page.evaluate("__nfcState.refs.length") == 0 and page.locator("#cmpRef").input_value() == "prev")
    # 전·후
    page.locator("#cmpCap [data-cmode='ba']").click(); page.wait_for_timeout(400)
    check("전·후: 처리 전 · 소리 고르기 · 그림 숨김", page.evaluate("__nfcState.v.cmp.mode") == "ba" and page.locator("#cmpCap [data-ear]").count() == 2 and page.locator("#cmpRefBox").is_hidden())
    check("소리 버튼 이름: 왼쪽 소리 / 오른쪽 소리", "왼쪽 소리" in page.locator("#cmpCap").inner_text() and "오른쪽 소리" in page.locator("#cmpCap").inner_text())
    sty = page.evaluate("""(() => { const bs = [...document.querySelectorAll('#cmpCap .ears button')];
        const on = bs.find(b => b.classList.contains('on')), off = bs.find(b => !b.classList.contains('on'));
        if (!on || !off) return null; const a = getComputedStyle(on), z = getComputedStyle(off);
        return [a.backgroundColor, z.backgroundColor, a.fontWeight, a.color, z.color]; })()""")
    check("소리 버튼: 듣는 쪽이 한눈에 (빨간 바탕·굵은 글, 다른 쪽은 바탕 없음)", bool(sty) and sty[0] != sty[1] and sty[1] in ("rgba(0, 0, 0, 0)", "transparent") and int(sty[2]) >= 700 and sty[3] != sty[4], str(sty))
    page.screenshot(path=f"{OUT}/ears.png", clip={"x": 300, "y": 80, "width": 1300, "height": 60})
    check("전·후: 왼쪽 소리 = 처리 전, 오른쪽 소리 = 지금 편집", page.locator("#cmpCap .ears button").nth(0).get_attribute("data-ear") == "cmp" and page.locator("#cmpCap .ears button").nth(1).get_attribute("data-ear") == "main")
    page.screenshot(path=f"{OUT}/3_ba.png")
    page.locator("#cmpCap [data-cmode='ba']").click(); page.wait_for_timeout(400)
    check("같은 보기를 다시 누르면 꺼짐", page.evaluate("__nfcState.v.cmp") is None)
    # 색감 맞춤이 걸린 클립 → 자동 기준
    ids = page.evaluate("__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => [c.id, c.media, c.src_in, c.dur])")
    c0, c2 = ids[0], ids[2]
    fx = {"kind": "color_match", "id": "colormatch", "on": True, "p": {"ck": "x", "strength": 1.0, "sharp": 1.0, "ref": "scene4_1080.mp4",
          "info": {"method": "시험"}, "src": {"ref": c0[1], "rr": [c0[2], c0[2] + c0[3]], "tr": [0, 1]}}}
    page.evaluate(f"__nfcTest.api.do('set_fx', {{clip_id: '{c2[0]}', fx: {__import__('json').dumps(fx)}}}).then(r => __nfcTest.apply(r))")
    page.wait_for_timeout(500)
    page.locator(f".clip.v[data-cid='{c2[0]}']").first.click(); page.wait_for_timeout(800)
    check("색감 맞춤 창이 열리면 기준 비교가 자동으로", page.evaluate("__nfcState.v.cmp && __nfcState.v.cmp.ref") == "match:" + c2[0], str(page.evaluate("__nfcState.v.cmp")))
    page.wait_for_function("document.getElementById('cmpRefLbl').textContent.includes('색감 맞춤 기준')", timeout=10000)
    check("기준 = 그 맞춤의 기준 컷 (scene4)", "scene4" in page.locator("#cmpRefLbl").inner_text(), page.locator("#cmpRefLbl").inner_text())
    page.screenshot(path=f"{OUT}/4_auto.png")
    page.locator("#insBody [data-cmba]").click(); page.wait_for_timeout(400)
    check("'맞추기 전과 비교'는 비교 화면 전·후", page.evaluate("__nfcState.v.cmp.mode") == "ba" and page.evaluate("__nfcState.v.bypass") is False)
    check("버튼이 '비교 화면 끄기'로", "비교 화면 끄기" in page.locator("#insBody [data-cmba]").inner_text())
    page.locator(f".clip.v[data-cid='{c0[0]}']").first.click(); page.wait_for_timeout(500)
    check("다른 클립을 골라도 비교는 그대로", page.evaluate("__nfcState.v.cmp && __nfcState.v.cmp.mode") == "ba")
    check("화면 오류 없음", not errors, "; ".join(errors[:3]))
    b.close()
print("실패:", fails if fails else "없음")

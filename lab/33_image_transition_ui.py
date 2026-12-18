"""이미지 놓자마자 보이기·이미지 전환 화면 시험. 시험용 서버를 영상 2개 + 이미지 1개로 띄워 두고 실행한다.

    python lab/33_image_transition_ui.py [주소] [그림 저장 폴더]
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev&nodiag"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_imgtr"
os.makedirs(OUT, exist_ok=True)
fails = []


def bbox(page, sel):
    """다시 그려지는 중이면 잠깐 기다렸다가 다시 잰다 (미리보기 그림·소리 모양이 늦게 와서 타임라인이 다시 그려짐)."""
    for _ in range(20):
        b = page.locator(sel).bounding_box()
        if b:
            return b
        time.sleep(0.1)
    return page.locator(sel).bounding_box()


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def tracks(page):
    return page.evaluate("""() => { const S = window.__nfcState, F = S.v.frame;
      return S.v.tracks.map(t => [t.id, t.kind, t.clips.map(c => [c.id, c.start / F, c.dur / F, c.media])]); }""")


def seams(page):
    return page.evaluate("window.__nfcState.v.seams.map(s => [s.kind, s.left, s.right, s.pre / window.__nfcState.v.frame, s.post / window.__nfcState.v.frame])")


def drop_tr(page, kind, x, lane_box):
    sb = page.locator("#scroller").bounding_box()
    page.drag_and_drop(f'.tritem[data-kind="{kind}"]', "#scroller",
                       target_position={"x": x - sb["x"], "y": lane_box["y"] + lane_box["height"] / 2 - sb["y"]})
    time.sleep(0.5)


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1600, "height": 950})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_function("window.__nfcState.v.media.length === 3", timeout=30000)
    page.wait_for_selector('.lane[data-tid="v1"] .clip', timeout=10000)
    time.sleep(1.0)
    page.keyboard.press("Shift+Z")
    time.sleep(0.3)
    im = page.evaluate("window.__nfcState.v.media.find(m => m.kind === 'image').id")
    sb = page.locator("#scroller").bounding_box()
    lb = page.locator('.lane[data-tid="v1"]').bounding_box()
    v1 = tracks(page)[0][2]
    c0 = bbox(page, f'.clip[data-cid="{v1[0][0]}"]')

    # 1) 타임라인 영상 위에 놓으면 바로 골라지고 가운데 화면에 보임
    page.drag_and_drop(f'.mitem[data-mid="{im}"]', "#scroller",
                       target_position={"x": c0["x"] + 30 - sb["x"], "y": lb["y"] + lb["height"] / 2 - sb["y"]})
    page.wait_for_function("window.__nfcState.v.tracks.length === 3", timeout=8000)
    A = tracks(page)[2][2][0]
    time.sleep(0.6)
    check("놓은 이미지가 바로 골라짐", page.evaluate("[...window.__nfcState.sel]") == [A[0]])
    check("놓자마자 가운데 화면에 이미지가 보임", page.locator(f'#stage .simg[data-cid="{A[0]}"]').count() == 1)
    page.screenshot(path=f"{OUT}/01_dropped.png")

    # 같은 트랙에 바로 뒤에 붙여 하나 더 (B): 화면 끝 경계에 놓기
    la = bbox(page, f'.clip[data-cid="{A[0]}"]')
    ilane = page.locator(f'.lane[data-tid="{tracks(page)[2][0]}"]').bounding_box()
    page.drag_and_drop(f'.mitem[data-mid="{im}"]', "#scroller",
                       target_position={"x": la["x"] + la["width"] + 1 - sb["x"], "y": ilane["y"] + ilane["height"] / 2 - sb["y"]})
    page.wait_for_function("window.__nfcState.v.tracks.reduce((n, t) => n + t.clips.length, 0) >= 7", timeout=8000)
    time.sleep(0.4)
    tr2 = tracks(page)[2][2]
    check("이미지 트랙 빈자리에 하나 더 (붙어서)", len(tr2) == 2 and tr2[1][1] == tr2[0][1] + tr2[0][2], str(tr2))
    B = tr2[1]

    # 2) 전환 탭: 이미지 맨 앞에 페이드, 이미지 둘 사이에 디졸브
    page.keyboard.press("Escape")
    page.locator('.ptab[data-ptab="tr"]').click()
    la = bbox(page, f'.clip[data-cid="{A[0]}"]')
    drop_tr(page, "tr_black", la["x"] + 3, ilane)
    s = seams(page)
    check("이미지 맨 앞에 놓기: 페이드 인", any(x[1] == "" and x[2] == A[0] for x in s), str(s))
    drop_tr(page, "tr_dissolve", la["x"] + la["width"], ilane)
    s = seams(page)
    check("이미지 둘 사이에 놓기: 디졸브", any(x[0] == "tr_dissolve" and x[1] == A[0] and x[2] == B[0] for x in s), str(s))
    page.keyboard.press("Delete")
    time.sleep(0.4)
    check("이미지 전환도 Delete로 지우기", not any(x[0] == "tr_dissolve" for x in seams(page)), str(seams(page)))
    page.keyboard.press("Control+z")
    time.sleep(0.4)

    # 3) 정지 화면에서 투명도: 페이드 인 시작 무렵은 흐림
    page.keyboard.press("Escape")
    a_start = A[1]
    page.evaluate(f"window.__nfcState.sel = new Set(['{A[0]}'])")
    page.locator("#tc").click()
    page.keyboard.type(f"{int(a_start) + 3}")
    page.keyboard.press("Enter")
    time.sleep(0.6)
    page.locator(".ptab[data-ptab='media']").click()
    page.keyboard.press("Escape")
    time.sleep(0.6)
    stage_on = page.locator("#stage").is_visible()
    pend = page.evaluate("window.__nfcState.compPending.some(([a, b]) => a <= window.__nfcState.pos && window.__nfcState.pos < b)")
    if pend:
        check("합성 전 구간에서 멈추면 정지 화면에 이미지가 보임 (고르지 않아도)", stage_on)
    else:
        print("참고: 합성이 이미 끝나 정지 화면 시험은 건너뜀")
    if stage_on:
        op = page.evaluate(f"getComputedStyle(document.querySelector('#stage .simg[data-cid=\"{A[0]}\"]')).opacity")
        check("페이드 인 시작 무렵은 흐리게", float(op) < 0.5, op)
    page.screenshot(path=f"{OUT}/02_fade.png")
    check("화면 스크립트 오류 없음", not errors, "; ".join(errors))
    b.close()

print("실패:", ", ".join(fails) if fails else "없음")

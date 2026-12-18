"""전환·이미지 클립 화면 시험. 시험용 서버(devserver2)를 영상 2개 + 이미지 1개로 띄워 두고 실행한다.

    python lab/31_transition_ui.py [주소] [그림 저장 폴더]
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev&nodiag"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_tr"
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


def seams(page):
    return page.evaluate("window.__nfcState.v.seams.map(s => [s.kind, s.left, s.right, s.pre / window.__nfcState.v.frame, s.post / window.__nfcState.v.frame])")


def vclips(page):
    return page.evaluate("window.__nfcState.v.tracks.find(t => t.kind === 'video').clips.map(c => [c.id, c.start / window.__nfcState.v.frame, c.dur / window.__nfcState.v.frame, c.media])")


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_function("window.__nfcState.v.tracks.find(t => t.kind === 'video').clips.length === 3", timeout=30000)
    page.wait_for_selector('.lane[data-tid="v1"] .clip', timeout=10000)
    time.sleep(1.0)
    vc = vclips(page)
    kinds = page.evaluate("window.__nfcState.v.media.map(m => m.kind)")
    check("이미지 불러오기: 영상 2 + 이미지 1", sorted(kinds) == ["image", "video", "video"], str(kinds))
    img = [c for c in vc if page.evaluate(f"window.__nfcState.v.media.find(m => m.id === '{c[3]}').kind") == "image"][0]
    check("이미지 클립 처음 5초", img[2] == 120, str(img))
    check("이미지에는 소리 클립이 없음", page.evaluate("window.__nfcState.v.tracks.find(t => t.kind === 'audio').clips.length") == 2)
    check("미디어 칸에 '이미지' 표시", page.locator(".mitem .badge", has_text="이미지").count() == 1)
    page.keyboard.press("Shift+Z")
    time.sleep(0.3)

    # 전환 탭
    page.locator('.ptab[data-ptab="tr"]').click()
    check("전환 탭: 효과 3개", page.locator(".tritem").count() == 3)
    check("전환 탭에서는 미디어 목록이 숨음", not page.locator("#poolList").is_visible())
    page.locator('.tritem[data-kind="tr_dissolve"]').hover()
    time.sleep(0.8)
    page.screenshot(path=f"{OUT}/01_tab.png")

    # 두 클립 사이에 끌어다 놓기
    a, bb = vc[0], vc[1]
    box = bbox(page, f'.clip[data-cid="{a[0]}"]')
    lane = page.locator('.lane[data-kind="video"]').first.bounding_box()
    edge_x = box["x"] + box["width"]
    page.drag_and_drop('.tritem[data-kind="tr_dissolve"]', "#scroller",
                       target_position={"x": edge_x + 6 - page.locator("#scroller").bounding_box()["x"],
                                        "y": lane["y"] + lane["height"] / 2 - page.locator("#scroller").bounding_box()["y"]})
    page.wait_for_function("window.__nfcState.v.seams.length === 1", timeout=5000)
    s = seams(page)
    check("끌어 놓기: 두 클립 사이에 디졸브 1초 (반반)", s[0][0] == "tr_dissolve" and s[0][1] == a[0] and s[0][2] == bb[0] and s[0][3:] == [12, 12], str(s))
    check("노란 영역 보임 (고른 상태)", page.locator(".trband.sel").count() == 1)
    page.screenshot(path=f"{OUT}/02_dropped.png")

    # 오른쪽 끝을 끌어 뒤쪽을 늘이기
    bh = page.locator(".trband .bh.r").bounding_box()
    page.mouse.move(bh["x"] + 3, bh["y"] + bh["height"] / 2)
    page.mouse.down()
    page.mouse.move(bh["x"] + 3 + 40, bh["y"] + bh["height"] / 2, steps=6)
    page.screenshot(path=f"{OUT}/03_dragging.png")
    page.mouse.up()
    page.wait_for_function("window.__nfcState.v.seams[0].post / window.__nfcState.v.frame > 12", timeout=5000)
    s2 = seams(page)
    check("오른쪽 끝 끌기: 양쪽이 같이 길어짐 (캠타시아)", s2[0][3] > 12 and s2[0][3] == s2[0][4], str(s2))
    # 왼쪽 끝을 끌어 앞쪽 줄이기
    bh = page.locator(".trband .bh.l").bounding_box()
    page.mouse.move(bh["x"] + 3, bh["y"] + bh["height"] / 2)
    page.mouse.down()
    page.mouse.move(bh["x"] + 3 + 15, bh["y"] + bh["height"] / 2, steps=4)
    page.mouse.up()
    time.sleep(0.4)
    s3 = seams(page)
    check("왼쪽 끝 끌기: 양쪽이 같이 짧아짐", s3[0][3] < s2[0][3] and s3[0][3] == s3[0][4], str(s3))

    # 다른 효과를 같은 자리에 놓으면 효과만 바뀜
    page.drag_and_drop('.tritem[data-kind="tr_white"]', "#scroller",
                       target_position={"x": edge_x + 2 - page.locator("#scroller").bounding_box()["x"],
                                        "y": lane["y"] + lane["height"] / 2 - page.locator("#scroller").bounding_box()["y"]})
    time.sleep(0.5)
    s4 = seams(page)
    check("같은 자리에 다른 효과: 길이 그대로, 효과만 바뀜", len(s4) == 1 and s4[0][0] == "tr_white" and s4[0][3:] == s3[0][3:], str(s4))

    # 마지막 클립 맨 뒤 → 페이드 아웃
    last = vc[-1]
    lb = bbox(page, f'.clip[data-cid="{last[0]}"]')
    page.drag_and_drop('.tritem[data-kind="tr_black"]', "#scroller",
                       target_position={"x": lb["x"] + lb["width"] - 4 - page.locator("#scroller").bounding_box()["x"],
                                        "y": lane["y"] + lane["height"] / 2 - page.locator("#scroller").bounding_box()["y"]})
    time.sleep(0.5)
    s5 = seams(page)
    fo = [x for x in s5 if x[2] == ""]
    check("맨 뒤에 놓기: 페이드 아웃 1초", fo and fo[0][0] == "tr_black" and fo[0][3:] == [24, 0], str(s5))

    # 놓자마자 Delete → 지워짐 (전에는 왼쪽 탭을 보고 있어서 안 지워졌음)
    n_before = len(seams(page))
    first = vc[0]
    fb = bbox(page, f'.clip[data-cid="{first[0]}"]')
    page.drag_and_drop('.tritem[data-kind="tr_black"]', "#scroller",
                       target_position={"x": fb["x"] + 4 - page.locator("#scroller").bounding_box()["x"],
                                        "y": lane["y"] + lane["height"] / 2 - page.locator("#scroller").bounding_box()["y"]})
    page.wait_for_function(f"window.__nfcState.v.seams.length === {n_before + 1}", timeout=5000)
    page.keyboard.press("Delete")
    time.sleep(0.5)
    check("전환을 놓자마자 Delete로 지우기", len(seams(page)) == n_before, str(seams(page)))
    # 우클릭 → 전환 지우기
    page.locator(".trband").first.click(button="right")
    page.locator("#ctxmenu button", has_text="전환 지우기").click()
    time.sleep(0.5)
    check("우클릭 메뉴로 전환 지우기", len(seams(page)) == n_before - 1, str(seams(page)))
    page.keyboard.press("Control+z")
    time.sleep(0.4)

    # 고르고 Delete → 지워짐, Ctrl+Z → 돌아옴
    page.locator(".trband").first.click()
    page.keyboard.press("Delete")
    time.sleep(0.4)
    check("노란 영역 고르고 Delete로 지우기", len(seams(page)) == 1, str(seams(page)))
    page.keyboard.press("Control+z")
    time.sleep(0.4)
    check("지운 전환 되돌리기", len(seams(page)) == 2)

    # 이미지 클립 끝을 끌어 길이 늘이기
    page.locator('.ptab[data-ptab="media"]').click()
    vc = vclips(page)
    img = [c for c in vc if c[3] == img[3]][0]
    ib = bbox(page, f'.clip[data-cid="{img[0]}"]')
    page.mouse.move(ib["x"] + ib["width"] - 3, ib["y"] + 20)
    page.mouse.down()
    page.mouse.move(ib["x"] + ib["width"] - 3 + 120, ib["y"] + 20, steps=8)
    page.mouse.up()
    time.sleep(0.5)
    img2 = [c for c in vclips(page) if c[0] == img[0]][0]
    check("이미지 끝 끌어 길게", img2[2] > 120, str(img2))

    # Ctrl+D: 재생 위치에서 가까운 경계에 디졸브 (흰 화면 전환이 있던 자리 → 디졸브로 바뀜)
    page.locator("#tc").click()
    page.keyboard.type("5:00")
    page.keyboard.press("Enter")
    time.sleep(0.3)
    page.keyboard.press("Escape")
    page.keyboard.press("Control+d")
    time.sleep(0.5)
    s6 = seams(page)
    check("Ctrl+D: 재생 위치 경계를 디졸브로", any(x[0] == "tr_dissolve" and x[1] == a[0] and x[2] == bb[0] for x in s6), str(s6))
    page.screenshot(path=f"{OUT}/04_final.png")
    check("화면 스크립트 오류 없음", not errors, "; ".join(errors))
    b.close()

print("실패:", ", ".join(fails) if fails else "없음")

"""새 편집 화면(ui2) 조작 시험. 시험용 서버(devserver2)를 먼저 띄워 두고 실행한다.

    python lab/30_editor_ui.py [주소] [그림 저장 폴더]
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_ui2"
os.makedirs(OUT, exist_ok=True)
fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def st(page):
    return page.evaluate("""() => { const S = window.__nfcState; return {
      clips: S.v.tracks.map(t => [t.id, t.clips.map(c => [c.id, c.start / S.v.frame, c.dur / S.v.frame, c.src_in / S.v.frame])]),
      end: S.v.end / S.v.frame, pos: S.pos / S.v.frame, sel: [...S.sel], range: S.range && [S.range.t0 / S.v.frame, S.range.t1 / S.v.frame],
      dirty: S.v.dirty, undo: S.v.undo, name: S.v.name, path: S.v.path, theme: document.documentElement.dataset.theme }; }""")


def clip_box(page, cid):
    return page.locator(f'.clip[data-cid="{cid}"]').bounding_box()


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.screenshot(path=f"{OUT}/01_start.png")
    check("처음 화면: 환영 안내", page.locator("#welcome").is_visible())

    # 불러오기 (Ctrl+I → 시험용 서버가 파일 두 개를 돌려준다)
    page.keyboard.press("Control+i")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 2", timeout=20000)
    time.sleep(1.5)
    s = st(page)
    check("불러오기: 이름 순서로 영상 2개 + 소리 2개", [len(c) for _, c in s["clips"]] == [2, 2], str(s["clips"]))
    v1 = s["clips"][0][1]
    names = page.locator(".clip.v .cn").all_inner_texts()
    check("불러오기: 파일 이름 순서", names == sorted(names), str(names))
    page.keyboard.press("Shift+Z")
    time.sleep(0.3)
    page.screenshot(path=f"{OUT}/02_imported.png")

    # 재생 위치 옮기고 S로 나누기 (아무것도 안 골랐으면 모든 트랙)
    page.locator("#tc").click()
    page.keyboard.type("2:00")
    page.keyboard.press("Enter")
    time.sleep(0.2)
    check("시간 입력: 2초 0프레임으로 이동", st(page)["pos"] == 48, str(st(page)["pos"]))
    page.keyboard.press("s")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 3")
    s = st(page)
    check("S: 모든 트랙 나누기", [len(c) for _, c in s["clips"]] == [3, 3])

    # 클립 고르고 Delete (빈자리)
    second = s["clips"][0][1][1][0]
    page.locator(f'.clip[data-cid="{second}"] .cn').click(force=True)
    check("클릭: 클립 고르기 + 속성 패널", page.locator("#insTitle").inner_text() == "영상 클립")
    page.screenshot(path=f"{OUT}/03_selected.png")
    page.keyboard.press("Delete")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 2")
    s = st(page)
    check("Delete: 클립과 그 소리만 지우고 빈자리", [len(c) for _, c in s["clips"]] == [2, 2] and s["clips"][0][1][1][1] > 48)
    page.keyboard.press("Control+z")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 3")
    check("Ctrl+Z: 되돌리기", True)

    # Ctrl+Delete: 지우고 당겨 붙이기 + 알림
    s = st(page)
    second = s["clips"][0][1][1][0]
    page.locator(f'.clip[data-cid="{second}"] .cn').click(force=True)
    page.keyboard.press("Control+Delete")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 2")
    s = st(page)
    check("Ctrl+Delete: 당겨 붙이기", s["clips"][0][1][1][1] == 48, str(s["clips"][0][1]))
    page.keyboard.press("Control+z")
    page.wait_for_function("window.__nfcState.v.tracks[0].clips.length === 3")

    # 가장자리 끌어 다듬기: 첫 클립 끝을 왼쪽으로 1초쯤
    s = st(page)
    first = s["clips"][0][1][0][0]
    box = clip_box(page, first)
    pps = page.evaluate("window.__nfcState.pps")
    page.mouse.move(box["x"] + box["width"] - 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 2 - pps * 1.0, box["y"] + box["height"] / 2, steps=8)
    page.screenshot(path=f"{OUT}/04_trimming.png")
    page.mouse.up()
    time.sleep(0.4)
    s = st(page)
    d = s["clips"][0][1][0][2]
    check("끌어 다듬기: 첫 클립이 약 1초 짧아짐", 20 <= d <= 28, f"길이 {d}프레임")
    check("끌어 다듬기: 연결된 소리도 함께", s["clips"][1][1][0][2] == d)
    gap_after = s["clips"][0][1][1][1] - (s["clips"][0][1][0][1] + d)
    check("끌어 다듬기(보통): 빈자리가 생김", gap_after > 0)

    # 클립 끌어 옮기기: 둘째 클립을 왼쪽으로 → 자석으로 첫 클립 끝에 붙음
    second = s["clips"][0][1][1][0]
    box = clip_box(page, second)
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 - pps * gap_after / 24 - 3, box["y"] + 20, steps=10)
    page.mouse.up()
    time.sleep(0.4)
    s = st(page)
    check("끌어 옮기기 + 자석: 빈자리 없이 붙음", s["clips"][0][1][1][1] == s["clips"][0][1][0][1] + s["clips"][0][1][0][2], str(s["clips"][0][1][:2]))

    # 빈 곳 끌어 구간 고르기 → Shift+S 무음
    lane = page.locator('.lane[data-kind="audio"]').bounding_box()
    endx = page.locator(".clip.a").last.bounding_box()
    y = lane["y"] + lane["height"] / 2
    page.mouse.move(endx["x"] + endx["width"] + 40, y)
    page.mouse.down()
    page.mouse.move(endx["x"] + endx["width"] - pps * 2, y, steps=6)
    page.mouse.up()
    s = st(page)
    check("빈 곳 끌기: 구간 고르기", s["range"] is not None and s["range"][1] - s["range"][0] > 24, str(s["range"]))
    page.screenshot(path=f"{OUT}/05_range.png")
    page.keyboard.press("Shift+S")
    time.sleep(0.4)
    check("Shift+S: 구간 무음 표시", page.locator(".clip.a .mr").count() >= 1)
    page.keyboard.press("Escape")

    # 프레임 이동 · 편집점 이동
    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    time.sleep(0.2)
    check("→ 두 번: 2프레임", st(page)["pos"] == 2, str(st(page)["pos"]))
    page.keyboard.press("ArrowDown")
    time.sleep(0.2)
    check("↓: 다음 편집점", st(page)["pos"] == st(page)["clips"][0][1][0][2], str(st(page)["pos"]))

    # 표시(M)
    page.keyboard.press("m")
    page.wait_for_function("document.querySelectorAll('.marker').length === 1")
    check("M: 표시 남기기", True)

    # 저장 → 이름 반영, 저장 표시 사라짐
    page.keyboard.press("Control+s")
    page.wait_for_function("window.__nfcState.v.path !== ''", timeout=10000)
    s = st(page)
    check("Ctrl+S: 저장", s["name"] == "영화" and not s["dirty"], f"{s['name']} {s['dirty']}")
    check("저장 파일이 생김", os.path.exists("/tmp/nfcdev_save/영화.nfcp"))

    # 테마 바꾸기
    page.locator("#bTheme").click()
    time.sleep(0.2)
    check("테마: 밝게", st(page)["theme"] == "light")
    page.screenshot(path=f"{OUT}/06_light.png")
    page.locator("#bTheme").click()

    # 비교 화면
    page.locator("#bCompare").click()
    time.sleep(0.2)
    check("비교 켜기: 오른쪽 화면", page.locator("#vwR").is_visible())
    page.screenshot(path=f"{OUT}/07_compare.png")
    page.locator("#bCompare").click()

    # 확대
    pps0 = page.evaluate("window.__nfcState.pps")
    page.keyboard.press("Control+=")
    check("Ctrl+=: 넓게", page.evaluate("window.__nfcState.pps") > pps0)

    # 재생 (시험용 재생기: 시계로 움직임)
    page.keyboard.press("Home")
    page.keyboard.press("Space")
    time.sleep(1.2)
    page.keyboard.press("Space")
    time.sleep(0.2)
    pos = st(page)["pos"]
    check("Space: 재생하면 재생 위치가 움직임", 15 <= pos <= 40, f"{pos}프레임")

    check("화면 스크립트 오류 없음", not errors, "; ".join(errors))
    page.screenshot(path=f"{OUT}/08_final.png")
    b.close()

print("\n실패: " + (", ".join(fails) if fails else "없음"))
sys.exit(1 if fails else 0)

"""새 편집 화면(ui2) 조작 시험. 시험용 서버(devserver2)를 먼저 띄워 두고 실행한다.

    python lab/30_editor_ui.py [주소] [그림 저장 폴더]
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev&noparts&nodiag"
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

    # 빈 곳 끌어 여러 클립 묶어 고르기 → 함께 옮기기
    page.keyboard.press("Shift+Z")
    time.sleep(0.3)
    pps = page.evaluate("window.__nfcState.pps")
    s = st(page)
    lane = page.locator('.lane[data-kind="video"]').bounding_box()
    alane = page.locator('.lane[data-kind="audio"]').bounding_box()
    c2 = clip_box(page, s["clips"][0][1][1][0])
    page.mouse.move(c2["x"] + 5, alane["y"] - 30)       # 트랙은 아래에서부터 쌓이므로 맨 위 트랙 위 빈 곳에서
    page.mouse.down()
    page.mouse.move(page.viewport_size["width"] - 40, lane["y"] + lane["height"] - 10, steps=8)
    page.screenshot(path=f"{OUT}/05_box.png")
    page.mouse.up()
    s = st(page)
    check("빈 곳 끌기: 여러 클립 묶어 고르기", len(s["sel"]) >= 4, f"{len(s['sel'])}개")
    before = [c[1] for c in s["clips"][0][1]]
    tb = clip_box(page, s["clips"][0][1][-1][0])                          # 가장자리(길이 조절)가 아닌 가운데를 잡는다
    page.mouse.move(tb["x"] + tb["width"] / 2, tb["y"] + 12)
    page.mouse.down()
    page.mouse.move(tb["x"] + tb["width"] / 2 + pps * 1.0, tb["y"] + 12, steps=8)
    page.mouse.up()
    time.sleep(0.4)
    after = [c[1] for c in st(page)["clips"][0][1]]
    moved = [b - a for a, b in zip(before, after)]
    check("묶어 고른 클립 함께 옮기기", moved[0] == 0 and len(set(moved[1:])) == 1 and moved[1] > 0, str(moved))
    page.keyboard.press("Control+z")
    time.sleep(0.3)

    # 클립을 다른 클립 위에 놓기: 끼워 넣기(밀어내기)
    page.keyboard.press("Escape")
    s = st(page)
    v = s["clips"][0][1]
    last, first = v[-1], v[0]
    lb = clip_box(page, last[0])
    fb = clip_box(page, first[0])
    page.mouse.move(lb["x"] + 8, lb["y"] + 30)
    page.mouse.down()
    page.mouse.move(fb["x"] + 8, fb["y"] + 30, steps=12)                   # 첫 클립 앞쪽에 놓기
    page.screenshot(path=f"{OUT}/05b_push.png")
    page.mouse.up()
    time.sleep(0.5)
    s2 = st(page)
    v2 = s2["clips"][0][1]
    gaps = sum(b[1] - (a[1] + a[2]) for a, b in zip(v, v[1:]))
    check("다른 클립 위에 놓기: 맨 앞에 끼워 넣고 뒤를 밈",
          v2[0][0] == last[0] and v2[0][1] == 0 and all(b[1] == a[1] + a[2] for a, b in zip(v2, v2[1:])) and s2["end"] == s["end"] - gaps,
          f"{[(c[0][-3:], c[1]) for c in v2]} 끝 {s2['end']} / {s['end']} 빈자리 {gaps}")
    page.keyboard.press("Control+z")
    time.sleep(0.3)

    # 미디어 고르고 N: 재생 위치에서 갈라 끼우기
    page.keyboard.press("Home")
    for _ in range(12):
        page.keyboard.press("ArrowRight")
    n0 = len(st(page)["clips"][0][1])
    page.locator(".mitem").first.click()
    page.keyboard.press("n")
    page.wait_for_function(f"window.__nfcState.v.tracks[0].clips.length === {n0 + 2}")
    s = st(page)
    check("N: 재생 위치(12프레임)에서 갈라 끼우기", s["clips"][0][1][1][1] == 12, str(s["clips"][0][1][:3]))
    page.keyboard.press("Control+z")
    time.sleep(0.3)

    # Shift+눈금자 끌기로 구간 → Shift+S 무음
    rb = page.locator("#ruler").bounding_box()
    endx = page.locator(".clip.a").last.bounding_box()
    page.keyboard.down("Shift")
    page.mouse.move(endx["x"] + endx["width"] - pps * 2, rb["y"] + 10)
    page.mouse.down()
    page.mouse.move(endx["x"] + endx["width"] - 3, rb["y"] + 10, steps=6)
    page.mouse.up()
    page.keyboard.up("Shift")
    s = st(page)
    check("Shift+눈금자 끌기: 구간 고르기", s["range"] is not None and s["range"][1] - s["range"][0] > 24, str(s["range"]))
    page.screenshot(path=f"{OUT}/05c_range.png")
    page.keyboard.press("Shift+S")
    time.sleep(0.4)
    check("Shift+S: 구간 무음 표시", page.locator(".clip.a .mr").count() >= 1)
    page.keyboard.press("Escape")

    # 파형 · 로고 · 이름
    page.wait_for_function("document.querySelectorAll('canvas.wave').length > 0", timeout=20000)
    check("소리 파형이 그려짐", page.locator("canvas.wave").count() >= 2)
    check("새 노캣 로고", page.locator("#logo svg .pawL").count() == 1)
    check("이름: 미디어", page.locator('#pool .ptab[data-ptab="media"]').inner_text().startswith("미디어"))

    # 프레임 이동 · 편집점 이동
    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    time.sleep(0.2)
    check("→ 두 번: 2프레임", st(page)["pos"] == 2, str(st(page)["pos"]))
    page.keyboard.press("ArrowDown")
    time.sleep(0.2)
    s = st(page)
    first_edge = min(c[1] + c[2] for c in s["clips"][0][1] + s["clips"][1][1] if c[1] + c[2] > 2) if False else None
    edges = sorted({x for _, cl in s["clips"] for c in cl for x in (c[1], c[1] + c[2])} | {0, s["end"]})
    check("↓: 다음 편집점", s["pos"] == next(e for e in edges if e > 2), f"{s['pos']} / {edges[:5]}")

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

    # 화면은 짙은 흑연색 하나 (밝은 화면 바꿈은 없앰) · 맨 위 글자 메뉴
    check("밝은 화면 바꿈 단추 없음 · 흑연색", page.locator("#bTheme").count() == 0 and st(page)["theme"] == "dark")
    page.locator('.mtop[data-menu="file"]').dispatch_event("mousedown"); time.sleep(0.2)
    items = page.locator("#menuPop .mi .ml").all_inner_texts()
    check("파일 메뉴: 새 프로젝트·열기·저장·불러오기", all(x in items for x in ("새 프로젝트", "열기…", "저장", "영상 불러오기…")), str(items))
    page.locator('.mtop[data-menu="view"]').hover(); time.sleep(0.2)
    check("메뉴 위로 옮기면 그 메뉴가 펼쳐짐", "비교 화면" in page.locator("#menuPop").inner_text())
    page.keyboard.press("Escape"); time.sleep(0.1)
    check("Esc: 메뉴 닫힘", page.locator("#menuPop").is_hidden())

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

    # 트랙 추가·지우기
    page.locator("#addA").click()
    page.wait_for_function("window.__nfcState.v.tracks.length === 3")
    page.locator('.thead').first.hover()                   # 새 트랙은 맨 위에 생긴다
    page.locator('.thead').first.locator('button.del').click()
    page.wait_for_function("window.__nfcState.v.tracks.length === 2")
    check("빈 트랙 지우기", True)
    page.locator('.thead[data-tid="a1"]').hover()
    page.locator('.thead[data-tid="a1"] button.del').click()
    time.sleep(0.4)
    check("마지막 소리 트랙은 지우지 않음", len(page.evaluate("window.__nfcState.v.tracks")) == 2 and page.locator(".toast.err").count() >= 1)

    # 미디어 지우기 (쓰는 클립이 있으면 묻고 함께 지움)
    n_media = page.evaluate("window.__nfcState.v.media.length")
    first = page.locator(".mitem").first
    first.click()
    if "on" not in (first.get_attribute("class") or ""):
        first.click()                                   # 이미 골라져 있었으면 다시 고르기
    page.keyboard.press("Delete")
    page.wait_for_selector("#modal:not([hidden])")
    page.screenshot(path=f"{OUT}/09_remove_media.png")
    page.locator("#mBtns button.primary").click()
    page.wait_for_function(f"window.__nfcState.v.media.length === {n_media - 1}")
    check("미디어 지우기: 묻고 함께 지움", True)
    page.keyboard.press("Control+z")
    page.wait_for_function(f"window.__nfcState.v.media.length === {n_media}")
    check("미디어 지우기 되돌리기", True)

    # 재생 위치 손잡이
    hb = page.locator(".phHead").bounding_box()
    check("재생 위치 손잡이가 커짐", hb["width"] >= 22 and hb["height"] >= 24, str(hb))
    page.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + 10)
    page.mouse.down()
    page.mouse.move(hb["x"] + hb["width"] / 2 + 120, hb["y"] + 10, steps=6)
    page.mouse.up()
    time.sleep(0.3)
    check("손잡이 끌어 재생 위치 옮기기", st(page)["pos"] > 0, str(st(page)["pos"]))

    check("화면 스크립트 오류 없음", not errors, "; ".join(errors))
    page.screenshot(path=f"{OUT}/08_final.png")
    b.close()

print("\n실패: " + (", ".join(fails) if fails else "없음"))
sys.exit(1 if fails else 0)

"""이미지 겹치기·가운데 화면·트랙 쌓기 화면 시험. 시험용 서버를 영상 2개 + 이미지 1개로 띄워 두고 실행한다.

    python lab/32_image_overlay_ui.py [주소] [그림 저장 폴더]
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770/ui2/index.html?dev&nodiag"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/nfc_img"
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
      return S.v.tracks.map(t => [t.id, t.kind, t.clips.map(c => [c.id, c.start / F, c.dur / F, c.media, c.data && c.data.xf])]); }""")


def img_ids(page):
    return page.evaluate("window.__nfcState.v.media.filter(m => m.kind === 'image').map(m => m.id)")


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1600, "height": 950})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("window.__nfcState && window.__nfcState.v")
    check("탭 글자가 한 줄", page.locator('.ptab[data-ptab="media"]').bounding_box()["height"] < 30 and
          page.locator("#bImport").bounding_box()["height"] < 30)
    page.keyboard.press("Control+i")
    page.wait_for_function("window.__nfcState.v.media.length === 3", timeout=30000)
    page.wait_for_selector('.lane[data-tid="v1"] .clip', timeout=10000)
    time.sleep(1.0)
    page.keyboard.press("Shift+Z")
    time.sleep(0.3)
    order = page.evaluate("[...document.querySelectorAll('.thead')].map(h => h.dataset.tid)")
    check("트랙은 아래에서부터: 소리 트랙이 영상 위에 보임", order == ["a1", "v1"], str(order))
    lb = page.locator('.lane[data-tid="v1"]').bounding_box()
    sb = page.locator("#scroller").bounding_box()
    check("트랙 묶음이 타임라인 아래쪽에 붙음", sb["y"] + sb["height"] - (lb["y"] + lb["height"]) < 30, f"{lb} {sb}")
    page.screenshot(path=f"{OUT}/01_bottom.png")

    # 이미지를 타임라인의 영상 위에 끌어 놓기 → 바로 위 새 트랙
    tr0 = tracks(page)
    v1 = tr0[0][2]
    im = img_ids(page)[0]
    c0 = bbox(page, f'.clip[data-cid="{v1[0][0]}"]')
    page.drag_and_drop(f'.mitem[data-mid="{im}"]', "#scroller",
                       target_position={"x": c0["x"] + c0["width"] * 0.4 - sb["x"], "y": lb["y"] + lb["height"] / 2 - sb["y"]})
    page.wait_for_function("window.__nfcState.v.tracks.length === 3", timeout=8000)
    tr1 = tracks(page)
    check("영상 위에 놓으면 영상·소리 트랙 위에 새 트랙",
          [t[1] for t in tr1] == ["video", "audio", "video"] and len(tr1[2][2]) == 1, str([(t[0], t[1], len(t[2])) for t in tr1]))
    ic = tr1[2][2][0]
    check("이미지 막대: 놓은 시간, 처음 5초", ic[2] == 120 and abs(ic[1] - v1[0][2] * 0.4) < 12, str(ic))
    check("이미지는 원본 크기(화면보다 작으면)로 가운데", ic[4] and ic[4]["w"] <= 1920, str(ic[4]))
    order = page.evaluate("[...document.querySelectorAll('.thead')].map(h => h.dataset.tid)")
    check("화면: 영상·소리는 맨 아래에 붙어 있고 이미지 트랙은 그 위", order[-2:] == ["a1", "v1"] and len(order) == 3, str(order))

    # 막대 끝을 끌어 길이 늘이기
    ib = bbox(page, f'.clip[data-cid="{ic[0]}"]')
    page.mouse.move(ib["x"] + ib["width"] - 3, ib["y"] + ib["height"] / 2)
    page.mouse.down()
    page.mouse.move(ib["x"] + ib["width"] - 3 + 80, ib["y"] + ib["height"] / 2, steps=6)
    page.mouse.up()
    time.sleep(0.4)
    ic2 = [c for c in tracks(page)[2][2] if c[0] == ic[0]][0]
    check("이미지 막대 끝 끌어 길게", ic2[2] > 120, str(ic2))

    # 이미지를 고르면 가운데 화면에 정지 화면 + 손잡이
    page.locator(f'.clip[data-cid="{ic[0]}"]').click(position={"x": 30, "y": 20})
    page.wait_for_selector("#stage:not([hidden]) .simg.sel", timeout=5000)
    page.wait_for_function("document.querySelector('#stage img.base')", timeout=8000)
    check("이미지를 고르면 가운데 화면에서 편집", page.locator("#stage .hd").count() == 4)
    page.screenshot(path=f"{OUT}/02_stage.png")
    # 끌어 옮기기
    sel = page.locator("#stage .simg.sel").bounding_box()
    x0 = ic[4]["x"]
    page.mouse.move(sel["x"] + sel["width"] / 2, sel["y"] + sel["height"] / 2)
    page.mouse.down()
    page.mouse.move(sel["x"] + sel["width"] / 2 + 60, sel["y"] + sel["height"] / 2 + 20, steps=6)
    page.mouse.up()
    time.sleep(0.5)
    xf = [c for c in tracks(page)[2][2] if c[0] == ic[0]][0][4]
    check("가운데 화면에서 끌어 옮기기", xf["x"] > x0 and xf["w"] == ic[4]["w"], str(xf))
    # 모서리 끌어 키우기 (비율 유지)
    hd = page.locator("#stage .hd.se").bounding_box()
    page.mouse.move(hd["x"] + 5, hd["y"] + 5)
    page.mouse.down()
    page.mouse.move(hd["x"] + 5 + 50, hd["y"] + 5 + 10, steps=6)
    page.mouse.up()
    time.sleep(0.5)
    xf2 = [c for c in tracks(page)[2][2] if c[0] == ic[0]][0][4]
    check("모서리 끌어 키우기 (비율 유지)", xf2["w"] > xf["w"] and abs(xf2["w"] / xf2["h"] - xf["w"] / xf["h"]) < 0.02, str(xf2))
    # 왼쪽 위 모서리를 끌면 오른쪽 아래가 고정된 채 크기가 바뀜
    hd = page.locator("#stage .hd.nw").bounding_box()
    page.mouse.move(hd["x"] + 6, hd["y"] + 6)
    page.mouse.down()
    page.mouse.move(hd["x"] + 6 + 30, hd["y"] + 6 + 30, steps=6)
    page.mouse.up()
    time.sleep(0.5)
    xn = [c for c in tracks(page)[2][2] if c[0] == ic[0]][0][4]
    check("왼쪽 위 모서리: 오른쪽 아래는 그대로, 크기 줄어듦",
          xn["w"] < xf2["w"] and abs((xn["x"] + xn["w"]) - (xf2["x"] + xf2["w"])) <= 1 and abs((xn["y"] + xn["h"]) - (xf2["y"] + xf2["h"])) <= 1, f"{xf2} → {xn}")
    # 아주 크게 해도 손잡이는 보이는 곳 안에 있음
    page.locator("#stage .simg.sel").click(button="right")
    page.locator("#ctxmenu button", has_text="화면 채우기").click()
    time.sleep(0.5)
    vb = page.locator("#vbox").bounding_box()
    inside = all(vb["x"] <= b["x"] and b["x"] + b["width"] <= vb["x"] + vb["width"] and vb["y"] <= b["y"] and b["y"] + b["height"] <= vb["y"] + vb["height"]
                 for b in [page.locator(f"#stage .hd.{k}").bounding_box() for k in ("nw", "ne", "sw", "se")])
    check("이미지가 화면보다 커도 손잡이 네 개가 모두 보이는 곳 안에", inside,
          str([vb] + [page.locator(f"#stage .hd.{k}").bounding_box() for k in ("nw", "se")]))
    # 우클릭 → 화면 채우기
    page.locator("#stage .simg.sel").click(button="right")
    page.locator("#ctxmenu button", has_text="화면 채우기").click()
    time.sleep(0.5)
    xf3 = [c for c in tracks(page)[2][2] if c[0] == ic[0]][0][4]
    check("우클릭 '화면 채우기'", xf3["w"] >= 1920 and xf3["h"] >= 1080, str(xf3))
    page.locator("#stage .simg.sel").click(button="right")
    page.locator("#ctxmenu button", has_text="원본 크기").click()
    time.sleep(0.5)

    # 가운데 화면 크기
    page.select_option("#vzoom", "2")
    time.sleep(0.4)
    check("200%: 이동 막대가 나옴", page.locator("#vpan").is_visible())
    cw2 = page.locator("#stage .canvas").bounding_box()["width"]
    page.select_option("#vzoom", "0.5")
    time.sleep(0.4)
    cw05 = page.locator("#stage .canvas").bounding_box()["width"]
    check("50%: 화면이 작아짐", abs(cw05 * 4 - cw2) < 4, f"{cw05} × 4 = {cw2}")
    page.screenshot(path=f"{OUT}/03_zoom50.png")
    page.select_option("#vzoom", "fit")
    time.sleep(0.3)

    # 빈 곳을 누르면 고른 것이 풀리고, 이미지를 누르면 다시 골라짐 (멈춘 화면에서)
    cvb = page.locator("#stage .canvas").bounding_box()
    page.mouse.click(cvb["x"] + 3, cvb["y"] + cvb["height"] - 3)
    time.sleep(0.4)
    still = page.locator("#stage").is_visible() and page.locator("#stage .simg").count() >= 1
    check("빈 곳을 누르면 고르기가 풀리고, 이미지는 그대로 보임", page.evaluate("window.__nfcState.sel.size") == 0 and still)
    sb2 = page.locator(f'#stage .simg[data-cid="{ic[0]}"]').bounding_box()
    page.mouse.click(sb2["x"] + sb2["width"] / 2, sb2["y"] + sb2["height"] / 2)
    time.sleep(0.4)
    check("멈춘 화면에서 이미지를 누르면 골라짐", page.evaluate("[...window.__nfcState.sel]") == [ic[0]])
    # 재생하면 평소 화면으로
    page.keyboard.press("Space")
    time.sleep(0.5)
    check("재생하면 정지 화면이 닫힘", not page.locator("#stage").is_visible())
    page.keyboard.press("Space")
    time.sleep(0.3)

    # 가운데 화면에 끌어 놓기 → 재생 위치에, 놓은 자리에
    page.keyboard.press("Escape")
    page.keyboard.press("Home")
    time.sleep(0.3)
    n_clips = sum(len(t[2]) for t in tracks(page))
    vb = page.locator("#vbox").bounding_box()
    page.drag_and_drop(f'.mitem[data-mid="{im}"]', "#vbox", target_position={"x": vb["width"] * 0.25, "y": vb["height"] * 0.25})
    page.wait_for_function(f"window.__nfcState.v.tracks.reduce((n, t) => n + t.clips.length, 0) === {n_clips + 1}", timeout=8000)
    trs = tracks(page)
    new = [c for t in trs for c in t[2] if c[0] not in {x[0] for tt in tr1 for x in tt[2]} and c[3] == im and c[0] != ic[0]]
    check("가운데 화면에 놓기: 재생 위치(0)에 겹쳐 들어감", new and new[0][1] == 0, str(new))
    if new:
        f = new[0][4]
        cx, cy = f["x"] + f["w"] / 2, f["y"] + f["h"] / 2
        check("가운데 화면에 놓기: 놓은 자리(왼쪽 위 1/4쯤)", cx < 960 and cy < 540, str(f))
    page.screenshot(path=f"{OUT}/04_canvas_drop.png")
    # 놓은 바로 뒤: 골라져 있고 손잡이로 크기 조절이 됨
    if new:
        nid = new[0][0]
        page.wait_for_selector(f'#stage .hd.se[data-cid="{nid}"]', timeout=5000)
        hd = page.locator("#stage .hd.se").bounding_box()
        w0 = new[0][4]["w"]
        page.mouse.move(hd["x"] + 5, hd["y"] + 5)
        page.mouse.down()
        page.mouse.move(hd["x"] + 5 - 40, hd["y"] + 5 - 20, steps=6)
        page.mouse.up()
        time.sleep(0.5)
        w1 = [c for t in tracks(page) for c in t[2] if c[0] == nid][0][4]["w"]
        check("가운데 화면에 놓은 직후 손잡이로 크기 조절", w1 < w0, f"{w0} → {w1}")
        # 재생 화면 클릭(재생 엔진이 알려 주는 것)을 흉내: 이미지 자리를 누르면 그 이미지가 골라짐
        page.keyboard.press("Escape")
        time.sleep(0.3)
        f = [c for t in tracks(page) for c in t[2] if c[0] == nid][0][4]
        page.evaluate(f"window.__nfcTest.canvasClick({{button: 'left', x: {f['x'] + 5}, y: {f['y'] + 5}, fx: 0.3, fy: 0.3}})")
        time.sleep(0.5)
        check("재생 화면에서 이미지를 누르면 골라지고 편집 화면이 열림",
              page.evaluate("[...window.__nfcState.sel]") == [nid] and page.locator("#stage .simg.sel").count() == 1)

    # 트랙 순서 바꾸기: 위쪽 이미지 트랙끼리 (맨 위 트랙을 맨 아래로 끌어도 영상·소리 위에 멈춤)
    img_tid = tracks(page)[-1][0]
    h = page.locator(f'.thead[data-tid="{img_tid}"] .tn').bounding_box()
    last = page.locator(".thead").last.bounding_box()
    page.mouse.move(h["x"] + 10, h["y"] + 5)
    page.mouse.down()
    page.mouse.move(h["x"] + 10, last["y"] + last["height"] - 3, steps=8)
    page.mouse.up()
    time.sleep(0.5)
    ids = [t[0] for t in tracks(page)]
    check("트랙 머리를 끌어 순서 바꾸기 (영상·소리 위까지만)", ids[:3] == ["v1", "a1", img_tid], str(ids))
    # 기본 트랙은 끌리지 않음
    h = page.locator('.thead[data-tid="v1"] .tn').bounding_box()
    page.mouse.move(h["x"] + 10, h["y"] + 5)
    page.mouse.down()
    page.mouse.move(h["x"] + 10, h["y"] - 120, steps=6)
    page.mouse.up()
    time.sleep(0.4)
    check("기본 영상 트랙은 옮겨지지 않음", [t[0] for t in tracks(page)][:2] == ["v1", "a1"])
    page.screenshot(path=f"{OUT}/05_final.png")
    check("화면 스크립트 오류 없음", not errors, "; ".join(errors))
    b.close()

print("실패:", ", ".join(fails) if fails else "없음")

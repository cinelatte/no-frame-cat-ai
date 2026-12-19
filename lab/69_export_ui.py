"""내보내기 시험 (devserver2 8780, 파일 scene4·scene5, NFC_DEV_EXPORT=/tmp/nfc_exp — 저장 창 대신 이 폴더, 주소 ?dev&noparts):
위 '내보내기' → 창(종류·범위·해상도, 4K 안내) → 영상 MP4: 노캣 말풍선 'Exporting n%' · 카드 → 다 되면 알림(폴더 열기) · 240프레임 10초 ·
멈추기 → 파일 없음 · 고른 구간 → 소리만 MP3 길이 · 왼쪽 아래 '내보내기'·파일 메뉴 · 소리 클립 '이 소리 저장…' (타임라인 부분 WAV · 원본 전체 MP3)."""
import json
import os
import shutil
import subprocess
from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:8780/ui2/index.html?dev&noparts&nodiag"; D = "/tmp/nfc_exp"; OUT = "/tmp/nfc_ui_exp"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames:format=duration", "-of", "json", p],
                       capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


IDLE = "!(__nfcState.tasks || []).some(t => t.id === 'export')"
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'audio' && t.clips.length === 2)", timeout=60000)
    page.wait_for_timeout(1500)
    if page.locator("#modal:not([hidden])").count():
        page.locator("#modal button:has-text('나중에')").click(); page.wait_for_timeout(300)
    page.locator("#bExport").click()
    page.wait_for_selector("#modal:not([hidden]) input[name='xk']", timeout=3000)
    check("내보내기 창: 종류·범위·해상도", page.locator("#mBody input[name='xk']").count() == 3 and page.locator("#mBody input[name='xs']").count() == 2)
    check("고른 구간이 없으면 구간 고르기 꺼짐", page.locator("#mBody input[name='xr'][value='range']").is_disabled())
    page.locator("#mBody input[name='xs'][value='4k']").check()
    check("4K를 고르면 안내", page.locator("#x4k").is_visible())
    page.locator("#mBody input[name='xs'][value='orig']").check()
    page.locator("#mBtns button:has-text('내보내기…')").click()
    page.wait_for_function("document.getElementById('bubble') && !document.getElementById('bubble').hidden && /Exporting/.test(document.getElementById('bubble').textContent)", timeout=20000)
    check("말풍선: Exporting n%", True, page.locator("#bubble").inner_text())
    check("카드: 영상 내보내는 중", "영상 내보내는 중" in page.locator("#tcards").inner_text(), page.locator("#tcards").inner_text().replace("\n", " "))
    page.screenshot(path=f"{OUT}/1_exporting.png")
    page.wait_for_function(IDLE, timeout=600000)
    page.wait_for_selector(".toast:has-text('마쳤습니다')", timeout=10000)
    check("다 되면 알림 + 폴더 열기", page.locator(".toast:has-text('마쳤습니다') button:has-text('폴더 열기')").count() == 1)
    f = os.path.join(D, "새 프로젝트.mp4")
    pr = probe(f)
    v = next((s for s in pr.get("streams", []) if s["codec_type"] == "video"), {})
    check("영상 파일: 1920×1080 · 240프레임 · 소리 있음", v.get("width") == 1920 and v.get("nb_frames") == "240" and any(s["codec_type"] == "audio" for s in pr.get("streams", [])), str(v))
    os.remove(f)
    page.wait_for_timeout(500)
    if page.locator("#modal:not([hidden])").count():           # 컷 체크리스트가 저절로 열렸으면 나중에
        page.locator("#modal button:has-text('나중에')").first.click(); page.wait_for_timeout(300)
    # 멈추기
    page.locator("#bExport").click(); page.wait_for_selector("#modal:not([hidden])")
    page.locator("#mBtns button:has-text('내보내기…')").click()
    page.wait_for_selector("#tcards:not([hidden]) [data-tc='export']", timeout=20000)
    page.wait_for_timeout(1500)
    page.locator("#tcards [data-tc='export']").click()
    page.wait_for_function(IDLE, timeout=60000); page.wait_for_timeout(800)
    check("멈추기: 파일이 남지 않음", not os.path.exists(f) and not any(x.endswith(".part.mp4") for x in os.listdir(D)), str(os.listdir(D)))
    # 고른 구간 → 소리만 MP3
    page.evaluate("__nfcState.range = {t0: 705600000 * 2, t1: 705600000 * 5}")
    page.locator("#navExport").click(); page.wait_for_selector("#modal:not([hidden])")
    check("구간이 있으면 처음부터 고른 구간", page.locator("#mBody input[name='xr'][value='range']").is_checked())
    page.locator("#mBody input[name='xk'][value='mp3']").check()
    check("소리만이면 해상도 숨김", page.locator("#xsize").is_hidden())
    page.locator("#mBtns button:has-text('내보내기…')").click()
    page.wait_for_function(IDLE, timeout=120000); page.wait_for_timeout(500)
    mp3 = os.path.join(D, "새 프로젝트.mp3")
    dur = float(probe(mp3).get("format", {}).get("duration", 0)) if os.path.exists(mp3) else 0
    check("고른 구간 MP3 = 3초", abs(dur - 3.0) < 0.1, f"{dur:.2f}초")
    # 파일 메뉴
    page.locator('.mtop[data-menu="file"]').dispatch_event("mousedown"); page.wait_for_timeout(200)
    it = page.locator("#menuPop .mi:has-text('내보내기')")
    check("파일 메뉴 '내보내기…' 켜짐", it.count() == 1 and "dis" not in (it.get_attribute("class") or ""), it.get_attribute("class") or "")
    page.keyboard.press("Escape")
    # 소리 클립 저장
    page.evaluate("__nfcState.range = null")
    a = page.locator(".clip.a").first.bounding_box()
    page.mouse.click(a["x"] + a["width"] * 0.5, a["y"] + 8, button="right")
    page.locator("#ctxmenu >> text=이 소리 저장").click()
    page.wait_for_selector("#modal:not([hidden]) input[name='cs']")
    page.locator("#mBody input[name='cs'][value='clip']").check(); page.locator("#mBody input[name='cf'][value='wav']").check()
    page.locator("#mBtns button:has-text('저장…')").click()
    page.wait_for_function(IDLE, timeout=120000); page.wait_for_timeout(500)
    part = [x for x in os.listdir(D) if x.endswith("_part.wav")]
    check("타임라인 부분 WAV (이름 _part)", len(part) == 1 and abs(float(probe(os.path.join(D, part[0]))["format"]["duration"]) - 5.0) < 0.1, str(part))
    page.mouse.click(a["x"] + a["width"] * 0.5, a["y"] + 8, button="right")
    page.locator("#ctxmenu >> text=이 소리 저장").click(); page.wait_for_selector("#modal:not([hidden]) input[name='cs']")
    page.locator("#mBtns button:has-text('저장…')").click()
    page.wait_for_function(IDLE, timeout=120000); page.wait_for_timeout(500)
    full = [x for x in os.listdir(D) if x.endswith(".mp3") and x.startswith("04_scene4")]
    check("원본 전체 MP3 (원본 이름 규칙)", len(full) == 1, str(os.listdir(D)))
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))

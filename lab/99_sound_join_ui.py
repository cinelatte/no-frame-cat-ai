"""소리 잇기·음량 고르게 화면 시험 (중간본 49). 서버는 스스로 띄운다.
    python3 lab/99_sound_join_ui.py "앞.mp4|뒤.mp4|다른컷.mp4" [pcenv 파이썬]   (각 영상은 5초 이상)"""
import os, subprocess, sys, tempfile, time, urllib.request
import numpy as np
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8799
FILES = sys.argv[1]; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_sj"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), tempfile.mkdtemp()], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0", "NFC_DEV_EXPORT": OUT},
                       stdout=subprocess.DEVNULL, stderr=open(OUT + "/srv.log", "w"))
URL = f"http://127.0.0.1:{PORT}/ui2/index.html?dev&noparts&nodiag"
for _ in range(60):
    try:
        urllib.request.urlopen(URL, timeout=1); break
    except OSError:
        time.sleep(.5)
try:
  with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    paths = FILES.split("|"); n = len(paths)
    page.keyboard.press("Control+i")
    page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === {n})", timeout=120000); page.wait_for_timeout(1500)
    F = page.evaluate("__nfcState.v.frame"); ck = page.locator; wait = lambda ms=700: page.wait_for_timeout(ms)
    raw = lambda k: page.evaluate(f"__nfcState.v.tracks.find(t => t.kind === '{k}').clips")
    T = lambda k: [(c["start"] // F, c["dur"] // F, c["src_in"] // F) for c in raw(k)]
    V, A = (lambda: T("video")), (lambda: T("audio")); v0 = V()

    def wav(name):
        for f in os.listdir(OUT):
            if f.endswith(".wav"): os.remove(os.path.join(OUT, f))
        page.evaluate("(async () => { window.__r = await __nfcTest.api.export_start('audio', {range: null, fmt: 'wav'}); })()"); t0 = time.time()
        while time.time() - t0 < 60 and not any(f.endswith(".wav") for f in os.listdir(OUT)): wait(300)
        wait(1200); p = next(os.path.join(OUT, f) for f in os.listdir(OUT) if f.endswith(".wav"))
        return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout, np.float32)

    def src(i, a, n):
        x = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", paths[i], "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout, np.float32)
        return x[int(a / 24 * 16000):int((a + n) / 24 * 16000)]
    same = lambda x, y: float(np.corrcoef(x[:min(len(x), len(y))], y[:min(len(x), len(y))])[0, 1])
    au = lambda i: ck(f'.lane > .clip[data-cid="{raw("audio")[i]["id"]}"]')
    au(0).click(button="right", position={"x": 40, "y": 30}); wait(200); check("소리 메뉴에 소리 잇기", "소리 잇기: 뒤쪽 컷" in ck("#ctxmenu").inner_text()); page.screenshot(path=OUT + "/1_menu.png")
    ck("#ctxmenu >> text=소리 잇기: 뒤쪽 컷").click(); page.wait_for_selector('[data-sj="late"]'); ck('[data-sj="late"]').click(); wait()
    check("끝까지 쓴 영상: 남은 소리가 없다고 알리고 화면을 먼저 넘기는 단추", "더 이어 갈 소리가 없습니다" in ck("#sjBox").inner_text() and A() == v0 and ck("[data-sjpull]").count() == 3); page.screenshot(path=OUT + "/2_none.png")
    ck('[data-sjpull="0.5"]').click(); wait(900); x, a = V(), A()
    check("앞 화면 0.5초 먼저 → 앞 소리는 끝까지", x[0][1] == v0[0][1] - 12 and a[0] == v0[0] and a[1][2] == 12 and a[1][0] == x[1][0] + 12, (x[:2], a[:2])); page.screenshot(path=OUT + "/3_late.png")
    y = wav("a"); n = a[0][1]; k = 16000 / 24
    check("내보낸 소리: 컷을 지나서도 앞 소리", same(y[int((n - 11) * k):int((n - 1) * k)], src(0, n - 11, 10)) > .97, round(same(y[int((n - 11) * k):int((n - 1) * k)], src(0, n - 11, 10)), 3))
    check("내보낸 소리: 그 뒤는 뒤 화면과 맞는 뒤 소리", same(y[int((n + 2) * k):int((n + 60) * k)], src(1, 14, 58)) > .97)
    s = ck('[data-sjbar="late"]'); s.evaluate("e => { e.value = 6; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }"); wait(900)
    check("막대로 0.25초", A()[0][1] == x[0][1] + 6 and V() == x, A()[:2])
    ck('[data-sj="with"]').click(); wait(900); check("컷과 같이", A() == V() == x); ck('[data-sj="late"]').click(); wait(900); check("남은 소리가 있으면 바로 0.5초", A()[0][1] == x[0][1] + 12, A()[:2])
    ck('[data-sj="early"]').click(); wait(); check("뒤 소리 먼저: 남은 소리 없음", ck('[data-sjpull="-0.3"]').count() == 1)
    ck("[data-sjplay]").click(); page.wait_for_timeout(600); on = page.evaluate("__nfcState.playing"); page.wait_for_function("!__nfcState.playing", timeout=9000); check("이어서 들어 보기: 재생하고 멈춤", on and page.evaluate("__nfcState.around") is None)
    page.keyboard.press("Control+z"); page.keyboard.press("Control+z"); page.keyboard.press("Control+z"); wait(200); page.keyboard.press("Control+z"); wait(900); check("되돌리기", V() == v0 and A() == v0, A())
    # 음량 고르게
    ids = [c["id"] for c in raw("audio")]; page.evaluate(f"__nfcTest.api.do('set_audio', {{clip_id: '{ids[0]}', db: -8}}).then(__nfcTest.apply)"); wait(900)
    ck('#nav [data-mode="sound"]').click(); wait(300); ck("[data-lvopen]").click(); page.wait_for_selector(".lvR", timeout=30000); wait(300); page.screenshot(path=OUT + "/4_levels.png")
    t = ck("#insBody").inner_text(); d = page.evaluate("__nfcState.lv.rows.map(r => [r.id, r.lufs, r.d, r.kind])"); print("  ", [r[1:] for r in d]); check("낮춘 컷을 올리자고 제안", d[0][2] > 3, d[0])
    ck("[data-lvapply]").click(); wait(2500); d2 = page.evaluate("__nfcState.lv.rows.map(r => [r.id, r.lufs, r.d, r.kind])"); g = [r[1] for r in d2 if r[3] == d[0][3]]
    check("적용하면 같은 무리의 크기가 모이고 더 고칠 것이 없음", not any(r[2] for r in d2), [r[1:] for r in d2]); page.screenshot(path=OUT + "/5_done.png")
    page.keyboard.press("Control+z"); wait(1200); check("되돌리면 다시 재서 같은 제안", page.evaluate("__nfcState.lv.rows[0].d") == d[0][2])
    page.keyboard.press("Escape"); wait(300); check("Esc로 닫힘", ck(".lvR").count() == 0); check("화면 오류 없음", not errors, errors[:2]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

"""트림 화면 시험 (중간본 49). 서버는 스스로 띄운다.
    python3 lab/98_trim_ui.py "앞.mp4|뒤.mp4|다른컷.mp4" [pcenv 파이썬]   (각 영상은 5초 이상)"""
import base64, io, os, subprocess, sys, tempfile, time, urllib.request
from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8798
FILES = sys.argv[1]; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_trim"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


def true_frame(path, i):                       # 처음부터 풀어서 센 i번째 프레임
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"select=eq(n\\,{i}),scale=1280:-2", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True).stdout
    return Image.open(io.BytesIO(r)).convert("RGB")


def diff(a, b): return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), tempfile.mkdtemp()], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0"},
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
    F = page.evaluate("__nfcState.v.frame"); ck = page.locator
    T = lambda k: [(c["start"] // F, c["dur"] // F, c["src_in"] // F) for c in page.evaluate(f"__nfcState.v.tracks.find(t => t.kind === '{k}').clips")]
    V, A = (lambda: T("video")), (lambda: T("audio"))
    big = lambda k: Image.open(io.BytesIO(base64.b64decode(ck(f'[data-tmbig="{k}"]').get_attribute("src").split(",")[1]))).convert("RGB")
    wait = lambda ms=700: page.wait_for_timeout(ms)
    v0 = V(); end = v0[-1][0] + v0[-1][1]
    page.keyboard.press("t"); page.wait_for_function("[...document.querySelectorAll('[data-tmbig]')].every(i => i.src && i.naturalWidth > 900)", timeout=20000); wait()
    check("T로 열림, 가까운 컷", ck("#trim").is_visible() and "컷 1 /" in ck(".tmTop").inner_text(), ck(".tmTop span").first.inner_text()); page.screenshot(path=OUT + "/1_open.png")
    d0, d1 = diff(big("a"), true_frame(paths[0], v0[0][1] - 1)), diff(big("b"), true_frame(paths[1], v0[1][2]))
    check("왼쪽 = 앞 컷 정확히 마지막 프레임, 오른쪽 = 뒤 컷 정확히 첫 프레임", d0 < 2.5 and d1 < 2.5, f"{d0:.2f} {d1:.2f}")
    # 앞 컷 1프레임 줄이기
    ck('[data-tm="a"][data-d="-1"]').click(); wait(); x = V()
    check("앞 컷 −1: 1프레임 줄고 뒤가 당겨짐, 소리도 같이", x[0][1] == v0[0][1] - 1 and x[1][0] == v0[1][0] - 1 and A() == x, x)
    page.wait_for_timeout(800); near = [diff(big("a"), true_frame(paths[0], i)) for i in (x[0][1] - 2, x[0][1] - 1, x[0][1])]
    check("화면도 새 마지막 프레임", near[1] == min(near), [round(v, 2) for v in near])
    ck('[data-tm="b"][data-d="-5"]').click(); wait(); x = V(); check("뒤 컷 −5: 앞에서 5프레임 잘림", x[1][2] == 5 and x[1][1] == v0[1][1] - 5 and x[1][0] == v0[1][0] - 1 and A() == x, x)
    check("고른 쪽이 뒤 컷으로", "on" in ck('[data-tms="b"]').get_attribute("class"))
    page.keyboard.press("ArrowRight"); wait(); check("→: 뒤 컷 시작 한 프레임 뒤로", V()[1][2] == 6, V()[1]); page.keyboard.press("Tab"); wait(200); page.keyboard.press("ArrowLeft"); wait(); check("Tab 뒤 ←: 앞 컷 끝 한 프레임 앞으로", V()[0][1] == v0[0][1] - 2)
    # 필름에서 고르기
    s = ck('[data-tmstrip="a"] i'); check("필름 13장", s.count() == 13); page.wait_for_timeout(500); page.screenshot(path=OUT + "/2_trimmed.png")
    s.nth(4).click(); wait(); check("필름의 5번째 화면까지 자르기", V()[0][1] == v0[0][1] - 2 - 4, V()[0])
    ck('[data-tmstrip="a"] i').nth(10).click(); wait(); check("흐린 화면을 누르면 되살아남", V()[0][1] == v0[0][1] - 2 - 4 + 2, V()[0])
    q = V(); tot = q[-1][0] + q[-1][1]; ck('[data-tmroll="1"]').click(); wait(); x = V()
    check("컷 자리만 옮기기: 전체 길이 그대로", x[0][1] == q[0][1] + 1 and x[1][2] == q[1][2] + 1 and x[-1][0] + x[-1][1] == tot, x)
    for _ in range(7): page.keyboard.press("Control+z"); page.wait_for_timeout(120)
    wait(); check("되돌리기로 처음 자리까지, 화면은 열린 채", V() == v0 and ck("#trim").is_visible(), V())
    ck('[data-tm="a"][data-d="5"]').count() and check("더 늘릴 수 없으면 단추가 꺼짐", ck('[data-tm="a"][data-d="5"]').is_disabled() and "더 늘릴 수 없음" in ck('[data-tms="a"] .tmBtns').inner_text())
    if n > 2:
        page.keyboard.press("ArrowDown"); wait(); check("↓ 다음 컷", "컷 2 /" in ck(".tmTop").inner_text()); page.keyboard.press("ArrowUp"); wait(300)
    ck("[data-tmplay]").click(); page.wait_for_timeout(500); hid = not ck("#trim").is_visible(); page.wait_for_function("!document.querySelector('#trim').hidden", timeout=8000); wait(500)
    check("이어서 보기: 재생하고 돌아옴", hid and not page.evaluate("__nfcState.playing") and page.evaluate("__nfcState.pos") // F == V()[1][0], page.evaluate("__nfcState.pos") // F)
    page.keyboard.press("Escape"); wait(300); check("Esc로 닫힘", not ck("#trim").is_visible() and page.evaluate("__nfcState.trim") is None)
    c = ck(f'.lane > .clip[data-cid="{page.evaluate("__nfcState.v.tracks.find(t => t.kind === `video`).clips[1].id")}"]'); c.click(button="right", position={"x": 60, "y": 30}); wait(200)
    m = ck("#ctxmenu").inner_text(); check("오른쪽 클릭 메뉴", "이 클립의 앞쪽 컷" in m and (n < 3 or "이 클립의 뒤쪽 컷" in m)); page.screenshot(path=OUT + "/3_menu.png")
    ck("#ctxmenu >> text=이 클립의 앞쪽 컷").click(); wait(); check("메뉴에서 열기", ck("#trim").is_visible()); page.set_viewport_size({"width": 1280, "height": 720}); wait(600); page.screenshot(path=OUT + "/4_small.png")
    r = page.evaluate("(() => { const v = document.querySelector('#vbox').getBoundingClientRect(), b = document.querySelector('.tmBot').getBoundingClientRect(), i = document.querySelector('.tmImg').getBoundingClientRect(); return [v.bottom - b.bottom, i.height]; })()")
    check("작은 창에서도 넘치지 않음", r[0] >= 0 and r[1] > 60, r)
    check("화면 오류 없음", not errors, errors[:2]); b.close()
finally:
    srv.terminate()
print("실패: " + (", ".join(fails) if fails else "없음")); sys.exit(bool(fails))

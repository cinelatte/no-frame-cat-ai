"""생성 결함 찾기 화면 시험 (중간본 50, 가짜 AI). 서버는 스스로 띄운다.
    python3 lab/100_gen_ui.py "앞.mp4|뒤.mp4|셋.mp4" [pcenv 파이썬]"""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = 8801
FILES = sys.argv[1]; PY = sys.argv[2] if len(sys.argv) > 2 else sys.executable
OUT = "/tmp/nfc_ui_gen"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not ok:
        fails.append(name)


srv = subprocess.Popen([PY, os.path.join(HERE, "devserver2.py"), str(PORT), tempfile.mkdtemp()], env={**os.environ, "NFC_DEV_FILES": FILES, "NFC_SEAM_AUTO": "0", "NFC_DEV_FAKE_AI": "1", "NFC_DEV_GEN": "edge,mid,false,slow"},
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
    n = len(FILES.split("|")); ck = page.locator; wait = lambda ms=700: page.wait_for_timeout(ms); ev = page.evaluate
    page.keyboard.press("Control+i")
    page.wait_for_function(f"__nfcState.v.tracks.some(t => t.kind === 'video' && t.clips.length === {n})", timeout=120000); wait(1500)
    gen = lambda: ev("__nfcTest.api.state().then(r => r.view.gen)")
    clips = lambda: ev("__nfcState.v.tracks.find(t => t.kind === 'video').clips")
    check("불러와도 저절로 찾지 않음", gen()["run"] is None and gen()["seen"] == 0)
    page.click('[data-ptab="diag"]'); wait(); page.click("[data-gdopen]"); wait()
    check("AI를 켜지 않았으면 이유를 보이고 누를 수 없음", ck("[data-gdstart]").is_disabled() and ck("#insBody .warnNote").count() == 1, ck("#insBody .warnNote").inner_text())
    ev("__nfcTest.api.ai_key('claude', 'sk-ant-fake-0123456789abcdefTEST', false)"); wait(300)
    ev("__nfcTest.api.ai_set('claude', {on: true, limit: 5, notice: true})"); wait(2500)
    page.click("[data-gdclose]"); page.click("[data-gdopen]"); wait()
    t = ck(".gdSum").inner_text(); check("누르기 전에 컷 수와 예상 비용", f"{n}개" in t and "$" in t, t)
    page.screenshot(path=OUT + "/1_before.png")
    page.click("[data-gdstart]"); page.wait_for_selector("[data-gdstop]", timeout=8000); check("진행 막대와 그만 버튼", True)
    page.wait_for_function("(() => { const r = __nfcState.v.gen.run; return r && !r.busy })()", timeout=120000); wait(2500)
    g = gen(); rows = g["rows"]
    check("모든 컷을 봄", g["seen"] == n and not g["run"]["bad"] and not g["run"]["err"], g["run"])
    check("확인된 것만 남음 (의심만 한 것은 빠짐)", len(rows) == 2 and sorted(r["code"] for r in rows) == ["face", "pop"], [r["code"] for r in rows])
    edge, mid = next(r for r in rows if r["code"] == "pop"), next(r for r in rows if r["code"] == "face")
    c = next(c for c in clips() if c["id"] == edge["clip"]); TPS = ev("__nfcState.v.tps")
    check("때가 맞음", abs((edge["t0"] - c["start"] + c["src_in"]) / TPS - 1.0) < .06, (edge["t0"] - c["start"]) / TPS)
    check("가장자리만 확대해서 가리기", edge["hide"] and not mid["hide"], edge["hide"])
    check("자리를 표시한 그림", ck(".gdC img").count() == 2); check("타임라인 표시", ck(".gdM").count() == 2)
    page.screenshot(path=OUT + "/2_found.png")
    ck(f'.gdP[data-gdgo="{edge["id"]}"]').click(); wait(); check("누르면 그 자리로", ev("__nfcState.pos") == edge["t0"])
    # 확대해서 가리기 → 목록에서 빠짐 → 되돌리기
    ck(f'[data-gdhide="{edge["id"]}"]').click(); wait(1500)
    fx = [f for q in clips() if q["id"] == edge["clip"] for f in q["fx"] if f["kind"] == "punch_in"]
    check("그 컷이 확대되고 목록에서 빠짐", fx and abs(fx[0]["p"]["z0"] - edge["hide"][0]) < .001 and ck(".gdC").count() == 1, fx and fx[0]["p"])
    page.screenshot(path=OUT + "/3_hidden.png")
    page.keyboard.press("Control+z"); wait(1500); check("되돌리기 한 번", ck(".gdC").count() == 2)
    # 자르기·나누기 뒤에도 다시 묻지 않음
    page.keyboard.press("Escape"); wait(300)
    ev(f"__nfcTest.api.do('split', {{t: {c['start'] + int(2.5 * TPS) // ev('__nfcState.v.frame') * ev('__nfcState.v.frame')}}}).then(__nfcTest.apply)"); wait(1500)
    i = ev("__nfcTest.api.gen_info([])"); check("나눈 뒤에도 본 컷으로 남음", i["all"]["n"] == n + 1 and i["all"]["new"] == 0, i["all"])
    check("결함은 그것이 있는 조각에만", len(gen()["rows"]) == 2)
    ev("__nfcTest.api.undo().then(__nfcTest.apply)"); wait(800)
    # 무시 / 다시 보이기
    page.click('[data-ptab="diag"]'); wait(); page.click("[data-gdopen]"); wait(1200)
    ck(f'[data-gdskip="{mid["id"]}"]').click(); wait(); check("무시하면 목록에서 빠짐", ck(".gdC").count() == 1)
    page.click("[data-gdunskip]"); wait(); check("무시한 것 다시 보이기", ck(".gdC").count() == 2)
    # 이미 본 컷
    check("이미 본 컷은 비용 없이 끝", ck("[data-gdstart]").is_disabled(), ck(".gdSum").inner_text())
    ck("[data-gdagain]").check(); wait(300); check("다시 보기를 켜면 비용이 보임", not ck("[data-gdstart]").is_disabled() and "$" in ck(".gdSum").inner_text())
    # 고른 컷: 오른쪽 클릭 메뉴
    page.click("[data-gdclose]"); el = ck(f'.clip[data-cid="{clips()[1]["id"]}"]'); el.click(button="right", position={"x": 30, "y": 22}); wait(400)
    page.get_by_text("생성 결함 찾기 (AI)…").last.click(); wait()
    check("고른 컷만", "on" in (ck('[data-gdmode="some"]').get_attribute("class") or "") and "1컷" in ck('[data-gdmode="some"]').inner_text())
    # 다시 보기 → 도중에 그만
    page.click('[data-gdmode="all"]'); ck("[data-gdagain]").check(); page.click("[data-gdstart]"); page.wait_for_selector("[data-gdstop]", timeout=8000); page.click("[data-gdstop]"); wait(2500)
    g = gen(); check("그만 찾기", not g["run"]["busy"] and g["run"]["stop"] and ck("[data-gdstart]").count() == 1, g["run"])
    # 한도를 다 쓰면 멈추고 이유
    ev("__nfcTest.api.ai_set('claude', {on: true, limit: 0.001, notice: true})"); wait(800)
    page.click("[data-gdclose]"); page.click("[data-gdopen]"); wait(); check("한도를 다 쓰면 이유를 보이고 멈춤", ck("[data-gdstart]").is_disabled() and ck("#insBody .warnNote").count() >= 1, ck("#insBody .warnNote").first.inner_text())
    check("화면 오류 없음", not errors, errors)
    b.close()
finally:
    srv.terminate()
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

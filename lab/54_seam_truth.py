"""정답 있는 컷 연결 쌍으로 새 컷 연결 판단(이어진 시점·고정 보정·자체 검사)을 돌려 본다.
쌍마다: 자동으로 고른 방법·자를 자리·고정 보정·검사, 자동 적용 안 했으면 까닭.
python3 lab/54_seam_truth.py [이름…]"""
import os, sys, shutil, tempfile, time, logging
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcedit import seamfit  # noqa: E402
U = "/mnt/user-data/uploads/"
PAIRS = {
    "scene4_5": ("/tmp/cf/scene4.mp4", "/tmp/cf/scene5.mp4", "cut"),
    "scene1_2": (U + "0ef57f38-scene1_1080.mp4", U + "d595d05e-scene2_1080.mp4", "cut"),
    "general23": (U + "1bf021af-scene9_cut2_1080.mp4", U + "8ff172fa-scene9_cut3_1080.mp4", None),
}
for i in range(1, 7):
    PAIRS[f"S{i}"] = (f"/tmp/sset/src/s{i}_a.mp4", f"/tmp/sset/src/s{i}_b.mp4", "cut")
F = 29400000
names = sys.argv[1:] or list(PAIRS)
for name in names:
    pa, pb, want = PAIRS[name]
    ev, lines = [], []
    api = Api(tempfile.mkdtemp(prefix="nfct_"), notify=ev.append)
    h = logging.Handler(); h.emit = lambda r: lines.append(r.getMessage()); api._log.addHandler(h)
    w = tempfile.mkdtemp(); ps = []
    for k, p in (("a", pa), ("b", pb)):
        q = os.path.join(w, f"{k}_{os.path.basename(p)}"); shutil.copy(p, q); ps.append(q)
    t0 = time.time()
    api.import_media(ps)
    res = None
    while time.time() - t0 < 1200:
        if any(e.get("type") == "seam_fail" for e in ev):
            res = "fail"; break
        if any(e.get("type") == "toast" and "컷 연결" in e.get("text", "") for e in ev):
            res = "ok"; break
        time.sleep(0.5)
    tl = api._ed.timeline
    s = next((x for x in tl.seams if x.kind == "nfc"), None)
    log = lines
    print(f"== {name} ({time.time() - t0:.0f}초) 결과: {res}")
    for line in log:
        if "이어진 시점 후보" in line or "추천" in line or "자동 적용 안 함" in line or " 점수 " in line:
            print("   ", line[:170])
    if s:
        fit = s.p.get("fit")
        c = s.p.get("cand") or {}
        print(f"   → {s.p.get('method')} 후보 (앞 {c.get('a')}, 뒤 {c.get('b')}) 앞 끝 {s.p['a_end'] / F:.0f}장 · 뒤 시작 {s.p['b_start'] / F:.0f}장 "
              f"처리 {s.pre // F}/{s.post // F} · 고정 보정 {seamfit.describe(fit) or '없음'} · 검사 {s.info.get('check')}"
              + ("" if want is None else f" · 기대 {want}: {'맞음' if s.p.get('method') == want else '다름'}"))
    for e in ev:
        if e.get("type") == "seam_fail":
            print("   알림:", e["text"][:200])
    api._log.removeHandler(h)
    api._close()

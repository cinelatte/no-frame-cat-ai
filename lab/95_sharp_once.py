"""이어짐 + 선명도 맞춤을 한 번에 만드는지, 결과가 예전(두 번 만들던 판)과 같은지 (중간본 47).
    python lab/95_sharp_once.py <결과 폴더> <영상1> <영상2> …      (영상은 둘씩 짝: 1-2, 3-4 … 짝만 이어짐, 사이는 그냥 붙이기)
    python lab/95_sharp_once.py --비교 <예전 폴더> <새 폴더>
결과 폴더에 info.json(효과 값·만든 횟수·시간)과 짝마다 이음매 앞뒤 화면(png)을 남긴다."""
import json, logging, os, sys, tempfile, time
if sys.argv[1] == "--비교":
    import cv2, numpy as np
    a, b = sys.argv[2:4]; A, B = (json.load(open(x + "/info.json")) for x in (a, b)); bad = 0
    for x, y in zip(A["pairs"], B["pairs"]):
        same = x["fx"] == y["fx"] and x["seam"] == y["seam"]; w = [0, ""]
        for f in x["png"]:
            p, q = (cv2.imread(f"{d}/{f}").astype(np.int16) for d in (a, b)); w = max(w, [float(np.abs(p - q).max()), f])
        bad += not same or w[0] > 2
        print("같음" if same and w[0] <= 2 else "다름", x["names"], "화면 가장 큰 차이", w[0], "" if same else f"\n   예전 {x['seam']} {x['fx']}\n   새   {y['seam']} {y['fx']}")
    print(f"컷 작업 시간 {A['sec']:.0f} → {B['sec']:.0f}초 · 클립 전체 화면 만들기 {A['whole']} → {B['whole']}번 · 처리 구간 {A['zone']} → {B['zone']}번")
    print("모두 같음" if not bad else f"다른 곳 {bad}"); sys.exit(bool(bad))
sys.path.insert(0, os.path.join(os.environ.get("NFC_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import cv2
from nfcedit.api import Api
from nfcedit import prep
from nfcore import resolve
from nfcore.time import TPS
OUT, fs = sys.argv[1], sys.argv[2:]; os.makedirs(OUT, exist_ok=True); D = tempfile.mkdtemp(prefix="nfc95_"); log = []


class H(logging.Handler):
    def emit(self, r): log.append((time.time(), r.getMessage()))


a = Api(D, notify=lambda e: None, dialogs=None); a._settings["cache_root"] = a._cache = D + "/cache"; a._set_cad_dir(); a._log.addHandler(H()); a._log.setLevel(logging.INFO)
def idle(t=3000):
    t0, k = time.time(), 0
    while time.time() - t0 < t and k < 5: time.sleep(.4); s = a._seams; k = 0 if (s.go or s.busy or s.sharp_wait or a._q.pending()) else k + 1
    return time.time() - t0 - 2
r = a.import_media(fs); print("불러오기", r["ok"], r.get("errors")); a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True); print("준비", round(idle()), "초", flush=True)
rows = a.seam_table()["rows"]; print(len(rows), "곳"); t = time.time(); log.clear()
r = a.seam_confirm([{"left": x["left"], "right": x["right"], "kind": "cont" if i % 2 == 0 else "shot", "color": i % 2 == 0, "sharp": i % 2 == 0, "still": {}} for i, x in enumerate(rows)])
sec = idle(); print("컷 작업", round(sec), "초", r["ok"], flush=True)
p = a._ed.project; tl, by = p.timeline, p.media_by_id(); sigs = {m.id: m.sig for m in p.media}; V = [c for t, c in tl.clips() if t.kind == "video"]
strip = lambda q: {k: v for k, v in q.items() if k not in ("ck", "gk", "src")}
pairs = []
for s in sorted((s for s in tl.seams if s.kind == "nfc" and s.p.get("tkind") != "shot"), key=lambda s: tl.find(s.right)[1].start):
    x, y = tl.find(s.left)[1], tl.find(s.right)[1]; n = "-".join(os.path.basename(by[c.media].path)[:9] for c in (x, y)); png = []
    zf, wf = prep.render_path(a._cache, resolve.seam_key(s, x, y, sigs, (tl.fps, tl.size))), resolve.fx_key(sigs[y.media], y.fx)
    wf = prep.render_path(a._cache, wf) if wf else ""
    for tag, f, at in (("zone", zf, [0, .3, .6, .95]), ("whole", wf, [.1, .3, .5, .8])):
        if not f or not os.path.exists(f): print("  없음", n, tag); continue
        c = cv2.VideoCapture(f); N = int(c.get(7))
        for q in at:
            c.set(1, int(q * (N - 1))); g = c.read()[1]; nm = f"{len(pairs)}_{tag}_{int(q * 100)}.png"; cv2.imwrite(f"{OUT}/{nm}", g); png.append(nm)
    pairs.append({"names": n, "seam": [s.p.get("method"), s.pre, s.post, x.src_in + x.dur, y.src_in], "fx": json.loads(json.dumps([[f.kind, f.id, strip(f.p)] for f in y.fx])), "png": png})
json.dump({"sec": sec, "pairs": pairs, "whole": sum("색감 맞춤 화면 완성" in m for _, m in log), "zone": sum("처리 화면 완성" in m for _, m in log)}, open(OUT + "/info.json", "w"), ensure_ascii=False, indent=1)
for q, m in log: print(f"  {q - t:6.1f}", m[:230])
os._exit(0)

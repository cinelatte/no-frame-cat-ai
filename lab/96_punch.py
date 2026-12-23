"""펀치 인: 재생이 트는 화면 = 내보낸 화면 = 정해 둔 배율·자리 (중간본 48).
    python lab/96_punch.py 앞.mp4 이어지는뒤.mp4 다른컷.mp4 긴영상.mp4 이미지.png
컷 연결 처리 구간(섞기·끊기), 디졸브, 이미지 겹치기, 10초 조각 경계, 나누기 뒤까지 한 타임라인에 넣어 본다."""
import json, os, re, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import cv2, numpy as np
from nfcedit.api import Api
from nfcore import ops, punch
from nfcore.time import TPS
bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


d = tempfile.mkdtemp(prefix="nfc96_")


class Dlg:
    out = ""
    def save_file(self, a, n, k): return Dlg.out


a = Api(d, notify=lambda e: e.get("type") == "error" and print("알림", e["text"]), dialogs=Dlg()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
def idle(t=1500):
    t0, k = time.time(), 0
    while time.time() - t0 < t and k < 5: time.sleep(.4); s = a._seams; k = 0 if (s.go or s.busy or s.sharp_wait or a._q.pending() or a._reload_timer) else k + 1
def export(name):
    Dlg.out = f"{d}/{name}.mp4"; r = a.export_start("video", {}); assert r["ok"], r
    while a._export.state: time.sleep(.3)
    assert os.path.exists(Dlg.out), "내보내기 실패"; return Dlg.out
def grab(path, t):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.6f}", "-i", path, "-frames:v", "1", "-vf", "scale=1920:1080", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    return np.frombuffer(r, np.uint8).reshape(1080, 1920, 3)
def played():
    rows, t = [], 0.0
    for p, s, n in re.findall(r"^%\d+%(.+),([\d.]+),([\d.]+)$", a._last_load[0], re.M): rows.append((t, float(n), p, float(s))); t += float(n)
    return rows
def play_frame(rows, t):
    r = next(x for x in rows if x[0] <= t + 1e-4 < x[0] + x[1]); return grab(r[2], r[3] + t - r[0]), os.path.basename(r[2])[:5]
def shift(p, q):
    g = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)[60:-60, 60:-60] for x in (p, q)]; return max(abs(v) for v in cv2.phaseCorrelate(*g)[0])


vids, img = sys.argv[1:5], sys.argv[5]
r = a.import_media(vids); assert r["ok"], r; a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True); idle()
rows = a.seam_table()["rows"]
r = a.seam_confirm([{"left": x["left"], "right": x["right"], "kind": "cont" if i == 0 else "shot", "color": i == 0, "sharp": False, "still": {}} for i, x in enumerate(rows)]); assert r["ok"], r; idle()
if os.environ.get("NFC96"):                     # 섞어 잇는 방법으로 바꿔서 (dissolve · morph)
    r = a.seam_more(rows[0]["left"], rows[0]["right"]); assert r["ok"], r; idle(); r = a.seam_choose(rows[0]["left"], rows[0]["right"], os.environ["NFC96"]); assert r["ok"], r; idle()
V = lambda: [c for c in a._ed.timeline.track(next(t.id for t in a._ed.timeline.tracks if t.kind == "video")).clips]
F = a._ed.timeline.frame; v = V()
r = a.do("set_transition", {"left": v[1].id, "right": v[2].id, "kind": "tr_dissolve"})
ck("디졸브 넣기", r["ok"], r.get("error", ""))
a.import_media([img]) ; idle(); mid = next(m.id for m in a._ed.project.media if m.kind == "image")
r = a.add_to_timeline([mid], V()[2].start + 2 * TPS); ck("이미지 얹기", r["ok"], r.get("error", ""))
idle(); im = next(c for t, c in a._ed.timeline.clips() if c.media == mid)
r = a.do("set_clip", {"clip_id": im.id, "data": {"xf": {"x": 100, "y": 100, "w": 600, "h": 338}}}); ck("이미지 크기", r["ok"], r.get("error", "")); idle()
im = next(c for t, c in a._ed.timeline.clips() if c.media == mid); s = next(x for x in a._ed.timeline.seams if x.kind == "nfc" and x.right == V()[1].id); print("컷 연결", s.p.get("method"), s.pre // F, s.post // F)
base = export("전"); key0 = {x.id: a._last_load for x in v[:1]}
v = V(); P = [dict(clip_id=v[0].id, mode="in", z=1.25, x=.4, y=.3), dict(clip_id=v[1].id, mode="hold", z=1.3, x=.6, y=.35), dict(clip_id=v[2].id, mode="out", z=1.4, x=.5, y=.5, ease=True), dict(clip_id=v[3].id, mode="in", z=1.5, x=.3, y=.7)]
t = time.time(); r = a.batch([("set_punch", x) for x in P], "펀치 인"); ck("넣기", r["ok"], r.get("error", "")); live = len(a._zoom_live) if time.sleep(.5) is None else 0
idle(); print(f"확대 조각 준비 {time.time() - t - 2:.0f}초 · 준비 전 바로 보기 {live}곳"); rows = played(); punched = export("후"); tl = a._ed.timeline; v = V()
ck("기다릴 것 없음", not a._zoom_live, a._zoom_live[:2])
s = next(x for x in tl.seams if x.kind == "nfc" and x.right == v[1].id); cut = v[1].start; D = next(x for x in tl.seams if x.kind == "tr_dissolve"); dc = v[2].start
from nfcore import resolve
from nfcedit import prep
_p = a._ed.project; _by = _p.media_by_id(); _sig = {m.id: m.sig for m in _p.media}; has = lambda k: os.path.exists(prep.render_path(a._cache, k))
_, _, lv = punch.apply(tl, resolve.video_segments(tl, _sig, cached=has, images=frozenset(m.id for m in _p.media if m.kind == "image")), _sig, _by, prep.view_size(tl.size))
def want(t): return next(f for x, y, f in lv if x <= t < y)(t)                # 끄는 동안 바로 보이는 값과도 같은지 함께 본다
print("컷 연결", s.p.get("method"), s.pre // F, s.post // F)
T = sorted({v[0].start + 3 * F, v[0].start + v[0].dur // 2, cut - s.pre - 2 * F, cut - F, cut, cut + F, cut + s.post // 2 // F * F, cut + s.post - F, cut + s.post, cut + s.post + F, v[1].start + v[1].dur // 2, dc - D.pre - 2 * F, dc, dc + D.post + 2 * F,
            im.start + F, im.start + im.dur // 2, *(v[3].start - v[3].src_in + k * 10 * TPS + e * F for k in (1, 2) for e in (-1, 0, 1)), v[3].end - F})
wp = ws = wg = 0
for t in T:
    if not 0 <= t < tl.end: continue
    x = t / TPS; e = grab(punched, x); q, src = play_frame(rows, x); m1, s1 = float(np.abs(e.astype(int) - q).mean()), shift(e, q); line = f"{x:7.3f}초 {src} 재생↔내보내기 차이 {m1:.2f} 어긋남 {s1:.3f}px"
    wp, ws = max(wp, m1), max(ws, s1)
    soft = dc - D.pre <= t < dc + D.post or im.start <= t < im.end
    if not soft:
        z, X, Y = want(t); M = np.float32([[1 / z, 0, X * 1920 * (1 - 1 / z)], [0, 1 / z, Y * 1080 * (1 - 1 / z)]]); w = cv2.warpAffine(grab(base, x), M, (1920, 1080), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        g = shift(w, e); wg = max(wg, g); line += f" · 정한 배율 {z:.3f}과 어긋남 {g:.3f}px 평균차 {np.abs(w.astype(int) - e).mean():.2f}"
    print("  ", line)
ck("재생 = 내보내기", wp < 4 and ws < .6, f"차이 {wp:.2f} · 어긋남 {ws:.3f}px"); ck("정한 배율·자리대로", wg < 1.2, f"{wg:.3f}px")
n0, n1 = (int(cv2.VideoCapture(p).get(7)) for p in (base, punched)); ck("길이 그대로", n0 == n1, f"{n0} {n1}")
# 자르고 옮겨도 다시 만들지 않음
made = set(os.listdir(a._cache + "/render")); a.do("split", {"t": v[3].start + 7 * TPS}); a.do("drag_clips", {"clip_ids": [V()[-1].id], "dt": 5 * TPS}); idle()
new = {x for x in set(os.listdir(a._cache + "/render")) - made if x.startswith("punch")}; ck("자르고 옮겨도 다시 만들지 않음", not new and not a._zoom_live, sorted(new))
print("실패: " + (", ".join(bad) if bad else "없음")); os.system(f"rm -rf {d}"); os._exit(bool(bad))

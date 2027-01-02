"""중간본 63: 이미지에 넣은 효과(나타나기·사라지기·떠다니기)를 재생·내보내기 화면으로 만든 것이 계산(gfx.move)과 같은지 픽셀로 견준다.
    pcenv파이썬 lab/132_ani_render.py"""
import os, subprocess, sys, tempfile, time
import cv2, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfcore import gfx, resolve                                    # noqa: E402
from nfcore.model import Clip, Media, Timeline, Track              # noqa: E402
from nfcore.time import TPS                                        # noqa: E402
from nfcedit import prep                                           # noqa: E402
from nfcedit.media import tools                                    # noqa: E402

F, W, H = TPS // 24, 1920, 1080
d = tempfile.mkdtemp(); fails = []
rng = np.random.default_rng(3)
img = cv2.resize(rng.integers(40, 230, (9, 16, 3), np.uint8), (640, 360), interpolation=cv2.INTER_CUBIC)
img = np.dstack([img, np.full((360, 640), 255, np.uint8)]); cv2.circle(img, (320, 180), 60, (255, 255, 255, 255), 6); cv2.rectangle(img, (0, 0), (90, 70), (0, 0, 0, 0), -1)
cv2.imwrite(d + "/그림.png", img)
m = Media(id="m", path=d + "/그림.png", kind="image", dur=3600 * TPS, size=(640, 360), sig="s")


def want(c, xf, t):
    """계산대로 그린 화면 (검은 바탕)."""
    s = gfx.move(gfx.ani(c), c.dur, t - c.start); w, h = xf["w"], xf["h"]
    p = cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32); p[:, :, :3] *= p[:, :, 3:] / 255
    for side, q in s["rv"]:
        n = int((w if side in "lr" else h) * q + .5); keep = np.zeros((h, w, 1), np.float32)
        keep[{"l": np.s_[:, :n], "r": np.s_[:, w - n:], "u": np.s_[:n], "d": np.s_[h - n:]}[side]] = 1; p *= keep
    z = s["k"]; A = np.float32([[z, 0, xf["x"] + w / 2 * (1 - z) + s["dx"] + (z - 1) / 2], [0, z, xf["y"] + h / 2 * (1 - z) + s["dy"] + (z - 1) / 2]])
    return cv2.warpAffine(p, A, (W, H), flags=cv2.INTER_LINEAR)[:, :, :3] * s["a"]


def frame(path, i):
    r = subprocess.run([tools()[0], "-v", "error", "-i", path, "-vf", f"select=eq(n\\,{i})", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(H, W, 3).astype(np.float32)


def check(name, fx, xf, s0=0, a=0, n=48, dur=96):
    c = Clip(id="c", media="m", start=s0 * F, dur=dur * F, src_in=0, kind="media", data={"xf": xf, "ani": gfx.clean_ani(fx)})
    seg = resolve.Seg((s0 + a) * F, n * F, "comp", "", 0, "", over=("c",)); by = {"m": m}; t0 = time.time()
    spec = prep.comp_spec(seg, {"c": c}, by, (W, H), (24, 1)); key = prep.comp_key(seg, {"c": c}, by, {"m": "s"}, (W, H), (24, 1)); out = prep.render_comp(d, key, spec); sec = time.time() - t0
    worst = 0, 0
    for i in sorted({0, 1, 3, 5, 9, 13, n // 2, n - 9, n - 4, n - 1}):
        g, w = frame(out, i), want(c, xf, seg.start + i * F)
        y = lambda q: cv2.GaussianBlur(q.mean(2), (5, 5), 0)                                     # noqa: E731
        worst = max(worst, (float(np.abs(y(g) - y(w)).mean() * W * H / max(1, xf["w"] * xf["h"])), i))
    ok = worst[0] < 4; print("통과" if ok else "실패", name, f"네모 안 평균 차이 {worst[0]:.2f} (장 {worst[1]}) · {sec:.1f}초", flush=True); ok or fails.append(name)


box = {"x": 401, "y": 300, "w": 800, "h": 450}
check("페이드 들어오기", {"in": {"k": "fade", "d": .5}}, box)
check("페이드 나가기", {"out": {"k": "fade", "d": .5}}, box, a=48)
for q in "lrud":
    check("미끄러지기 " + q, {"in": {"k": "slide", "d": .6, "dir": q, "dist": 300}, "out": {"k": "slide", "d": .5, "dir": q, "dist": 200}}, box, n=96)
    check("드러나기 " + q, {"in": {"k": "reveal", "d": .7, "dir": q}, "out": {"k": "reveal", "d": .5, "dir": {"l": "r", "r": "l", "u": "d", "d": "u"}[q]}}, box, n=96)
check("커지기", {"in": {"k": "grow", "d": .5}, "out": {"k": "grow", "d": .5}}, box, n=96)
check("떠다니기", {"loop": {"k": "drift", "amp": 14, "sec": 5}}, box, n=96)
check("떠다니기 + 커지기 + 미끄러지기", {"in": {"k": "grow", "d": .5}, "loop": {"k": "drift", "amp": 14, "sec": 3, "ph": 1.3}, "out": {"k": "slide", "d": .5, "dir": "r", "dist": 300}}, box, n=96)
check("클립 중간에서 시작하는 조각", {"in": {"k": "fade", "d": 1.5}, "loop": {"k": "drift", "amp": 20, "sec": 4}}, box, s0=10, a=17)
check("화면 밖으로 나간 그림", {"in": {"k": "slide", "d": .5, "dir": "l", "dist": 500}, "loop": {"k": "drift", "amp": 30, "sec": 4}}, {"x": -200, "y": 800, "w": 800, "h": 450})
check("화면을 꽉 채운 그림", {"in": {"k": "fade", "d": .5}, "loop": {"k": "drift", "amp": 10, "sec": 5}}, {"x": 0, "y": 0, "w": 1920, "h": 1080})
print("실패: " + (", ".join(fails) or "없음")); sys.exit(bool(fails))

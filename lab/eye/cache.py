"""B 시험 1단계: 컷 31개를 24fps · 480x270 회색 그림으로 꺼내 둔다 (편집기와 같은 24fps 맞춤).
    python lab/eye/cache.py <컷 폴더> <결과 폴더>"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "..", "app"))
import cv2, numpy as np  # noqa: E402,E401
from nfcedit import seamwork as sw  # noqa: E402
sw.setup(ffmpeg="ffmpeg", ffprobe="ffprobe")
D, O = sys.argv[1:3]; os.makedirs(O, exist_ok=True)
for n in sorted(os.listdir(D)):
    out = os.path.join(O, n[:2] + ".npy")
    if os.path.exists(out): continue
    p = os.path.join(D, n); r = [0, sw.conform_frames(p) * sw.FRAME]; j = sw.SeamJob(p, r, p, r)
    g = np.stack([cv2.resize(cv2.cvtColor(j.A.get(i), 6), (480, 270), interpolation=cv2.INTER_AREA) for i in range(j.A.n)]); j.close(); np.save(out, g)
    d = np.array([np.abs(cv2.GaussianBlur(a, (0, 0), 2).astype(int) - cv2.GaussianBlur(b, (0, 0), 2)).mean() for a, b in zip(g, g[1:])])
    cut = [int(i) + 1 for i in np.nonzero(d > max(8, 6 * np.median(d)))[0]]; print(n[:2], n[3:22], g.shape[0], "안쪽 장면 전환", cut, "움직임", round(float(np.median(d)), 2), flush=True)

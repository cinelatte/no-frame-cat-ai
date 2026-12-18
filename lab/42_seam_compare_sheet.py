"""편집기에서 컷 연결을 처리한 재생 화면 ↔ 0.1.13이 저장한 결과 영상: 컷 연결 앞뒤 프레임을 나란히.

python3 lab/42_seam_compare_sheet.py A.mp4 B.mp4 OLD_0113_OUTPUT.mp4 방법 out.jpg
- 편집기 쪽은 실제 재생 목록(처리 구간·색감 화면 캐시 포함)에서 프레임을 뽑는다.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcedit import prep  # noqa: E402
from nfcore import resolve  # noqa: E402
from nfcore.time import TPS  # noqa: E402

a_src, b_src, old, method, out = sys.argv[1:6]
events = []
api = Api(tempfile.mkdtemp(prefix="nfcsheet_"), notify=events.append)
work = tempfile.mkdtemp(prefix="nfcsrc_")
paths = []
for i, p in enumerate((a_src, b_src)):
    q = os.path.join(work, f"cut{i + 1}.mp4")
    shutil.copy(p, q)
    paths.append(q)
api.import_media(paths)


def wait(cond, sec):
    t = time.time()
    while time.time() - t < sec:
        if cond():
            return
        time.sleep(0.5)
    raise SystemExit("시간 초과")


wait(lambda: any(e.get("type") == "toast" for e in events), 600)
s = next(x for x in api._ed.timeline.seams if x.kind == "nfc")
if s.p["method"] != method:
    n0 = len(events)
    api.seam_choose(s.left, s.right, method)
    wait(lambda: any(e.get("type") == "toast" for e in events[n0:]), 600)
tl = api._ed.timeline
s = next(x for x in tl.seams if x.kind == "nfc")
need = (1 if s.pre or s.post else 0) + (1 if any(x.kind == "grade" for x in tl.find(s.right)[1].fx) else 0)
p = api._ed.project
sigs = {m.id: m.sig for m in p.media}
by = p.media_by_id()


def segs():
    return resolve.video_segments(p.timeline, sigs, cached=lambda k: os.path.exists(prep.render_path(api._cache, k)))


wait(lambda: [g.kind for g in segs()].count("cache") >= need, 900)
api._q.close()
F = tl.frame
cut = tl.find(s.left)[1].end // F
print("방법", s.p["method"], "컷", cut, "처리 구간", s.pre // F, s.post // F, "전체", tl.end // F)


def tl_frame(f):
    t = f * F
    g = next(g for g in segs() if g.start <= t < g.end)
    path = prep.render_path(api._cache, g.ref) if g.kind == "cache" else by[g.ref].path
    at = (g.src_in + t - g.start) / TPS
    return grab(path, at)


def grab(path, at, w=640):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, at - 0.25 / 24):.6f}", "-i", path, "-frames:v", "1",
                        "-vf", f"scale={w}:-2", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True)
    h = len(r.stdout) // (w * 3)
    return np.frombuffer(r.stdout, np.uint8).reshape(h, w, 3)


def psnr(a, b):
    d = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if d < 1e-9 else 10 * np.log10(255 ** 2 / d)


rows, vals = [], []
frames = list(range(cut - s.pre // F - 2, cut + s.post // F + 3, max(1, (s.pre + s.post) // F // 10)))
from nfcedit import seamwork as sw  # noqa: E402
from nfc import cadence, io as nio  # noqa: E402
OLD = cadence.Retimed(nio.FrameSource(old), sw.cadence_of(old))   # 예전 결과도 24fps로 같은 방식 정리
OLD.method = "opencv"


def old_frame(f, w=640):
    g = OLD.get(f)
    return cv2.resize(g, (w, int(round(g.shape[0] * w / g.shape[1] / 2) * 2)), interpolation=cv2.INTER_AREA)


for f in frames:
    x, y = old_frame(f), tl_frame(f)
    v = psnr(x, y)
    vals.append(v)
    row = np.hstack([x, np.full((x.shape[0], 8, 3), 255, np.uint8), y])
    lab = f"frame {f} ({'cut-' if f < cut else 'cut+'}{abs(f - cut)})  PSNR {v:.1f} dB"
    cv2.putText(row, lab, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4)
    cv2.putText(row, lab, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    rows.append(row)
head = np.full((40, rows[0].shape[1], 3), 255, np.uint8)
cv2.putText(head, "previous NO FRAME CAT result", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
cv2.putText(head, "editor playback (new)", (rows[0].shape[1] // 2 + 12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
cv2.imwrite(out, np.vstack([head] + rows), [cv2.IMWRITE_JPEG_QUALITY, 88])
print("PSNR 최저/평균:", round(min(vals), 1), round(float(np.mean(vals)), 1))

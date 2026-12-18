"""점수 기준 맞추기용: 컷 연결 하나를 실제로 분석·시험하면서, 방법마다 점수를 매기는 순간의 화면(작은 회색)을 저장한다.
python3 lab/50_score_capture.py 이름 A.mp4 B.mp4 [저장 폴더]  → 폴더/이름.npz (방법별 프레임·z0·z1·이름·당시 점수)"""
import os
import shutil
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ["NFC_SEAM_AUTO"] = "1"
from nfcedit import seamscore  # noqa: E402
from nfcedit.api import Api  # noqa: E402

name, a, b = sys.argv[1:4]
out_dir = sys.argv[4] if len(sys.argv) > 4 else "/tmp/sset/cap"
got = []
orig = seamscore.score


def rec(frames, z0, z1, *k, **kw):
    v = sys._getframe(1).f_locals.get("v") or {}
    s = orig(frames, z0, z1, *k, **kw)
    got.append({"key": v.get("key"), "pick": v.get("pick"), "label": v.get("label"), "frames": np.stack(frames),
                "z0": z0, "z1": z1, "old": s["total"]})
    return s


seamscore.score = rec
ev = []
api = Api(tempfile.mkdtemp(prefix="cap_"), notify=ev.append)
w = tempfile.mkdtemp()
ps = []
for i, p in enumerate((a, b)):
    q = os.path.join(w, f"{i + 1}_{os.path.basename(p)}")
    shutil.copy(p, q)
    ps.append(q)
t0 = time.time()
api.import_media(ps)
while time.time() - t0 < 900 and not any(e.get("type") == "toast" for e in ev):
    time.sleep(0.5)
s = next((x for x in api._ed.timeline.seams if x.kind == "nfc"), None)
kind = None
for path in os.listdir(os.path.join(api._cache, "seam")):
    if path.endswith(".json") and not path.startswith("still"):
        import json
        d = json.load(open(os.path.join(api._cache, "seam", path)))
        kind = d.get("kind")
api._close()
np.savez_compressed(os.path.join(out_dir, name + ".npz"),
                    meta=np.array([{k: v for k, v in g.items() if k != "frames"} for g in got], dtype=object),
                    kind=np.array([kind], dtype=object),
                    **{f"f{i}": g["frames"] for i, g in enumerate(got)})
print(name, f"{time.time() - t0:.0f}초", "적용:", s and s.p.get("method"), "·", [(g["label"], g["old"]) for g in got])

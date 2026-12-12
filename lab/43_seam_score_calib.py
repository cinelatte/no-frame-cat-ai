"""이어 붙이는 방법마다 매끄러움 점수를 재서, 사람이 본 판단과 맞는지 맞대어 본다.
python3 lab/43_seam_score_calib.py A.mp4 B.mp4 [예전결과.mp4 시작프레임 끝프레임]"""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import numpy as np
from nfcedit import seamwork as sw, seamscore as sc
from nfc import io as nio
from nfcore.time import TPS

sw.setup(ffmpeg="ffmpeg", ffprobe="ffprobe")
a, b = sys.argv[1:3]
ia, ib = nio.probe(a), nio.probe(b)
ra = (0, int(round(ia["n"] / float(ia["fps"]) * TPS))); rb = (0, int(round(ib["n"] / float(ib["fps"]) * TPS)))
sj = sw.SeamJob(a, ra, b, rb)
res = sj.analyze()
print("후보:", [(c["kind"], c.get("a"), c.get("b"), c.get("grade")) for c in res["cands"]])
variants = []
cuts = [i for i, c in enumerate(res["cands"]) if c["kind"] == "cut"][:3]
for i in cuts:
    for name, o in (("모핑", {"blend": "morph"}), ("디졸브", {"blend": "dissolve"}), ("바로 붙이기", {"morph": False})):
        variants.append((f"후보{i + 1} {name}", sj._raw[i], o, False))
for i, c in enumerate(res["cands"]):
    if c["kind"] == "overlap":
        variants.append((f"후보{i + 1} 겹치기", sj._raw[i], {}, False))
variants.append(("하드컷(색감)", sw.hardcut_cand(sj), {}, False))
variants.append(("그냥 붙이기", sw.hardcut_cand(sj), {"color": False}, True))
rows = []
for name, cand, o, plain in variants:
    t = time.time()
    dec = sj.decide(cand, o)
    fr, z0, z1 = sj.timeline_frames(dec, plain=plain)
    g = [sc.small(f) for f in fr]
    s = sc.score(g, z0, z1)
    rows.append((s["total"], name, s, dec["ramp"], time.time() - t))
if len(sys.argv) > 5:
    old, f0, f1 = sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    fr = nio.read_frames(old, f0 - 40, (f1 - f0) + 80)
    g = [sc.small(f) for f in fr]
    s = sc.score(g, 40, 40 + (f1 - f0))
    rows.append((s["total"], "예전 판 결과 (사람: 깔끔)", s, None, 0))
for tot, name, s, r, dt in sorted(rows, key=lambda x: x[0]):
    print(f"{tot:7.2f}  {name:<22} {sc.describe(s):<40} 속도맞춤 {r}  ({dt:.1f}초)")

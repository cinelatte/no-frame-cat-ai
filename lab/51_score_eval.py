"""저장해 둔 시험 화면(lab/50)으로 점수 방식을 견준다: 쌍마다 1위 방법과, 정답이 있는 쌍은 맞았는지.
python3 lab/51_score_eval.py [폴더] [자세히: 쌍 이름]"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit import seamscore as sc  # noqa: E402
from nfcedit.seams import SeamDesk  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else "/tmp/sset/cap"
SHOW = sys.argv[2] if len(sys.argv) > 2 else None
# 정답: 이 방법이 1위여야 함 / 이 방법은 1위면 안 됨
TRUTH = {"P1_scene12": ({"cut"}, {"dissolve", "morph"})}
for n in ("S1", "S2", "S3", "S4", "S5", "S6"):     # 이어진 영상 하나를 나눈 것: 바로 붙이기가 맞다
    TRUTH[n] = ({"cut"}, {"dissolve", "morph"})
ok = tot = old_ok = 0
for f in sorted(os.listdir(D)):
    if not f.endswith(".npz"):
        continue
    name = f[:-4]
    z = np.load(os.path.join(D, f), allow_pickle=True)
    meta, kind = list(z["meta"]), z["kind"][0]
    vs = []
    for i, m in enumerate(meta):
        s = sc.score(list(z[f"f{i}"]), m["z0"], m["z1"])
        vs.append({"key": m["key"], "pick": m["pick"], "label": m["label"], "opts": {}, "where": "", "score": s, "old": m["old"],
                   "rank": int((m["label"] or "").endswith("2"))})
    rk = SeamDesk._ranking(vs, kind)
    best = rk[0]["key"]
    # 전 방식: 전 점수(score_v1) + 전 순위 (0.15 단위 · 시험 순서 · 하드컷 자리면 하드컷 먼저)
    for i, m in enumerate(meta):
        vs[i]["v1"] = sc.score_v1(list(z[f"f{i}"]), m["z0"], m["z1"])["total"]
    hard = bool((kind or {}).get("hardcut"))
    old_i = sorted(range(len(vs)), key=lambda i: (0 if hard and vs[i]["key"] == "hardcut" else 1, round(vs[i]["v1"] / 0.15), i))[0]
    old_best = vs[old_i]["key"]
    if name in TRUTH:
        old_ok += old_best in TRUTH[name][0]
    mark = ""
    if name in TRUTH:
        want, bad = TRUTH[name]
        good = best in want
        ok += good
        tot += 1
        mark = "맞음" if good else "틀림"
    print(f"{name:12s} 1위 {rk[0]['label']:18s} ({rk[0]['score']:.2f}) {mark:4s} | 전 1위 {vs[old_i]['label']}")
    if SHOW and SHOW in name:
        for r in rk:
            v = vs[r["vi"]]
            print(f"      {r['label']:18s} {r['score']:7.2f}  전 {v['v1']:6.2f}  {sc.describe(v['score'])}")
print(f"정답 있는 쌍: 바꾼 뒤 {ok}/{tot} 맞음 · 바꾸기 전 {old_ok}/{tot} 맞음")

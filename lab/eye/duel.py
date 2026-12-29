"""B 시험 3단계: 57의 규칙과 맞대결. 가르칠 때 쓰지 않은 이음새에서, 누가 덜 어색한 방법을 고르는지.
    python lab/eye/duel.py <모델.pt> <맞대결 폴더> <진짜 후보 폴더> [이어서 잴 때 덧붙일 이름]"""
import glob, json, os, sys
import numpy as np, torch
from train import Eye, T
M, D, RL = sys.argv[1:4]; torch.set_num_threads(2); net = Eye().to(memory_format=torch.channels_last); net.load_state_dict(torch.load(M, weights_only=True)); net.eval()


def eye(f, cut, z0, z1):
    """이음 앞뒤를 9장씩 훑어 가장 어색한 곳의 값."""
    lo, hi = max(0, max(z0, cut - 24) - 5), min(len(f) - T, max(cut, min(z1, cut + 14)) - 3); w = list(range(lo, max(lo, hi) + 1, 2)); w = sorted(set(w) | {min(max(cut - 4, 0), len(f) - T), min(max(cut - 5, 0), len(f) - T)}); out = []
    with torch.no_grad(), torch.autocast("cpu", torch.bfloat16):
        for i in range(0, len(w), 8): out.append(net(torch.from_numpy(np.stack([f[k:k + T] for k in w[i:i + 8]])).to(memory_format=torch.channels_last)).float().numpy())
    return float(np.concatenate(out).max())


def pick57(rows):
    """57이 실제로 고르는 것: 위 두 후보의 바로 붙이기가 통과하면 섞는 방법은 보지 않는다."""
    r = sorted(rows, key=lambda v: v["rank57"]); c = [v for v in r if v["key"] == "cut" and v["check"]["pass"] and v.get("rank", 0) < 2]; return (c or r)[0]


def say(name, res):
    a = np.array([[x[k] for k in ("p57", "peye", "best", "rand")] for x in res]); print(f"\n[{name}] 이음새 {len(a)}곳"); lab = ("57 규칙", "눈 모델", "가장 좋은 것", "아무거나")
    for i, l in enumerate(lab): print(f"  {l}: 어색함 평균 {a[:, i].mean():.3f} · 눈에 띄는 것(1 넘음) {int((a[:, i] > 1).sum())}곳")
    d = a[:, 0] - a[:, 1]; print(f"  눈 모델이 더 나음 {int((d > .1).sum())} · 같음 {int((abs(d) <= .1).sum())} · 57이 더 나음 {int((d < -.1).sum())}")


res = []; P = [0, 0, 0]
for p in sorted(glob.glob(D + "/*.json")):
    j = json.load(open(p)); R = j["rows"]
    if j["hard"] or len(R) < 2 or "awk" not in R[0]: continue
    Z = np.load(p[:-5] + ".npz")
    for v in R: v["eye"] = eye(Z[str(v["id"])], v["cut"], v["z0"], v["z1"])
    a, b = pick57(R), min(R, key=lambda v: v["eye"]); res.append({"name": j["name"], "p57": a["awk"], "peye": b["awk"], "best": min(v["awk"] for v in R), "rand": float(np.mean([v["awk"] for v in R])), "k57": a["label"], "keye": b["label"], "i57": a["id"], "ieye": b["id"]})
    for x in R:
        for y in R:
            if x["awk"] > y["awk"] + .3 and x["awk"] > 1: P[0] += 1; P[1] += x["rank57"] > y["rank57"]; P[2] += x["eye"] > y["eye"]
    json.dump(j, open(p, "w"), ensure_ascii=False)
if res:
    for x in res: print(f"  {x['name']:<10} 57 {x['p57']:.2f} {x['k57']:<18} 눈 {x['peye']:.2f} {x['keye']:<18} 최선 {x['best']:.2f}")
    say("처음 보는 장면으로 만든 이음새 (정답을 앎)", res); print(f"  뚜렷이 다른 두 방법을 놓고 나은 쪽을 맞힘: 57 {P[1] / P[0]:.1%} · 눈 {P[2] / P[0]:.1%} ({P[0]}쌍)"); json.dump(res, open(D + "/../duel_res.json", "w"), ensure_ascii=False)
R = json.load(open(RL + "/real.json")); L = json.load(open(RL + "/labels.json")); P = [0, 0, 0]; res = []
for s in sorted(map(int, L)):
    r = sorted((x for x in R if x["seam"] == s), key=lambda x: x["id"])
    for x in r: x["eye"] = eye(np.load(f"{RL}/{s:02d}_{x['id']}.npy"), x["cut"], x["cut"] - x["pre"], x["cut"] + x["post"]); x["lab"] = L[str(s)][x["id"]]
    a, b = min(r, key=lambda x: x["rank57"]), min(r, key=lambda x: x["eye"]); print(f"  {s} {r[0]['key'][3:44]:<42} 57 {a['method']} {a['lab']} · 눈 {b['method']} {b['lab']} · 최선 {min(x['lab'] for x in r)}", [(x["method"], x["lab"], round(x["eye"], 1)) for x in sorted(r, key=lambda x: x["eye"])] if s >= 3 else "(가르친 장면)")
    if s < 3: continue
    res.append({"p57": a["lab"], "peye": b["lab"], "best": min(x["lab"] for x in r), "rand": float(np.mean([x["lab"] for x in r]))})
    for x in r:
        for y in r:
            if x["lab"] - y["lab"] >= 1: P[0] += 1; P[1] += x["rank57"] > y["rank57"]; P[2] += x["eye"] > y["eye"]
say("진짜 이음새 (가린 채 눈으로 매긴 0~3점)", res); print(f"  뚜렷이 다른 두 방법: 57 {P[1] / P[0]:.1%} · 눈 {P[2] / P[0]:.1%} ({P[0]}쌍)")

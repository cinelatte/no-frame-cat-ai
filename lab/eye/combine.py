"""B 시험 2차: 57이 잰 값과 눈 모델을 함께 보고 고르기. 가르칠 이음새에서 배운 무게로 처음 보는 이음새를 고른다.
    python lab/eye/combine.py <모델.pt | 이름#.pt = 빼 둔 모델 0·1과 모두 배운 -1> <가르칠 폴더> <진짜 후보 폴더> <맞대결 폴더> [맞대결 폴더 …]"""
import glob, json, os, sys
import cv2, numpy as np
import synth as S
from duel_eye import eye, load
FLOOR = .5            # 이보다 매끄러우면 눈에 보이지 않으므로 똑같이 좋은 것으로 친다


def local(f, c, z0, z1):
    """한 군데만 한 장 사이에 튀는 정도: 이음 근처 걸음마다, 칸별 변화가 가까운 다른 걸음들보다 얼마나 큰지 (원래 장면을 몰라도 잴 수 있음)."""
    lo, hi = max(1, max(z0, c - 16)), min(len(f) - 1, min(max(z1, c), c + 6) + 1); a, b = max(1, lo - 8), min(len(f) - 1, hi + 8); st = {d: S.block(f[d - 1], f[d]) for d in range(a, b + 1)}; best = 0.0
    for d in range(max(lo, c - 14), min(hi, c + 6) + 1):
        near = [st[x] for x in st if 1 <= abs(x - d) <= 7]
        if len(near) < 4: continue
        n = cv2.dilate(np.percentile(np.stack(near), 85, axis=0).astype(np.float32), np.ones((25, 25))); best = max(best, float(((st[d] - n) / (5 + .55 * n)).max()))
    return best


NAMES = ["pop", "wobble", "jerk", "blur", "tone", "ratio", "spike", "peak", "ghost", "ghost_long", "cut", "overlap", "local", "eye", "eye2", "pass"]


def feat(v):
    s, k, g = v["score"], v["check"], v.get("ghost") or {"area": 0, "n": 0}; l = lambda x: float(np.log1p(max(0, x or 0)))  # noqa: E731
    return [l(s["pop"]), l(s["wobble"]), l(s["jerk"]), l(s["blur"]), l(s["tone"]), l(k.get("ratio")), l(k.get("spike")), l(k.get("peak")), l(g["area"]), l(g["area"]) * (g["n"] >= 8), float(v["key"] == "cut" or v.get("method") == "cut"), float((v.get("key") if "z0" in v else v.get("method")) == "overlap"), l(v["local"]), v["eye"], max(0, v["eye"]), float(not k.get("pass", True))]


def sets(D, net, folds=None):                  # folds: 가르칠 때 그 장면을 빼 둔 모델 둘 (제 답을 외운 값으로 배우지 않게)
    out = []; ids = sorted({os.path.basename(p)[:2] for p in glob.glob(D + "/*.json")}); full = net
    for p in sorted(glob.glob(D + "/*.json")):
        j = json.load(open(p)); R = j["rows"]; net = folds[ids.index(j["cid"]) % 2] if folds else full
        if j["hard"] or len(R) < 2 or "awk" not in R[0]: continue
        if "local" not in R[0] or j.get("eyev") != net.tag:
            Z = np.load(p[:-5] + ".npz")
            for v in R: v["eye"] = eye(net, Z[str(v["id"])], v["cut"], v["z0"], v["z1"]); v["local"] = local(Z[str(v["id"])], v["cut"], v["z0"], v["z1"])
            j["eyev"] = net.tag; json.dump(j, open(p, "w"), ensure_ascii=False)
        for v in R: v["cost"] = max(FLOOR, v["awk"])
        out.append(j)
    return out


def fit(J, use, lam):
    """쌍마다 '더 나은 쪽'을 맞히는 무게 (곧은 식)."""
    X, W = [], []
    for j in J:
        R = j["rows"]
        for a in R:
            for b in R:
                d = np.log(a["cost"]) - np.log(b["cost"])
                if d > .12: X.append(np.array(a["f"])[use] - np.array(b["f"])[use]); W.append(min(d, 1.5) / len(R))
    X, W = np.array(X), np.array(W); sd = X.std(0) + 1e-6; Z = X / sd; w = np.zeros(len(use))
    for _ in range(60):
        p = 1 / (1 + np.exp(-Z @ w)); g = Z.T @ (W * (p - 1)) + lam * w; H = (Z * (W * p * (1 - p))[:, None]).T @ Z + lam * np.eye(len(w)); w -= np.linalg.solve(H, g)
    return w / sd


def pick57(R):
    r = sorted(R, key=lambda v: v["rank57"]); c = [v for v in r if v["key"] == "cut" and v["check"]["pass"] and v.get("rank", 0) < 2]; return (c or r)[0]


def score(J, choose): return np.array([choose(j["rows"])["cost"] for j in J])  # noqa: E704


def by(w, use): return lambda R: min(R, key=lambda v: float(np.array(v["f"])[use] @ w))  # noqa: E704


if __name__ == "__main__":
    M, TR, RL, TE = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]; net = load(M.replace("#", "-1")); J = sets(TR, net, [load(M.replace("#", f)) for f in "01"] if "#" in M else None); print("가르칠 이음새", len(J), "후보", sum(len(j["rows"]) for j in J))
    for j in J:
        for v in j["rows"]: v["f"] = feat(v)
    ids = sorted({j["cid"] for j in J}); ix = lambda *n: [NAMES.index(x) for x in n]; base = ix("pop", "wobble", "jerk", "blur", "tone", "ratio", "spike", "peak", "ghost", "ghost_long", "cut", "overlap", "pass"); SETS = {"57의 값만 다시 무게": base, "+국소 튐": base + ix("local"), "+눈": base + ix("eye", "eye2"), "+국소 튐+눈": base + ix("local", "eye", "eye2"), "국소 튐+두 겹+눈": ix("local", "ghost", "ghost_long", "blur", "eye", "eye2", "overlap")}
    print(f"57 그대로: {score(J, pick57).mean():.3f} · 최선 {score(J, lambda R: min(R, key=lambda v: v['cost'])).mean():.3f} · 아무거나 {np.mean([np.mean([v['cost'] for v in j['rows']]) for j in J]):.3f} · 눈만 {score(J, lambda R: min(R, key=lambda v: v['eye'])).mean():.3f} · 국소 튐만 {score(J, lambda R: min(R, key=lambda v: v['local'])).mean():.3f}")
    best = None                                       # 무엇을 볼지는 가르칠 이음새 안에서만 정한다 (컷 하나씩 빼고 맞혀 보기)
    for n, u in SETS.items():
        for lam in (.3, 1, 3, 10):
            c = np.concatenate([score([j for j in J if j["cid"] == i], by(fit([j for j in J if j["cid"] != i], u, lam), u)) for i in ids]).mean()
            if best is None or c < best[0]: best = (c, n, lam)
            print(f"  {n:<14} 누름 {lam:<4} 빼고 맞히기 {c:.3f}")
    _, n, lam = best; u = SETS[n]; w = fit(J, u, lam); print("고른 식:", n, lam, {NAMES[i]: round(float(x), 2) for i, x in zip(u, w)}); json.dump({"use": [NAMES[i] for i in u], "w": [float(x) for x in w]}, open(M.replace("#", "") + ".mix.json", "w"), ensure_ascii=False)
    for D in TE:
        K = sets(D, net)
        for j in K:
            for v in j["rows"]: v["f"] = feat(v)
        a, b, c, o = score(K, pick57), score(K, by(w, u)), score(K, lambda R: min(R, key=lambda v: v["eye"])), score(K, lambda R: min(R, key=lambda v: v["cost"])); d = a - b; r = np.random.default_rng(0); bs = np.array([d[r.integers(0, len(d), len(d))].mean() for _ in range(4000)])
        print(f"\n[{os.path.basename(D)}] {len(K)}곳  57 {a.mean():.3f} (눈에 띔 {int((a > 1).sum())}) · 눈만 {c.mean():.3f} ({int((c > 1).sum())}) · 함께 {b.mean():.3f} ({int((b > 1).sum())}) · 최선 {o.mean():.3f} ({int((o > 1).sum())})\n  함께가 더 나음 {int((d > .1).sum())} · 같음 {int((abs(d) <= .1).sum())} · 57이 더 나음 {int((d < -.1).sum())} · 차이 {d.mean():.3f} (95% {np.percentile(bs, 2.5):.3f} ~ {np.percentile(bs, 97.5):.3f})")
        for j, x, y in zip(K, a, b):
            if abs(x - y) > .1: print("   ", j["name"], "57", round(x, 2), pick57(j["rows"])["label"], "| 함께", round(y, 2), by(w, u)(j["rows"])["label"])
    R = json.load(open(RL + "/real.json")); L = json.load(open(RL + "/labels.json")); A = []; P = [0, 0, 0]
    for s in sorted(map(int, L)):
        q = sorted((x for x in R if x["seam"] == s), key=lambda x: x["id"])
        for x in q:
            f = np.load(f"{RL}/{s:02d}_{x['id']}.npy"); z = (x["cut"] - x["pre"], x["cut"] + x["post"]); x["eye"], x["local"], x["lab"] = eye(net, f, x["cut"], *z), local(f, x["cut"], *z), L[str(s)][x["id"]]; x["f"] = feat(x); x["m"] = float(np.array(x["f"])[u] @ w)
        x57, xm = min(q, key=lambda x: x["rank57"]), min(q, key=lambda x: x["m"]); A.append((s, x57["lab"], xm["lab"], min(x["lab"] for x in q))); print("  진짜", s, q[0]["key"][3:40], "57", x57["method"], x57["lab"], "· 함께", xm["method"], xm["lab"], "" if s > 2 else "(가르친 장면)")
        if s > 2:
            for x in q:
                for y in q:
                    if x["lab"] - y["lab"] >= 1: P[0] += 1; P[1] += x["rank57"] > y["rank57"]; P[2] += x["m"] > y["m"]
    A = np.array([x[1:] for x in A if x[0] > 2]); print(f"[진짜 이음새 {len(A)}곳] 57 {A[:, 0].mean():.2f} · 함께 {A[:, 1].mean():.2f} · 최선 {A[:, 2].mean():.2f} · 쌍 57 {P[1] / P[0]:.1%} 함께 {P[2] / P[0]:.1%}")

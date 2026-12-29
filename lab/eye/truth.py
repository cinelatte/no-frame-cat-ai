"""맞대결 이음새의 정답: 원래 이어진 장면을 알고 있으므로, 방법마다 나온 화면이 '있어야 할 화면'에서 얼마나 벗어나는지·한 장 사이에 얼마나 튀는지 잰다.
    python lab/eye/truth.py <회색 그림 폴더> <맞대결 폴더>   → 각 json에 awk(어색함 비율, 1을 넘으면 눈에 띔)"""
import glob, json, sys, multiprocessing as mp
import cv2, numpy as np
import synth as S
G, D = sys.argv[1:3]


def one(p):
    j = json.load(open(p)); Z = np.load(p[:-5] + ".npz"); g = np.load(f"{G}/{j['cid']}.npy", mmap_mode="r"); cv2.setNumThreads(1); B = S.Other(np.random.default_rng(0), 0)
    for k in ("s", "dx", "dy", "gain", "bias", "soft"): setattr(B, k, j["B"][k])
    B.w = cv2.resize(np.float32(j["B"]["w"]), (S.W, S.H)); tb, kb = j["tb"], j["kb"]; memo = {}
    def ref(x, w):
        x = round(float(x) * 4) / 4; key = (x, round(w, 2))
        if key not in memo:
            i = int(min(max(x, 0), len(g) - 1)); f = x - i; u = g[i]
            memo[key] = B(u if f < .01 or i + 1 >= len(g) else S.morph(np.array(u), np.array(g[i + 1]), f), w)
        return memo[key]
    st = {}

    def step(x):
        x = min(max(x, 1), len(g) - 1)
        if x not in st: st[x] = cv2.dilate(S.block(g[x - 1], g[x]).astype(np.float32), np.ones((9, 9)))
        return st[x]
    t = j["t"]; m = np.percentile(np.stack([S.block(g[i], g[i + 1]) for i in range(max(0, t - 14), min(len(g) - 1, t + 14), 2)]), 80, axis=0)
    for v in j["rows"]:
        f = Z[str(v["id"])]; c = v["cut"]; pre = c - v["z0"]; L = int(v["info"]["overlap"]) if v["key"] == "overlap" else min(pre, 6) * 2 + 1 if v["key"] in ("morph", "dissolve") else 0
        w0, w1 = max(1, c - (L + 1) // 2), min(len(f) - 1, c + (L + 1) // 2); lo, hi = max(1, w0 - 1), min(len(f) - 1, max(w1, c) + 6); J = np.zeros_like(m)

        def off(d):                                     # 이 장이 있어야 할 화면(앞 영상의 그 순간 · 뒤 영상의 그 순간 · 그 사이)과 다른 정도
            ta = j["a0"] + v["a_n"] - (c - d); i = min(max(v["b_n"] + d - c, 0), len(tb) - 1); best = None; x = f[d].astype(np.float32)
            for u in sorted({ta, tb[i], (ta + tb[i]) / 2, ta - .5, ta + .5, tb[i] - .5, tb[i] + .5}):
                for w in (0, kb[i] * .5, kb[i]):
                    y = ref(u, w).astype(np.float32); b = S.block(x - x.mean() + y.mean(), y); z = float(np.percentile(b, 99.5)) + float(b.max())
                    if best is None or z < best[0]: best = (z, b)
            return best[1]
        E = np.zeros_like(m)
        if L:                                           # 섞는 장들만. 섞지 않은 가까운 장에서도 나오는 차이(압축·맞춤 오차)는 뺀다
            base0 = np.maximum(off(max(0, w0 - 2)), off(min(len(f) - 1, w1 + 3))); step_d = max(1, (w1 - w0) // 8)
            for d in range(w0, w1, step_d): E = np.maximum(E, off(d) - cv2.dilate(base0, np.ones((15, 15))))
        for d in range(lo, hi):
            ta = j["a0"] + v["a_n"] - (c - d); i = min(max(v["b_n"] + d - c, 0), len(tb) - 1); T = {round(x) + o for x in (ta, tb[i], (ta + tb[i]) / 2) for o in (-1, 0, 1)}
            J = np.maximum(J, S.block(f[d - 1], f[d]) - np.maximum(m, np.max(np.stack([step(x) for x in T]), axis=0)))      # 그 순간 원래 움직임(말하는 입 등)보다 더 바뀐 것만
        near = cv2.dilate(m.astype(np.float32), np.ones((41, 41))); base = 5 + .55 * near; v["awk"] = round(float(np.maximum(E / base, J / base).max()), 3); v["awk_e"], v["awk_j"] = round(float((E / base).max()), 3), round(float((J / base).max()), 3)
    json.dump(j, open(p, "w"), ensure_ascii=False); return j["name"], [(x["key"], x["awk_e"], x["awk_j"], x.get("rank57")) for x in j["rows"]]


if __name__ == "__main__":
    with mp.Pool(2) as P:
        for n, r in P.imap_unordered(one, sorted(glob.glob(D + "/*.json"))): print(n, sorted(r, key=lambda x: max(x[1], x[2])), flush=True)

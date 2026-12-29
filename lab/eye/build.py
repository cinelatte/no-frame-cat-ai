"""B 시험 재료 묶음: 9장 x 160 x 256 조각과 정답. 종류마다 좋음·나쁨을 같은 수로 채운다.
    python lab/eye/build.py <회색 그림 폴더> <결과 이름> <컷 번호,…> <개수> [씨앗]"""
import sys, time, multiprocessing as mp
import numpy as np
import synth as S
D, OUT, IDS, N, SEED = sys.argv[1], sys.argv[2], sys.argv[3].split(","), int(sys.argv[4]), int(sys.argv[5]) if len(sys.argv) > 5 else 0
T, CH, CW = 9, 160, 256; CUTS = {"12": [22], "13": [25], "15": [1, 2, 3, 4], "22": [1, 2, 3, 4, 5, 6]}
MIX = {"none": (.12, 0), "cut": (.08, .11), "skip": (.03, .06), "blend": (.07, .07), "long": (.05, .08), "morph": (.07, .06), "stutter": (.02, .05), "patch": (.04, .05), "sharp": (.01, .015), "tone": (.01, .015)}


def one(a):
    seed, n = a; r = np.random.default_rng(seed); G = {i: np.load(f"{D}/{i}.npy", mmap_mode="r") for i in IDS}; w = np.array([len(G[i]) ** .5 for i in IDS]); w /= w.sum()
    X, Y, K, M = [], [], [], []; want = {(k, l): int(round(n * MIX[k][1 - l])) for k in MIX for l in (0, 1)}; tries = 0
    while any(v > 0 for v in want.values()) and tries < n * 14:
        tries += 1; todo = [k for k in S.KINDS if want[(k, 0)] > 0 or want[(k, 1)] > 0]; k = todo[r.integers(len(todo))]; i = IDS[r.choice(len(IDS), p=w)]; t = S.spots(G[i], CUTS.get(i, []), r)
        if t is None: continue
        o, sev, m, (lo, hi), at = S.make(r, G[i], t, k); l = S.label(sev, m)
        if l is None or want[(k, l)] <= 0: continue
        want[(k, l)] -= 1; c = int(r.integers(max(lo, 0), max(hi, lo + 1))) if hi else int(r.integers(6, 18)); s = int(np.clip(c - r.integers(2, 7), 0, S.N - T)); W = np.stack(o[s:s + T])
        if at is None or (l == 1 and r.random() < .4): at = (int(r.integers(0, S.W)), int(r.integers(0, S.H)))
        x = int(np.clip(at[0] - r.integers(30, CW - 30), 0, S.W - CW)); y = int(np.clip(at[1] - r.integers(24, CH - 24), 0, S.H - CH)); X.append(W[:, y:y + CH, x:x + CW]); Y.append(l); K.append(S.KINDS.index(k)); M.append((int(i), t, sev, m))
    return np.stack(X), Y, K, M


if __name__ == "__main__":
    t0 = time.time(); P = 200; jobs = [(SEED * 100000 + j, P) for j in range(N // P)]; X = np.lib.format.open_memmap(OUT + "_x.npy", "w+", np.uint8, (N + P, T, CH, CW)); Y, K, M, n = [], [], [], 0
    with mp.Pool(2) as p:
        for a, y, k, m in p.imap_unordered(one, jobs):
            X[n:n + len(a)] = a; n += len(a); Y += y; K += k; M += m
            if len(Y) % 1000 < P: print(n, round(time.time() - t0), "초", flush=True)
    np.savez(OUT + ".npz", y=np.array(Y), k=np.array(K), m=np.array(M), n=n); print("끝", n, {S.KINDS[j]: (int(((np.array(K) == j) & (np.array(Y) == 1)).sum()), int(((np.array(K) == j) & (np.array(Y) == 0)).sum())) for j in range(len(S.KINDS))})

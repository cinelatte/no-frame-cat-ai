"""구간 채우기 — NO BGM CAT 편집 탭(editor.py)의 계산을 그대로 옮김.

채울 구간마다 같은 소리 안에서 앞뒤 1초 배경 소리와 가장 비슷한 곳(주파수 띠 세기 비교, 튀는 소리 적은 곳)을 찾아
그 소리로 덮는다. 구간 앞뒤(0.1초)는 원래 소리와 겹쳐 이어 붙여 티가 나지 않게 한다.
쓸 만한 곳이 없으면 무음으로 채운다 (kind_used = "mute").
x: (n, ch) float32 전체 소리, 구간은 표본 위치.
"""
from __future__ import annotations

import numpy as np

MARGIN = {"bg": 0.1, "mute": 0.03}     # 구간 앞뒤에서 원래 소리와 겹쳐 잇는 길이(초)


def features(x, sr):
    """20ms 마다 24개 주파수 띠의 세기."""
    n = len(x)
    nfft = 2048
    hop = max(1, int(sr * 0.02))
    edges = np.geomspace(60, min(16000, sr / 2 * 0.95), 25)
    fr = np.fft.rfftfreq(nfft, 1 / sr)
    idx = [np.where((fr >= lo) & (fr < hi))[0] for lo, hi in zip(edges[:-1], edges[1:])]
    win = np.hanning(nfft).astype(np.float32)
    F = max(1, (n - nfft) // hop + 1)
    bands = np.zeros((F, len(idx)), np.float32)
    energy = np.zeros(F, np.float32)
    blk = 1024
    for i0 in range(0, F, blk):
        i1 = min(F, i0 + blk)
        s0, s1 = i0 * hop, min(n, (i1 - 1) * hop + nfft)
        mono = np.asarray(x[s0:s1], np.float32).mean(axis=1)
        need = (i1 - 1 - i0) * hop + nfft
        if len(mono) < need:
            mono = np.pad(mono, (0, need - len(mono)))
        frames = np.lib.stride_tricks.sliding_window_view(mono, nfft)[::hop][: i1 - i0] * win
        S = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        for k, ix in enumerate(idx):
            bands[i0:i1, k] = S[:, ix].sum(axis=1) if len(ix) else 0
        energy[i0:i1] = S.sum(axis=1)
    return hop, nfft, bands + 1e-12, energy + 1e-12


def _plan_one(n, sr, f, fills, feat):
    a, b, kind = f["a"], f["b"], f["kind"]
    m = int(MARGIN[kind] * sr)
    lead, tail = min(m, a), min(m, n - b)
    p = {"a": a, "b": b, "kind": kind, "lead": lead, "tail": tail, "need": b - a + lead + tail,
         "tiles": [], "xf": int(0.1 * sr), "gain": 1.0, "kind_used": kind}
    if kind == "mute":
        return p
    hop, nfft, bands, energy = feat
    F = len(energy)
    bad = np.zeros(F, bool)                    # 채울 구간(앞뒤 여유 포함)에 걸치는 칸은 배경 소리로 쓰지 않는다
    for g in fills:
        gm = int(MARGIN[g["kind"]] * sr)
        bad[max(0, (g["a"] - gm - nfft) // hop): min(F, (g["b"] + gm) // hop + 1)] = True
    r0, r1 = max(0, (a - sr) // hop), min(F, (b + sr) // hop + 1)
    ref_idx = np.array([i for i in range(r0, r1) if not bad[i]], int)
    if len(ref_idx) < 5:
        ref_idx = np.where(~bad)[0]
    if len(ref_idx) == 0:
        p["kind_used"] = "mute"
        return p
    ref = 10 * np.log10(bands[ref_idx].mean(axis=0))
    need_f = -(-p["need"] // hop) + nfft // hop
    near = bad.copy()          # 바로 옆(앞뒤 1초)에서 가져오면 같은 소리가 곧바로 두 번 들리므로 되도록 피한다
    near[max(0, (a - sr - nfft) // hop): min(F, (b + sr) // hop + 1)] = True
    cn = np.concatenate([[0], np.cumsum(near)])
    cb = np.concatenate([[0], np.cumsum(bad)])

    def win_bad(w):
        return cb[w:] - cb[:-w]
    piece = need_f
    valid = np.where(cn[piece:] - cn[:-piece] == 0)[0] if piece <= F else np.array([], int)
    if len(valid) == 0 and piece <= F:
        valid = np.where(win_bad(piece) == 0)[0]
    if len(valid) == 0:                         # 구간이 너무 길면 쓸 수 있는 가장 긴 조각을 이어 붙인다
        best = cur = 0
        for v in ~bad:
            cur = cur + 1 if v else 0
            best = max(best, cur)
        piece = best
        if piece < int(0.3 * sr / hop) + nfft // hop:
            p["kind_used"] = "mute"
            return p
        valid = np.where(win_bad(piece) == 0)[0]
        if len(valid) == 0:
            p["kind_used"] = "mute"
            return p
    cand = valid[::max(1, len(valid) // 4000)]
    cbands = np.concatenate([np.zeros((1, bands.shape[1])), np.cumsum(bands, axis=0, dtype=np.float64)])
    lb = 10 * np.log10((cbands[cand + piece] - cbands[cand]) / piece)
    gain = np.clip((ref - lb).mean(axis=1), -6, 6)
    diff = np.sqrt(((lb + gain[:, None] - ref) ** 2).mean(axis=1))
    ev = np.lib.stride_tricks.sliding_window_view(energy, piece)[cand]
    crest = 10 * np.log10(ev.max(axis=1) / np.median(ev, axis=1))
    k = int(np.argmin(diff + 0.5 * crest))
    d0, g = int(cand[k] * hop), float(10 ** (gain[k] / 20))
    P = min(piece * hop, n - d0)
    X = p["xf"]
    tiles, off = [], 0
    while True:
        L = min(P, p["need"] - off)
        tiles.append((d0, L, off))
        if off + L >= p["need"] or P <= X * 2:
            break
        off += P - X
    p["tiles"], p["gain"] = tiles, g
    return p


def _donor(x, p, u0, u1):
    out = np.zeros((u1 - u0, x.shape[1]), np.float32)
    X, last = p["xf"], len(p["tiles"]) - 1
    for k, (s0, L, off) in enumerate(p["tiles"]):
        i0, i1 = max(u0, off), min(u1, off + L)
        if i1 <= i0:
            continue
        seg = np.array(x[s0 + i0 - off: s0 + i1 - off], np.float32)
        loc = np.arange(i0 - off, i1 - off)
        w = np.ones(len(loc), np.float32)
        if k > 0:
            m = loc < X
            w[m] = np.sin(0.5 * np.pi * (loc[m] + 0.5) / X)
        if k < last:
            m = loc >= L - X
            w[m] = np.cos(0.5 * np.pi * (loc[m] - (L - X) + 0.5) / X)
        out[i0 - u0: i1 - u0] += seg[: len(w)] * w[: len(seg), None]
    return out * p["gain"]


def plan(x, sr, fills):
    """fills: [(a, b, "bg"|"mute")] 표본 → 채우기 계획 목록."""
    n = len(x)
    fl = sorted(({"a": max(0, int(a)), "b": min(n, int(b)), "kind": "mute" if k == "mute" else "bg"}
                 for a, b, k in fills), key=lambda f: f["a"])
    fl = [f for f in fl if f["b"] > f["a"]]
    feat = features(x, sr) if any(f["kind"] == "bg" for f in fl) and n > 4096 else None
    out = []
    for f in fl:
        if f["kind"] == "bg" and feat is None:
            f = dict(f, kind="mute")
        out.append(_plan_one(n, sr, f, fl, feat))
    return out


def apply(x, plans):
    """계획대로 x를 고친 새 배열. 원래 소리는 구간 앞뒤에서 서서히 줄이고 채운 소리는 서서히 키운다 (등전력)."""
    out = np.array(x, np.float32, copy=True)
    src = np.asarray(x, np.float32)
    for p in plans:
        A, B, lead, tail = p["a"], p["b"], p["lead"], p["tail"]
        R0, R1 = A - lead, B + tail
        if R1 <= R0:
            continue
        t = np.arange(R0, R1)
        wo, wd = np.zeros(len(t), np.float32), np.ones(len(t), np.float32)
        m = t < A
        if m.any():
            ph = (t[m] - R0 + 0.5) / max(1, lead)
            wo[m], wd[m] = np.cos(0.5 * np.pi * ph), np.sin(0.5 * np.pi * ph)
        m = t >= B
        if m.any():
            ph = (t[m] - B + 0.5) / max(1, tail)
            wo[m], wd[m] = np.sin(0.5 * np.pi * ph), np.cos(0.5 * np.pi * ph)
        seg = out[R0:R1] * wo[:, None]
        if p["tiles"]:
            seg += _donor(src, p, 0, R1 - R0) * wd[:, None]
        out[R0:R1] = seg
    return out

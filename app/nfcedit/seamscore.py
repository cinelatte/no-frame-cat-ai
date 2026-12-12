"""이어 본 결과 화면이 얼마나 매끄러운지 숫자로 잰다 (낮을수록 매끄러움).

이음매 앞뒤 프레임을 작은 회색 그림으로 받아, 이웃한 프레임 사이마다
  - 툭 튐(pop): 움직임으로 설명되지 않는 변화 — 컷이 튀거나 다른 화면이 끼어든 것
  - 물컹함(wobble): 화면 전체 움직임(이동·확대·회전)으로 설명되지 않는 일그러짐 — 모핑이 모양을 억지로 옮긴 것
  - 움직임 끊김(jerk): 움직임 빠르기·방향이 갑자기 바뀜 — 멈칫하거나 순간 빨라짐
  - 흐려짐(blur): 선명도가 갑자기 떨어짐 — 두 장이 겹쳐 비친 것
  - 밝기 튐(tone): 밝기가 툭 바뀜
을 재고, 같은 영상의 이음매에서 먼 곳(평소 모습)과 견주어 평소보다 튀는 만큼만 벌점으로 더한다.
"""
from __future__ import annotations

import cv2
import numpy as np

SIZE = (480, 270)
WEIGHTS = {"pop": 1.0, "wobble": 1.0, "jerk": 1.0, "blur": 1.0, "tone": 1.0}


def small(frame, size=SIZE):
    g = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if (g.shape[1], g.shape[0]) != size:
        g = cv2.resize(g, size, interpolation=cv2.INTER_AREA)
    return g


def _flow(a, b):
    return cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 4, 21, 3, 7, 1.5, 0)


def _affine_resid(f):
    """흐름에서 화면 전체 움직임(닮음 변환)을 빼고 남는 일그러짐 크기와 전체 이동 벡터."""
    h, w = f.shape[:2]
    ys, xs = np.mgrid[8:h - 8:8, 8:w - 8:8]
    src = np.stack([xs.ravel(), ys.ravel()], 1).astype(np.float32)
    d = f[ys.ravel(), xs.ravel()]
    dst = src + d
    M, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.LMEDS)
    if M is None:
        return float(np.mean(np.hypot(d[:, 0], d[:, 1]))), np.median(d, 0)
    pred = src @ M[:, :2].T + M[:, 2]
    r = np.hypot(*(dst - pred).T)
    return float(np.mean(r)), np.median(d, 0)


def pair_stats(a, b):
    f = _flow(a, b)
    h, w = a.shape
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    back = cv2.remap(a, gx + f[..., 0], gy + f[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    m = 12
    resid = float(np.mean(np.abs(b[m:-m, m:-m].astype(np.float32) - back[m:-m, m:-m].astype(np.float32))))
    wob, g = _affine_resid(f)
    return {"resid": resid, "wob": wob, "gx": float(g[0]), "gy": float(g[1]),
            "move": float(np.mean(np.hypot(f[..., 0], f[..., 1])))}


def frame_stats(g):
    return {"sharp": float(cv2.Laplacian(g, cv2.CV_32F).var()), "bright": float(g.mean())}


def _base(vals):
    v = np.asarray(vals, np.float64)
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med))) * 1.4826
    return med, max(mad, 1e-6)


def score(frames, z0, z1, base_pad=8):
    """frames: 이음매 앞뒤가 들어 있는 작은 회색 그림들 (타임라인 순서).
    z0..z1: 이음매 처리로 바뀌는 구간(프레임 번호, z1 미포함). 컷만 했으면 z0 == z1 == 컷 자리.
    재는 곳: [z0 - base_pad, z1 + base_pad). 평소 모습: 그 밖의 앞뒤."""
    n = len(frames)
    w0, w1 = max(1, z0 - base_pad), min(n - 1, z1 + base_pad)
    ps = [pair_stats(frames[i - 1], frames[i]) for i in range(1, n)]     # ps[i-1]: i-1 → i
    fs = [frame_stats(g) for g in frames]
    inside = set(range(w0, w1 + 1))
    outside = [i for i in range(1, n) if i not in inside] or list(range(1, n))
    br = {k: _base([ps[i - 1][k] for i in outside]) for k in ("resid", "wob", "move")}
    bs = _base([fs[i]["sharp"] for i in range(n) if i not in inside] or [f["sharp"] for f in fs])
    db = _base([abs(fs[i]["bright"] - fs[i - 1]["bright"]) for i in outside])
    # 움직임 방향·빠르기의 변화 (평소 변화와 견줌)
    acc = [np.hypot(ps[i]["gx"] - ps[i - 1]["gx"], ps[i]["gy"] - ps[i - 1]["gy"]) for i in range(1, len(ps))]
    acc_out = [acc[i - 2] for i in range(2, n) if i not in inside and i - 1 not in inside] or acc
    ba = _base(acc_out)
    mv = max(br["move"][0], 0.5)
    pen = {k: 0.0 for k in WEIGHTS}
    worst = {k: (0.0, -1) for k in WEIGHTS}

    def add(k, i, v):
        if v > 0:
            pen[k] += v
            if v > worst[k][0]:
                worst[k] = (v, i)
    for i in range(w0, w1 + 1):
        p = ps[i - 1]
        add("pop", i, max(0.0, p["resid"] - (br["resid"][0] + 3 * br["resid"][1])) / max(br["resid"][0], 1.0))
        add("wobble", i, max(0.0, p["wob"] - (br["wob"][0] + 3 * br["wob"][1])) / mv)
        add("blur", i, max(0.0, (bs[0] - 3 * bs[1] - fs[i]["sharp"]) / max(bs[0], 1e-6)))
        add("tone", i, max(0.0, abs(fs[i]["bright"] - fs[i - 1]["bright"]) - (db[0] + 3 * db[1])) / 4.0)
        if i >= 2:
            add("jerk", i, max(0.0, acc[i - 2] - (ba[0] + 3 * ba[1])) / mv)
    total = sum(WEIGHTS[k] * pen[k] for k in pen)
    return {"total": round(total, 3), **{k: round(v, 3) for k, v in pen.items()},
            "worst": {k: v[1] for k, v in worst.items() if v[1] >= 0}}


REASONS = {"pop": "툭 튐", "wobble": "물컹함", "jerk": "움직임 끊김", "blur": "겹쳐 흐려짐", "tone": "밝기 튐"}


def describe(s):
    """점수 → 사람이 읽는 짧은 말."""
    bad = sorted(((s[k], k) for k in REASONS if s.get(k, 0) > 0.05), reverse=True)
    if not bad:
        return "튀는 곳 없음"
    return ", ".join(f"{REASONS[k]} {v:.1f}" for v, k in bad[:3])

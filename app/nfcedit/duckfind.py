"""소리가 나는 곳 찾기 (중간본 61): 파형 칸(1초 100칸)에서 대사나 효과음이 들리는 구간만. 말인지 소리인지는 가리지 않고 크기로 본다."""
from __future__ import annotations

import numpy as np

from nfcore.time import TPS

RATE = 100
JOIN, SHORT, PAD = 70, 14, 5          # 칸(0.01초): 이보다 가까우면 한 번으로 · 이보다 짧으면 버림 · 앞뒤 여유


def spans(wave):
    """파형(bytes, prep.make_wave) → [[시작, 끝], …] 소재 시간(틱)."""
    v = np.frombuffer(wave, np.uint8).astype(float)
    if not len(v):
        return []
    db = np.where(v > 0, 20 * np.log10(np.maximum(v, 1) / 255) / .6, -90.0)
    w = np.convolve(np.pad(10 ** (db / 10), 4, mode="edge"), np.ones(9) / 9, "valid")      # 0.09초 평균으로 고르게
    db = 10 * np.log10(np.maximum(w, 1e-9))
    quiet, loud = np.percentile(db, 15), np.percentile(db, 97)
    if loud < -50:
        return []
    line = -50.0 if loud - quiet < 8 else max(-50.0, quiet + 6, loud - 24)                 # 처음부터 끝까지 고른 소리면 모두 소리로
    on = db > line
    edge = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(int), [0]))))
    out = []
    for a, b in zip(edge[::2], edge[1::2]):
        if out and a - out[-1][1] < JOIN:
            out[-1][1] = int(b)
        elif b - a >= SHORT:
            out.append([int(a), int(b)])
    return [[max(0, a - PAD) * TPS // RATE, min(len(v), b + PAD) * TPS // RATE] for a, b in out]

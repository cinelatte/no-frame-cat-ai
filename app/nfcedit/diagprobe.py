"""진단 측정 (소재마다 한 번, 캐시 diag/). 무거운 계산 없이 작게 풀어서 잰다.

화면: 24fps · 64×36 회색으로 풀어 프레임마다 밝기 평균·흩어짐, 앞 프레임과의 차이.
  24fps로 정리하는 영상은 정리한 사본(재생용)이 있으면 그것으로 — 소재 시간과 같은 프레임.
소리: 16kHz 한 줄로 풀어 10ms마다 세기(dB), 완전한 무음(디지털 무음) 구간, 짧게 튀는 소리.
"""
from __future__ import annotations

import json
import os
import subprocess

import numpy as np

from nfcore.proc import KW as NOWIN
from nfcore.resolve import cache_key
from nfcore.time import TPS

from . import prep
from .media import tools

VER = 2
W, H = 64, 36
ASR = 16000
HOP = ASR // 100            # 10ms


def path(root, m):
    return os.path.join(root, "diag", cache_key("diag", VER, m.sig) + ".json")


def load(root, m):
    try:
        with open(path(root, m), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def measure(root, m, ctx=None):
    out = path(root, m)
    d = load(root, m)
    if d:
        return d
    ff = tools()[0]
    d = {"sig": m.sig}
    if m.kind == "video":
        src = m.path
        px = prep.proxy_path(root, m)
        if prep.needs_conform(m) and os.path.exists(px):
            src = px
        r = subprocess.run([ff, "-v", "error", "-nostdin", "-i", src, "-map", "0:v:0",
                            "-vf", f"fps=24,scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, **NOWIN)
        x = np.frombuffer(r.stdout[: len(r.stdout) // (W * H) * (W * H)], np.uint8).reshape(-1, H, W).astype(np.float32)
        if len(x):
            diff = np.zeros(len(x), np.float32)
            diff[1:] = np.abs(x[1:] - x[:-1]).mean(axis=(1, 2))
            skip = np.zeros(len(x), np.float32)             # 앞뒤 프레임끼리의 차이 (한 프레임만 튀었는지 보려고)
            skip[1:-1] = np.abs(x[2:] - x[:-2]).mean(axis=(1, 2))
            d["v"] = {"mean": x.mean(axis=(1, 2)).round(1).tolist(), "std": x.std(axis=(1, 2)).round(1).tolist(),
                      "diff": diff.round(2).tolist(), "skip": skip.round(2).tolist()}
    if ctx:
        ctx.check()
    if m.audio:
        r = subprocess.run([ff, "-v", "error", "-nostdin", "-i", m.path, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(ASR),
                            "-f", "f32le", "-"], capture_output=True, **NOWIN)
        a = np.frombuffer(r.stdout[: len(r.stdout) // 4 * 4], np.float32)
        n = len(a) // HOP
        if n:
            fr = a[: n * HOP].reshape(n, HOP)
            rms = np.sqrt((fr ** 2).mean(axis=1))
            peak = np.abs(fr).max(axis=1)
            env = (20 * np.log10(np.maximum(rms, 1e-6))).round(1)
            d["a"] = {"env": env.tolist(), "peak": (20 * np.log10(np.maximum(peak, 1e-6))).round(1).tolist(),
                      "zero": _zero_runs(a)}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, out)
    return d


def _zero_runs(a, min_sec=0.1):
    """완전한 무음(디지털 0) 구간 [[a초, b초], …] — 0.1초 이상."""
    z = np.abs(a) < 1e-5
    if not z.any():
        return []
    dz = np.diff(np.concatenate([[0], z.astype(np.int8), [0]]))
    s, e = np.where(dz == 1)[0], np.where(dz == -1)[0]
    keep = (e - s) >= int(min_sec * ASR)
    return [[round(float(x) / ASR, 3), round(float(y) / ASR, 3)] for x, y in zip(s[keep], e[keep])]


def t2f(t):
    """소재 시간(틱) → 24fps 프레임 번호."""
    return int(t * 24 // TPS)


def f2t(i):
    return int(i) * TPS // 24

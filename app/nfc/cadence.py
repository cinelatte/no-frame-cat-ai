"""영상의 프레임 흐름을 검사해서 24fps 로 되돌리는 방법을 정한다.

Seedance 는 24fps 로 만드는데, 내려받은 파일이 30fps 인 경우가 있다. 두 가지 모양이 있었다.

  "dup"    : 다섯 장마다 바로 앞 프레임을 복사한 한 장이 끼어 있음 (24장 + 복사 6장 = 30장).
             복사된 프레임만 빼면 원래 24장이 그대로 돌아온다 (손실 없음).
  "uneven" : 복사는 없지만 프레임 사이 움직임이 큰 것(2)과 그 절반(1)이 번갈아 나옴 — 더 촘촘한(약 48fps)
             영상에서 듬성듬성 골라 30장으로 만든 모양. 프레임마다 원래 시간 위치를 거꾸로 계산해서,
             24fps 시간 위치에 프레임이 있으면 그대로 쓰고 없으면 앞뒤 프레임 사이를 보간한다.
그 밖에
  "24"     : 이미 24fps — 그대로.
  "drop"   : 변환 흔적이 없는 30fps — 다섯 장 중 한 장을 빼서 24fps 로 (새로 그리는 프레임 없음).
             뺄 자리는 프레임마다 움직임을 재서, 뺀 뒤 움직임이 가장 고르게 되는 곳으로 고른다.
  "other"  : 그 밖의 초당 프레임 수 — 24fps 시간 위치에 가장 가까운 프레임을 쓴다.

plan["map"] 은 결과(24fps) 프레임마다 (원본 앞 프레임, 원본 뒤 프레임, 비율) — 비율 0 이면 앞 프레임 그대로.
"""
import subprocess

import cv2
import numpy as np

from . import io as _io
from .flowutil import flow, gray_norm

OUT_FPS = 24
SMALL = (160, 90)

LABELS = {
    "24": "",
    "dup": "30fps(복사 프레임) → 24fps로 되돌림",
    "uneven": "30fps(간격 불규칙) → 24fps로 고르게 맞춤",
    "drop": "30fps 영상 · 다섯 장 중 한 장을 빼서 24fps로 맞춤",
}


def _small_frames(path):
    """영상 전체를 작은 회색 프레임으로 (원래 초당 프레임 수 그대로)."""
    w, h = SMALL
    p = _io.run([_io.FFMPEG, "-v", "error", "-i", path, "-vf", f"scale={w}:{h}:flags=area,format=gray",
                 "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True)
    raw = p.stdout
    k = len(raw) // (w * h)
    return [np.frombuffer(raw[i * w * h:(i + 1) * w * h], np.uint8).reshape(h, w) for i in range(k)]


def _dups(frames):
    """바로 앞 프레임과 사실상 같은 프레임 번호들."""
    d = np.array([np.abs(frames[j + 1].astype(np.float32) - frames[j]).mean() for j in range(len(frames) - 1)])
    out = []
    for j, v in enumerate(d):
        lo, hi = max(0, j - 5), min(len(d), j + 6)
        ref = np.median(d[lo:hi])
        if v < 0.25 * ref and v < 1.0:
            out.append(j + 1)
    return out, d


def _motion(frames):
    """프레임 사이 움직임 (화면 폭 1920 기준 픽셀, 85% 지점 — 배경이 멈춰 있어도 인물 움직임을 잡도록)."""
    g = [gray_norm(cv2.cvtColor(f, cv2.COLOR_GRAY2BGR)) for f in frames]
    return np.array([float(np.percentile(np.linalg.norm(flow(g[j], g[j + 1]), axis=2), 85)) * (1920.0 / SMALL[0])
                     for j in range(len(g) - 1)])


def _uneven_units(m):
    """움직임 목록으로 프레임마다 원래 시간 위치(단위: 약 1/48초, 정수)를 계산한다. 아니면 None.

    이런 영상은 큰 걸음(2)과 작은 걸음(1)이 일정한 주기로 되풀이된다 (예: 15장마다 같은 모양).
    움직이는 부분에서 주기와 모양을 찾아, 거의 멈춰 있어 구분이 안 되는 부분에도 같은 모양을 적용한다."""
    n = len(m)
    moving = m > 3.0
    if moving.sum() < 20:
        return None
    ref = np.array([np.median(m[max(0, j - 3): j + 4]) for j in range(n)])
    q = m / np.maximum(ref, 1e-6)
    step = np.where(q < 0.72, 1, 2)
    best = None
    for P in (5, 10, 15, 20, 30):
        tmpl, agree, cnt = [], 0, 0
        for ph in range(P):
            idx = [j for j in range(ph, n, P) if moving[j]]
            if not idx:
                tmpl.append(None)
                continue
            v = step[idx]
            major = 2 if (v == 2).sum() >= (v == 1).sum() else 1
            tmpl.append(major)
            agree += int((v == major).sum())
            cnt += len(v)
        if None in tmpl or cnt == 0:
            continue
        rate = sum(tmpl) / P
        score = agree / cnt
        if abs(rate - 1.6) < 0.01 and (best is None or score > best[0] + 0.02):
            best = (score, P, tmpl)
    if best is None or best[0] < 0.9:
        return None
    _, P, tmpl = best
    steps = np.array([tmpl[j % P] for j in range(n)], float)
    return np.concatenate([[0.0], np.cumsum(steps)])


def analyze(path, info=None):
    """24fps 로 되돌리는 계획 {"type", "label", "fps_in", "n_in", "n_out", "map"}."""
    info = info or _io.probe(path)
    fps = float(info["fps"])
    n = info["n"]
    plan = {"fps_in": fps, "n_in": n}
    if abs(fps - OUT_FPS) < 0.01:
        plan.update(type="24", map=[(j, j, 0.0) for j in range(n)])
    elif abs(fps - 30) < 0.05:
        frames = _small_frames(path)
        n = min(n, len(frames)) or n
        dups, _ = _dups(frames)
        gaps = np.diff(dups) if len(dups) > 2 else np.array([])
        if len(dups) >= max(3, 0.12 * n) and len(gaps) and np.mean(np.abs(gaps - 5) <= 1) >= 0.7:
            keep = [j for j in range(n) if j not in set(dups)]
            plan.update(type="dup", map=[(j, j, 0.0) for j in keep], dropped=len(dups))
        else:
            u = _uneven_units(_motion(frames[:n]))
            if u is not None:
                # 24fps 시간 위치(2단위 간격)를 0 또는 1단위에서 시작 — 원래 프레임과 겹치는 위치가 많은 쪽
                us = set(np.round(u).astype(int).tolist())
                off = max((0, 1), key=lambda o: sum(1 for x in us if (x - o) % 2 == 0))
                mp = []
                k = 0
                while off + 2 * k <= u[-1] + 1e-6:
                    t = off + 2.0 * k
                    j = int(np.searchsorted(u, t, side="right") - 1)
                    j = min(max(j, 0), n - 1)
                    if j >= n - 1 or abs(u[j] - t) < 1e-6:
                        mp.append((j, j, 0.0))
                    else:
                        mp.append((j, j + 1, float((t - u[j]) / (u[j + 1] - u[j]))))
                    k += 1
                plan.update(type="uneven", map=mp,
                            interpolated=sum(1 for a, b, f in mp if a != b))
                if abs(len(mp) - n * OUT_FPS / fps) > 2:      # 길이가 맞지 않으면 쓰지 않음 (소리와 어긋남)
                    plan = {"fps_in": fps, "n_in": n, "type": "drop", "map": [(j, j, 0.0) for j in _nearest(n, fps)]}
            else:
                keep = _smart_keep(_motion(frames[:n]), n, len(_nearest(n, fps)))
                plan.update(type="drop", map=[(j, j, 0.0) for j in keep])
    else:
        plan.update(type="other", map=[(j, j, 0.0) for j in _nearest(n, fps)])
    plan["n_out"] = len(plan["map"])
    plan["label"] = LABELS.get(plan["type"]) or f"{fps:g}fps → 24fps로 맞춤"
    return plan


DRIFT = 0.75       # 뺀 장 수가 고르게 뺐을 때보다 이만큼 넘게 앞서거나 뒤처지지 않게 (소리와 어긋나지 않도록)
MIN_STEP = 0.5     # 거의 멈춘 장면에서 작은 흔들림이 판단을 좌우하지 않도록 (픽셀)


def _smart_keep(m, n, n_out):
    """다섯 장 중 한 장을 빼되, 뺀 뒤 움직임이 가장 고르게 되는 자리를 고른다 (두 장 잇달아 빼지 않음).

    m[j] 는 j → j+1 움직임. 남길 프레임 번호 목록(n_out 장)을 돌려준다."""
    D = n - n_out
    if D <= 0 or len(m) < n - 1:
        return _nearest(n, OUT_FPS * n / max(n_out, 1))
    loc = np.array([np.median(m[max(0, j - 7):j + 8]) for j in range(n - 1)])
    loc = np.maximum(loc, MIN_STEP) * n / n_out          # 빼고 난 뒤 한 걸음의 기대 크기
    rate = D / (n - 1)
    INF = 1e18
    best = {(0, 0): (0.0, None)}                         # (프레임, 뺀 수) → (비용, 이전 상태)
    for i in range(n):
        for d in range(max(0, int(i * rate - DRIFT) - 1), min(D, int(i * rate + DRIFT) + 1) + 1):
            cur = best.get((i, d))
            if cur is None:
                continue
            for g in (1, 2):
                k, nd = i + g, d + g - 1
                if k >= n or nd > D or abs(nd - k * rate) > DRIFT + 0.5:
                    continue
                s = float(m[i:k].sum())
                t = (loc[i] + loc[k - 1]) / 2
                c = cur[0] + ((s - t) / t) ** 2
                if c < best.get((k, nd), (INF,))[0]:
                    best[(k, nd)] = (c, (i, d))
    end = (n - 1, D) if (n - 1, D) in best else (n - 2, D - 1)
    if end not in best:
        return _nearest(n, OUT_FPS * n / max(n_out, 1))
    keep, st = [], end
    while st is not None:
        keep.append(st[0])
        st = best[st][1]
    return keep[::-1]


def _nearest(n, fps):
    out, k = [], 0
    while True:
        j = int(round(k * fps / OUT_FPS))
        if j > n - 1:
            break
        out.append(j)
        k += 1
    return out


class Retimed:
    """FrameSource 를 24fps 로 되돌려 보여 준다 (FrameSource 와 같은 모양으로 쓸 수 있음).

    보간이 필요한 프레임은 method 로 만든다: "opencv"(분석·미리보기), "rife"(저장)."""

    def __init__(self, src, plan, method="opencv"):
        from fractions import Fraction
        self.src, self.plan = src, plan
        self.map = plan["map"]
        self.n = len(self.map)
        self.last = self.n - 1
        self.W, self.H, self.fps = src.W, src.H, Fraction(OUT_FPS)
        self.info = dict(src.info, fps=Fraction(OUT_FPS), n=self.n)
        self.path = src.path
        self.method = method
        self._cache = {}

    def get(self, n):
        n = int(min(max(n, 0), self.last))
        a, b, f = self.map[n]
        if a == b or f <= 0:
            return self.src.get(a)
        key = (n, self.method)
        if key not in self._cache:
            from . import morph
            if len(self._cache) > 24:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = morph.between(self.src.get(a), self.src.get(b), f, self.method)
        return self._cache[key]

    def close(self):
        self.src.close()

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
    "vfr": "프레임 간격이 일정하지 않은 영상 → 시각에 맞춰 24fps로",
    "drop": "30fps 영상 · 다섯 장 중 한 장을 빼서 24fps로 맞춤",
}


CHUNK = 96         # 한 번에 읽어 나눠 계산하는 장 수 (긴 영상도 메모리를 조금만 쓴다)


def _scan(path, tick=None):
    """영상 전체를 작은 회색 프레임으로 훑어 → (장 수, 바로 앞 장과의 차이, 프레임 사이 움직임).
    움직임: 화면 폭 1920 기준 픽셀, 85% 지점 — 배경이 멈춰 있어도 인물 움직임을 잡도록. 여러 코어로 나눠 푸는 대로 계산한다."""
    import os
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    w, h = SMALL
    p = subprocess.Popen([_io.FFMPEG, "-v", "error", "-nostdin", "-i", path, "-map", "0:v:0", "-an", "-vf",
                          f"scale={w}:{h}:flags=area,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_io._flags())

    def norm(f):
        return gray_norm(cv2.cvtColor(f, cv2.COLOR_GRAY2BGR))

    def pair(x):
        (f, g), (f2, g2) = x
        return (float(np.abs(f2.astype(np.float32) - f).mean()),
                float(np.percentile(np.linalg.norm(flow(g, g2), axis=2), 85)) * (1920.0 / w))
    n, last, res = 0, None, []
    try:
        with ThreadPoolExecutor(max(1, min(8, (os.cpu_count() or 2) - 1 if (os.cpu_count() or 2) > 2 else 2))) as ex:
            while True:
                raw = p.stdout.read(w * h * CHUNK)
                k = len(raw) // (w * h)
                if not k:
                    break
                fs = [np.frombuffer(raw, np.uint8, w * h, i * w * h).reshape(h, w) for i in range(k)]
                cur = list(zip(fs, ex.map(norm, fs)))
                seq = ([last] if last else []) + cur
                res += ex.map(pair, zip(seq, seq[1:]))
                last, n = cur[-1], n + k
                if tick:
                    tick(n)
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    d, m = (np.array(x) for x in zip(*res)) if res else (np.zeros(0), np.zeros(0))
    return n, d, m


def _dups(d):
    """바로 앞 프레임과 사실상 같은 프레임 번호들. d: 바로 앞 장과의 차이."""
    out = []
    for j, v in enumerate(d):
        ref = np.median(d[max(0, j - 5):min(len(d), j + 6)])
        if v < 0.25 * ref and v < 1.0:
            out.append(j + 1)
    return out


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


def target(info):
    """24fps로 정리한 뒤의 장 수. 소리와 같은 길이가 되도록 영상 길이로만 정한다 (불러올 때 바로 알 수 있고, 검사 뒤에도 바뀌지 않는다)."""
    d = float(info.get("vdur") or info["duration"])
    if info.get("duration"):
        d = min(d, float(info["duration"])) if abs(d - float(info["duration"])) < .05 else d
    return max(1, int(d * OUT_FPS + 1e-6))


OFF = 2.0          # 정리한 화면이 원래 시각에서 벗어나도 되는 장 수 (24fps 기준 약 0.08초)


def _in_time(keep, n, n_out):
    """남긴 장들이 영상 내내 제 시각에 있는지 (긴 영상에서 조금씩 어긋나 끝에서 소리와 벌어지지 않게)."""
    k = np.arange(len(keep))
    return len(keep) >= n_out and bool(np.all(np.abs(np.asarray(keep) * (n_out / n) - k) <= OFF))


def _even_drop(d, dups, n, n_out):
    """복사된 장을 빼되 뺀 수가 늘 시각과 맞게: 못 찾은 곳은 가장 덜 티 나는 장을 하나 더 빼고, 너무 많이 찾은 곳은 남긴다."""
    D = n - n_out
    if D <= 0:
        return list(range(n))
    c = np.zeros(n)
    for j in range(1, n):
        ref = np.median(d[max(0, j - 6):j + 5])
        c[j] = .05 + min(1.0, float(d[j - 1]) / max(ref, 1.0))
    c[0] = 9.0
    c[list(dups)] = -1.0
    rate, INF = D / n, 1e18
    best, back = {0: 0.0}, []
    for j in range(n):                                        # j장까지 보고 d장 뺌
        now, bk = {}, {}
        lo, hi = (j + 1) * rate - OFF * .75, (j + 1) * rate + OFF * .75
        for q, v in best.items():
            for g in (0, 1):
                e = q + g
                if e > D or (j < n - 1 and not lo <= e <= hi):
                    continue
                w = v + (c[j] if g else 0.0)
                if w < now.get(e, INF):
                    now[e], bk[e] = w, q
        best = now
        back.append(bk)
    if D not in best:
        return [min(n - 1, int(round(k * n / n_out))) for k in range(n_out)]
    keep, e = [], D
    for j in range(n - 1, -1, -1):
        q = back[j][e]
        if q == e:
            keep.append(j)
        e = q
    return keep[::-1]


def _irregular(ts, fps):
    """프레임 간격이 정말 들쭉날쭉한지. 이어 붙인 자리 몇 곳만 조금 밀린 영상은 아니다 (복사 프레임을 골라내는 검사를 건너뛰면 끊겨 보인다)."""
    ts = np.asarray(ts)
    if len(ts) < 2:
        return False
    off = float(np.abs(ts - np.arange(len(ts)) / fps).max())
    odd = float(np.mean(np.abs(np.diff(ts) * fps - 1) > .25))
    return off > 1.5 / fps and (odd > .05 or off > .12)


def _by_time(ts, n_out):
    """장마다의 시각 → 24fps 시각마다 가장 가까운 장 (간격이 들쭉날쭉한 영상: 화면 녹화·휴대폰)."""
    ts = np.asarray(ts)
    t = np.arange(n_out) / OUT_FPS
    j = np.clip(np.searchsorted(ts, t), 1, max(1, len(ts) - 1))
    j = np.where(t - ts[j - 1] <= ts[np.minimum(j, len(ts) - 1)] - t, j - 1, j)
    return [int(min(x, len(ts) - 1)) for x in j]


def analyze(path, info=None, tick=None):
    """24fps 로 되돌리는 계획 {"type", "label", "fps_in", "n_in", "n_out", "map"}. 장 수는 늘 target() 이상이고 소리와 어긋나지 않는다."""
    info = info or _io.probe(path)
    fps = float(info["fps"])
    n = info["n"]
    plan = {"fps_in": fps, "n_in": n}
    want = target(info)
    ts = None
    if not info.get("cfr", True):
        ts = _io.frame_times(path)
        if len(ts) != n or not _irregular(ts, fps):
            ts = None                                          # 사실상 고른 영상
    if ts is not None:
        plan.update(type="vfr", fps_in=round((n - 1) / max(ts[-1], 1e-6), 3), map=[(j, j, 0.0) for j in _by_time(ts, want)])
    elif abs(fps - OUT_FPS) < 0.01:
        plan.update(type="24", map=[(j, j, 0.0) for j in range(n)])
    elif abs(fps - 30) < 0.05:
        got, d, m = _scan(path, tick)
        n = min(n, got) or n
        d, m = d[:n - 1], m[:n - 1]
        dups = _dups(d)
        gaps = np.diff(dups) if len(dups) > 2 else np.array([])
        if len(dups) >= max(3, 0.12 * n) and len(gaps) and np.mean(np.abs(gaps - 5) <= 1) >= 0.7:
            s = set(dups)
            keep = [j for j in range(n) if j not in s]
            if not _in_time(keep, n, want):
                keep = _even_drop(d, dups, n, want)
            plan.update(type="dup", map=[(j, j, 0.0) for j in keep], dropped=n - len(keep))
        else:
            u = _uneven_units(m)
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
                keep = _smart_keep(m, n, len(_nearest(n, fps)))
                plan.update(type="drop", map=[(j, j, 0.0) for j in keep])
    else:
        plan.update(type="other", map=[(j, j, 0.0) for j in _nearest(n, fps)])
    if plan["type"] != "24" and len(plan["map"]) < want:       # 끝이 한두 장 모자라면 마지막 장으로 (길이는 늘 약속한 만큼)
        plan["map"] += [(n - 1, n - 1, 0.0)] * (want - len(plan["map"]))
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

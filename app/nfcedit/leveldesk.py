"""컷마다 다른 음량 고르게 (중간본 49).

클립마다 실제로 쓰는 구간의 크기를 사람 귀 기준(BS.1770: K 가중 + 조용한 곳 빼기)으로 재고, 얼마나 올리고 내릴지 '제안'만 한다.
- 대사·효과음이 있는 컷과 배경 소리만 있는 컷은 따로 맞춘다 (바람 소리만 있는 컷을 대사 크기로 키우지 않게).
- 기준은 그 무리의 가운데 값. 1dB보다 작은 차이는 그대로 두고, 한 번에 9dB까지만, 소리가 찢어지지 않는 데까지만 올린다.
"""
from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from nfcore.time import TPS

from . import media, prep

RATE = 16000
MOVE_MAX, IGNORE = 9.0, 1.0
PEAK = -1.0            # 올려도 넘지 않을 최고 높이 (dBFS)
QUIET = -60.0          # 이보다 작으면 소리가 없는 것으로
SPREAD, NEAR = 12.0, 16.0      # 대사·효과음이 있는 컷: 크고 작은 대목의 차이가 크고, 가장 큰 컷과 너무 멀지 않은 것


def _weight(n):
    """K 가중의 크기 응답 (고음 +4dB 선반 · 낮은 소리 깎기)."""
    f = np.fft.rfftfreq(n, 1 / RATE)
    s = 1j * f
    shelf = np.abs((1.585 * s * s + 1.2587 * 1681.97 / .7071752 * s + 1681.97 ** 2) / (s * s + 1681.97 / .7071752 * s + 1681.97 ** 2))
    low = np.abs(s * s / (s * s + 38.135 / .5003271 * s + 38.135 ** 2))
    return shelf * low


def measure(x):
    """소리(16kHz 한 줄) → {lufs, spread, peak}. spread: 큰 대목과 조용한 대목의 차이(dB)."""
    if len(x) < RATE // 5:
        return None
    y = np.fft.irfft(np.fft.rfft(x) * _weight(len(x)), len(x))
    win, hop = int(RATE * .4), int(RATE * .1)
    if len(y) < win:
        y = np.concatenate([y, np.zeros(win - len(y))])
    c = np.concatenate([[0], np.cumsum(y.astype(np.float64) ** 2)])
    i = np.arange(0, len(y) - win + 1, hop)
    p = (c[i + win] - c[i]) / win + 1e-12
    db = 10 * np.log10(p) - .691
    on = p[db > -70]
    peak = 20 * np.log10(float(np.abs(x).max()) + 1e-9)
    if not len(on):
        return {"lufs": -99.0, "spread": 0.0, "peak": peak}
    rel = 10 * np.log10(on.mean()) - .691 - 10
    on = p[db > max(-70, rel)]
    return {"lufs": float(10 * np.log10(on.mean()) - .691), "spread": float(np.percentile(db, 92) - np.percentile(db, 12)), "peak": peak}


def advise(rows, ref=None, kinds=None):
    """rows: [{id, lufs, spread, peak}] → 각 줄에 kind·to·d를 더한다. ref: 이 클립 크기를 기준으로 (같은 무리 안에서).
    kinds: 사용자가 바꾼 무리 {id: act·amb}."""
    top = max((r["lufs"] for r in rows), default=0)
    for r in rows:
        r["kind"] = "none" if r["lufs"] < QUIET else (kinds or {}).get(r["id"]) or ("act" if r["spread"] >= SPREAD and r["lufs"] > top - NEAR else "amb")
    for kind in ("act", "amb"):
        g = [r for r in rows if r["kind"] == kind]
        if not g:
            continue
        head = next((r for r in g if r["id"] == ref), None)
        to = head["lufs"] if head else float(np.median([r["lufs"] for r in g]))
        for r in g:
            d = max(-MOVE_MAX, min(MOVE_MAX, to - r["lufs"]))
            if d > 0:
                d = max(0.0, min(d, PEAK - r["peak"]))
            r["to"], r["d"] = round(to, 1), round(d, 1) if abs(d) >= IGNORE else 0.0
    for r in rows:
        r.setdefault("to", r["lufs"])
        r.setdefault("d", 0.0)
    return rows



class LevelDesk:
    def __init__(self, api):
        self.api = api
        self.kept = {}

    def _pull(self, path, a, dur):
        r = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-ss", f"{a / TPS:.6f}", "-t", f"{dur / TPS:.6f}", "-i", path, "-map", "0:a:0", "-vn",
                            "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, **prep.NOWIN).stdout
        return np.frombuffer(r[:len(r) // 4 * 4], np.float32)

    def look(self, clip_ids=(), ref=None, kinds=None):
        """고른 소리 클립(없거나 하나뿐이면 기본 소리 트랙 전부)의 지금 크기와 제안."""
        from .sound import clip_spec
        api, p = self.api, self.api._ed.project
        by = p.media_by_id()
        base = next((t for t in p.timeline.tracks if t.kind == "audio"), None)
        pick = [c for t in p.timeline.tracks if t.kind == "audio" for c in t.clips if c.id in set(clip_ids)]
        if len(pick) < 2:
            pick = list(base.clips) if base else []
        jobs = []
        for c in pick:
            m = by.get(c.media)
            if c.kind != "media" or c.mute or not m or not m.audio:
                continue
            sp = clip_spec(c)
            path = api._sound.path(m, sp) if sp and api._sound.ready(m, sp) else m.path
            fx = {x.kind: x.p for x in c.fx if x.on}
            jobs.append((c, path, fx.get("gain") or {}, (fx.get("mute") or {}).get("ranges") or []))

        def one(j):
            c, path, g, mutes = j
            key = (path, c.src_in, c.dur, repr(g), repr(mutes))
            if key not in self.kept:
                x = self._pull(path, c.src_in, c.dur).copy()
                t = c.src_in + np.arange(len(x)) * (TPS / RATE)
                x *= prep.gain_curve(g["pts"], t) if g.get("pts") else (0.0 if g.get("db", 0) <= -60 else 10 ** (g.get("db", 0) / 20))
                for a, b in mutes:
                    x[(t >= a) & (t < b)] = 0
                self.kept[key] = measure(x)
            return self.kept[key]
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(one, jobs))
        names = {m.id: m.path.replace("\\", "/").split("/")[-1] for m in p.media}
        rows = [{"id": c.id, "name": names.get(c.media, ""), "start": c.start, **{k: round(v, 1) for k, v in q.items()}} for (c, *_), q in zip(jobs, got) if q]
        if len(self.kept) > 500:
            self.kept.clear()
        return advise(rows, ref, kinds)

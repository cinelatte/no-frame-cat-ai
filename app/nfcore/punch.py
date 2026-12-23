"""펀치 인: 화면을 확대해서 보여 주는 효과 (중간본 48).

효과 하나: Fx("punch_in", "punch", p={"z0", "z1", "x", "y", "a", "b", "ease"})
  z0 → z1 : 소재 시간 a → b 사이에 바뀌는 배율 (같으면 고정). a 앞은 z0, b 뒤는 z1
  x, y    : 기준점 0~1. 확대해도 이 점은 화면의 같은 자리에 머문다 → 보이는 틀은 늘 화면 안이다
            틀의 왼쪽 = x·(1 - 1/배율), 위 = y·(1 - 1/배율), 크기 = 1/배율
  ease    : 천천히 시작하고 천천히 멈춤 (끄면 같은 빠르기로)
시간이 소재 시간이라 자르고 옮겨도 그 장면에 붙어 있다.

색감·옷 색·컷 연결 처리가 다 끝난 화면 위에 마지막으로 걸고(이미지는 그 위에 얹으므로 확대되지 않음), 소재 시간 10초 눈금의
조각으로 만든다 → 색 처리를 다시 하지 않고, 자르거나 옮겨도 다시 만들지 않는다.
재생·이미지 겹치기·전환·내보내기가 모두 여기서 만든 식(track)을 쓴다.
"""
from __future__ import annotations

import math
from dataclasses import replace

from .resolve import Seg, TRANSITION_KINDS, cache_key, fx_key
from .time import TPS

KIND, ID = "punch_in", "punch"
ZMAX = 3.0
CHUNK = 10 * TPS
VER = 1
HARD = ("cut", "hardcut", "plain")       # 섞지 않고 끊어 잇는 컷 연결: 배율도 딱 바뀐다


def params(c):
    """클립의 펀치 인 설정. 없거나 확대가 없으면 None."""
    if c is None or c.kind != "media":
        return None
    p = next((x.p for x in c.fx if x.kind == KIND and x.on and "z0" in x.p), None)
    return p if p and (p["z0"] > 1.0001 or p["z1"] > 1.0001) else None


def still(p):
    return p is None or abs(p["z0"] - p["z1"]) < 1e-6


def zoom_at(p, t):
    """소재 시간 t의 (배율, 기준점 x, y)."""
    if p is None:
        return 1.0, .5, .5
    if still(p):
        return p["z0"], p["x"], p["y"]
    u = min(1.0, max(0.0, (t - p["a"]) / max(1, p["b"] - p["a"])))
    if p.get("ease"):
        u = u * u * (3 - 2 * u)
    return p["z0"] * (p["z1"] / p["z0"]) ** u, p["x"], p["y"]


def _n(v):
    return f"{v:.7f}".rstrip("0").rstrip(".") or "0"


def _z(p, t0, frame):
    """배율 식. K: 이 화면의 몇 번째 프레임인지 (0부터), t0: 0번째 프레임의 소재 시간."""
    if p is None:
        return "1"
    if still(p):
        return _n(p["z0"])
    d = max(1, p["b"] - p["a"])
    u = f"clip({_n((t0 - p['a']) / d)}+K*{frame / d:.10f},0,1)"
    if p.get("ease"):
        u = f"({u}*{u}*(3-2*{u}))"
    return f"{_n(p['z0'])}*pow({_n(p['z1'] / p['z0'])},{u})"


MOVE, FIXED, EXACT = 0, 1, 2      # 움직임 · 고정(잘라서 키우기, 빠름) · 고정이지만 소수점 자리까지 (움직이는 컷 연결 구간과 맞닿을 때)


def track(p, t0, frame, exact=False):
    """클립 하나의 식 [배율, x, y, 종류]."""
    return [_z(p, t0, frame), _n(p["x"]), _n(p["y"]), MOVE if not still(p) else EXACT if exact else FIXED]


def zone_track(pa, pb, ta, tb, pre, n, frame, hard):
    """컷 연결 처리 구간의 식. ta·tb: 구간 첫 프레임이 앞·뒤 클립의 소재 시간으로 언제인지, pre: 컷 앞 프레임 수, n: 전체.
    섞어 잇는 구간은 앞 배율에서 뒤 배율로 부드럽게 옮겨 가고(중간에 툭 바뀌지 않게), 끊어 잇는 구간은 컷에서 딱 바뀐다."""
    if pre <= 0:
        return track(pb, tb, frame, True) if pb else None
    if pre >= n:
        return track(pa, ta, frame, True) if pa else None
    if pa is None and pb is None:
        return None
    if still(pa) and still(pb) and pa and pb and (pa["z0"], pa["x"], pa["y"]) == (pb["z0"], pb["x"], pb["y"]):
        return track(pa, ta, frame, True)
    ax, ay = (pa or pb)["x"], (pa or pb)["y"]
    bx, by = (pb or pa)["x"], (pb or pa)["y"]
    za, zb = _z(pa, ta, frame), _z(pb, tb, frame)
    if hard:
        pick = lambda u, v: f"if(lt(K,{pre}),{u},{v})"                    # noqa: E731
        return [pick(za, zb), pick(_n(ax), _n(bx)), pick(_n(ay), _n(by)), MOVE]
    w = f"((K+0.5)/{n})"
    w = f"({w}*{w}*(3-2*{w}))"
    mix = lambda u, v: _n(u) if u == v else f"{_n(u)}+{_n(v - u)}*{w}"    # noqa: E731
    return [f"pow({za},1-{w})*pow({zb},{w})", mix(ax, bx), mix(ay, by), MOVE]


def vf(tr):
    """식 → FFmpeg 필터. 소수점 자리까지 맞춰 옮기므로 천천히 움직여도 떨리지 않는다 (화면 크기는 그대로).
    고정(FIXED)은 보일 곳만 잘라 낸다 — 부르는 쪽(prep._zoomed)이 한 번에 결과 크기로 키운다."""
    if not tr:
        return ""
    z, x, y, how = tr
    if how == FIXED:
        return f"crop=w='2*round(iw/{z}/2)':h='2*round(ih/{z}/2)':x='2*round((iw-ow)*{x}/2)':y='2*round((ih-oh)*{y}/2)'"
    z, x, y = (e.replace("K", "(on-1)") for e in (z, x, y))                # on: FFmpeg이 세는 나온 화면 번호 (1부터)
    L = lambda a, s: f"st(0,{z});({a})*{s}*(1-1/ld(0))"                    # noqa: E731
    X0, Y0 = L(x, "W"), L(y, "H")
    X1, Y1 = X0 + "+W/ld(0)", Y0 + "+H/ld(0)"
    return (f"perspective=x0='{X0}':y0='{Y0}':x1='{X1}':y1='{Y0}':x2='{X0}':y2='{Y1}':x3='{X1}':y3='{Y1}':"
            f"interpolation=cubic:eval={'init' if how == EXACT else 'frame'}")


def key_of(base, look, at, n, tr):
    return cache_key("punch", VER, base, list(look), at, n, tr)


def side_track(c, t, frame):
    """전환·이미지 겹치기에서 쓸 식: 클립 c가 소재 시간 t에서 시작할 때. 없으면 None."""
    p = params(c)
    return track(p, t, frame) if p else None


def apply(tl, segs, sigs, by, look, cached=lambda k: False, attempt=None, bypass=False):
    """화면 조각 목록에서 펀치 인이 걸린 곳을 확대한 화면으로 바꾼다.
    look: 결과 화면 크기. attempt: {클립 id: 설정 또는 None} — 끄는 동안 시험해 보는 값 (만들지 않고 바로 보기로만).
    → (조각들, 만들 것 {열쇠: 재료}, 바로 보기 [(시작, 끝, 시간 → (배율, x, y))])
    재료: {"key", "base": ("cache", 열쇠) | ("media", 소재 id), "at": 틱, "n": 프레임 수, "track", "size", "near": 타임라인 자리}"""
    attempt = attempt or {}
    pos = {c.id: c for _, c in tl.clips()}
    seams = {s.id: s for s in tl.seams}
    f = tl.frame

    def par(c):
        if c is not None and c.id in attempt:
            q = attempt[c.id]
            return q if q and (q["z0"] > 1.0001 or q["z1"] > 1.0001) else None
        return params(c)
    if not any(par(c) for c in pos.values()):
        return segs, {}, []
    out, todo, live = [], {}, []
    soft = {i for s in tl.seams if s.kind == "nfc" and (s.pre or s.post) for i in (s.left, s.right)}    # 처리 구간과 맞닿은 클립: 자리를 정확히

    def put(g, key, off, make, look_at, trying):
        """확대한 화면이 있으면 그것을, 없으면 확대 전 화면을 틀고 바로 보기로 확대해 보인다."""
        if not trying and cached(key):
            out.append(Seg(g.start, g.dur, "cache", key, off, g.clip, wait=g.wait if g.wait != key else ""))
            todo.setdefault(key, make)
            return
        out.append(replace(g, wait=g.wait or key))
        live.append((g.start, g.end, look_at))
        if not trying:
            todo.setdefault(key, make)

    for g in segs:
        if g.kind not in ("media", "cache") or not g.clip:
            out.append(g)
            continue
        s = seams.get(g.clip)
        if s is not None:                                                    # 컷 연결 처리 구간
            a, b = pos.get(s.left), pos.get(s.right)
            pa, pb = par(a), par(b)
            if s.kind in TRANSITION_KINDS or not (pa or pb):                 # 전환은 만들 때 이미 확대해 둔다
                out.append(g)
                continue
            n, pre = (s.pre + s.post) // f, s.pre // f
            ta, tb = (a.src_in + a.dur - s.pre) if a else 0, (b.src_in - s.pre) if b else 0
            hard = s.p.get("method") in HARD
            tr = zone_track(pa, pb, ta, tb, pre, n, f, hard)
            z0 = g.start - g.src_in

            def at(t, pa=pa, pb=pb, ta=ta, tb=tb, z0=z0, pre=pre, n=n, hard=hard):
                i = (t - z0) / f
                A, B = zoom_at(pa, ta + t - z0), zoom_at(pb, tb + t - z0)
                A, B = (A if pa else (1.0,) + B[1:]), (B if pb else (1.0,) + A[1:])
                if hard or pre <= 0 or pre >= n:
                    return A if i < pre else B
                w = min(1.0, max(0.0, (i + .5) / n))
                w = w * w * (3 - 2 * w)
                return A[0] ** (1 - w) * B[0] ** w, A[1] + (B[1] - A[1]) * w, A[2] + (B[2] - A[2]) * w
            if tr is None:
                out.append(g)
                continue
            k = key_of(g.ref, look, 0, n, tr)
            put(g, k, g.src_in, {"key": k, "base": ("cache", g.ref), "at": 0, "n": n, "track": tr, "size": tuple(look), "near": g.start,
                                 "media": (a or b).media}, at, bool(set(attempt) & {s.left, s.right}))
            continue
        c = pos.get(g.clip)
        p = par(c)
        if p is None or c.media not in by:
            out.append(g)
            continue
        sig = sigs.get(c.media, c.media)
        fk = g.ref if g.kind == "cache" else fx_key(sig, c.fx, bypass)       # 색을 맞춘 화면이 따로 있으면 그 위에
        t, last = g.start, max(by[c.media].dur, g.src_in + g.dur)
        while t < g.end:                                                     # 소재 시간 10초 눈금으로
            src = g.src_in + t - g.start
            c0 = src // CHUNK * CHUNK
            c1 = min(c0 + CHUNK, last)
            d, n = min(g.end - t, c1 - src), math.ceil((c1 - c0) / f)
            tr = track(p, c0, f, c.id in soft)
            k = key_of(fk or sig, look, c0, n, tr)
            put(replace(g, start=t, dur=d, src_in=src), k, src - c0,
                {"key": k, "base": ("cache", fk) if fk else ("media", c.media), "at": c0, "n": n, "track": tr,
                 "size": tuple(look), "near": t, "media": c.media, "clip": c.id},
                lambda x, p=p, o=src - t: zoom_at(p, x + o), c.id in attempt)
            t += d
    return out, todo, live

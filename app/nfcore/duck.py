"""어떤 소리가 날 때 다른 트랙의 배경음악을 저절로 낮춘다 (중간본 61).

효과는 낮추게 하는 소리 클립(대사·효과음)에 붙는다: Fx("duck", p) —
  on: 소리가 나는 곳 [[소재 시작, 끝], …] (소재 시간이라 자르고 옮겨도 따라간다) · all: True면 클립 내내
  db: 얼마나 낮출지 · in, out: 내려가고 돌아오는 시간(틱) · to: 낮출 트랙들 · skip: 사용자가 '여기는 낮추지 않기'로 한 곳(소재 시간)
낮아지는 쪽 클립에 Fx("noduck")이 있으면 그 클립은 낮추지 않는다. 사용자가 음량 점으로 맞춰 둔 구간도 건드리지 않는다.
화면의 표시, 미리 듣기, 내보내기가 모두 plan 하나를 쓴다 → 보이는 대로 들린다."""
from __future__ import annotations

from .time import TPS

MIN = TPS // 100                     # 가장 짧게 내려가고 돌아오는 시간 (툭 끊기는 소리가 나지 않게)


def fx_of(c, kind):
    return next((x for x in c.fx if x.kind == kind and x.on), None)


def zones(d):
    """사용자가 음량 점으로 높이거나 낮춘 구간 (타임라인 시간). 첫 점의 높이를 바탕으로 본다."""
    f = fx_of(d, "gain")
    ps = (f.p.get("pts") if f else None) or []
    if len(ps) < 2:
        return []
    base, out, off = ps[0][1], [], d.start - d.src_in

    def add(a, b):
        a, b = max(d.start, a + off), min(d.end, b + off)
        if a < b:
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
    for (a, x), (b, y) in zip(ps, ps[1:]):
        if abs(x - base) > .1 or abs(y - base) > .1:
            add(a, b)
    if abs(ps[-1][1] - base) > .1:
        add(ps[-1][0], d.src_in + d.dur)
    return out


def sounds(c, p):
    """이 클립에서 소리가 나는 곳 [(타임라인 시작, 끝, 소재 시작, 소재 끝, 건너뛰는지)]"""
    lo, hi = c.src_in, c.src_in + c.dur
    m = fx_of(c, "mute")
    mute = m.p.get("ranges", []) if m else []                      # 무음으로 해 둔 곳에서는 낮추지 않는다
    rows = [[lo, hi]] if p.get("all") else p.get("on") or []
    out = []
    for s0, s1 in rows:
        a, b = max(lo, s0), min(hi, s1)
        if a >= b:
            continue
        skip = any(min(b, y) - max(a, x) >= (b - a) / 2 for x, y in p.get("skip") or [])
        for x, y in _less(a, b, mute):
            out.append((x - lo + c.start, y - lo + c.start, a, b, skip))
    near, got = int(p.get("in", 0)) + int(p.get("out", 0)) + TPS // 2, []
    for r in out:                                                  # 돌아왔다가 곧바로 다시 내려가면 출렁거린다 → 계속 낮춰 둔다
        q = got[-1] if got else None
        if q and q[4] == r[4] and r[0] - q[1] < near:
            got[-1] = (q[0], r[1], q[2], r[3], r[4])
        else:
            got.append(r)
    return got


def _less(a, b, cuts):
    """[a, b]에서 cuts를 뺀 나머지."""
    for x, y in sorted(cuts):
        if y <= a or x >= b:
            continue
        if x > a:
            yield a, x
        a = max(a, y)
        if a >= b:
            return
    yield a, b


def _keep_out(a, b, up, down, zs):
    """낮출 구간 [a, b]에서 사용자가 맞춘 구간 zs를 뺀 나머지. 내려가고 돌아오는 부분까지 그 밖에 놓인다."""
    rows = [(a, b)]
    for z0, z1 in zs:
        new = []
        for x, y in rows:
            if y + up <= z0 or x - down >= z1:
                new.append((x, y))
                continue
            if min(y, z0 - up) > x:
                new.append((x, min(y, z0 - up)))
            if max(x, z1 + down) < y:
                new.append((max(x, z1 + down), y))
        rows = new
    return rows


def plan(tl):
    """→ ({낮아지는 클립: [[시작, 끝, 내려가는 시간, 돌아오는 시간, dB], …]}, 화면 표시들).
    표시: {clip, a, b, in, out, db, by(낮추게 한 클립), s0, s1, skip}"""
    pieces, marks = {}, []
    for t in tl.tracks:
        if t.kind != "audio" or t.mute:
            continue
        for c in t.clips:
            f = fx_of(c, "duck")
            if not f or c.mute or c.kind != "media":
                continue
            db, down, up = float(f.p.get("db", -12)), max(MIN, int(f.p.get("in", 0))), max(MIN, int(f.p.get("out", 0)))
            rows = sounds(c, f.p)
            for u in tl.tracks:
                if u.id == t.id or u.kind != "audio" or u.mute or u.id not in (f.p.get("to") or []):
                    continue
                for d in u.clips:
                    if d.kind != "media" or d.mute or fx_of(d, "noduck"):
                        continue
                    zs = None
                    for a, b, s0, s1, skip in rows:
                        if a - down >= d.end or b + up <= d.start:
                            continue
                        zs = zones(d) if zs is None else zs
                        for x, y in _keep_out(a, b, up, down, zs):
                            if x - down >= d.end or y + up <= d.start:
                                continue
                            if not skip:
                                pieces.setdefault(d.id, []).append([x, y, down, up, db])
                            marks.append({"clip": d.id, "a": x, "b": y, "in": down, "out": up, "db": db, "by": c.id, "s0": s0, "s1": s1, "skip": skip})
    return pieces, marks


def curve(rows, t):
    """시간 t(틱, numpy)마다의 배수. 화면의 음량선 높이에서 곧게 내려가고 돌아온다 (prep.gain_curve와 같은 식). 겹치면 더 낮은 쪽."""
    import numpy as np
    h = np.ones(len(t), np.float64)
    for a, b, down, up, db in rows:
        low = 0.0 if db <= -60 else 10 ** (db / 40)
        w = np.clip(np.minimum((t - (a - down)) / down, ((b + up) - t) / up), 0, 1)
        h = np.minimum(h, 1 + (low - 1) * w)
    return h * h


def targets(tl, c, home):
    """처음 걸 때 낮출 트랙: 영상과 짝인 소리가 없는 다른 소리 트랙. 여럿이면 배경음악처럼 긴 소리가 있는 쪽."""
    vids = {x.link for t, x in tl.clips() if t.kind == "video" and x.link}
    rows = [t for t in tl.tracks if t.kind == "audio" and t.id != home and t.clips and not any(x.link in vids for x in t.clips)]
    long = [t for t in rows if max(x.dur for x in t.clips) >= 15 * TPS]
    return [t.id for t in long or rows]

"""그래픽 클립 (글자 · 말풍선 · 화살표 · 도형 · 이동 경로) — 중간본 62.

이미지 클립과 같은 자리(영상 위에 쌓는 트랙)에 살고, 소재는 파일이 없는 가짜 이미지 하나(GFX)를 함께 쓴다.
모양은 clip.data["gfx"]에, 화면에서 차지하는 네모는 clip.data["xf"]에 있다 (캔버스 픽셀).
그리는 일은 화면 쪽(ui2/gfx.js) 한 곳에서만 한다: 미리 보기도 내보내기도 같은 그림이다.
여기에는 시간 계산만 있다 (나눌 때 이어지게, 도착지에 닿는 시간). 도착 시간 계산(times)은 gfx.js의 routeTimes와 같아야 한다.
"""
from __future__ import annotations

import json
import math

from .model import Media
from .time import TPS

VER = 1                      # 그리는 방법이 바뀌면 올린다 (만들어 둔 그림을 새로 만든다)
ID = "gfx"
DUR = 4 * 3600 * TPS
TYPES = {"text": "글자", "bubble": "말풍선", "arrow": "화살표", "shape": "도형", "route": "이동 경로"}
GFX = Media(id=ID, path="", kind="image", dur=DUR, sig="gfx", origin={"gfx": True})
MAX = 20000                  # 모양 하나의 글자 수 한도 (프로젝트 파일이 커지지 않게)


def of(c):
    """그래픽 클립이면 모양, 아니면 None."""
    return (c.data or {}).get("gfx") if c is not None and c.media == ID else None


def title(g):
    t = " ".join((g.get("text") or "").split())
    if g["type"] == "route":
        t = " → ".join(p["name"] for p in g.get("pts", ()) if p.get("name"))
        return (TYPES["route"] + (" · " + t if t else ""))[:60]
    return t[:40] or TYPES.get(g["type"], "그래픽")


def clean(g):
    """화면에서 온 모양이 쓸 수 있는 것인지."""
    if not isinstance(g, dict) or g.get("type") not in TYPES:
        raise ValueError("알 수 없는 그래픽입니다")
    if len(json.dumps(g, ensure_ascii=False)) > MAX:
        raise ValueError("글이 너무 깁니다")
    if g["type"] in ("route", "arrow") and len(g.get("pts") or ()) < 2:
        raise ValueError("점이 두 개는 있어야 합니다")
    return g


def nodes(g):
    """경로에서 시간을 갖는 점들의 번호: 출발점, 도착지들, 맨 끝 점."""
    p = g["pts"]
    return [i for i, q in enumerate(p) if i == 0 or i == len(p) - 1 or q.get("stop")]


def times(g, src_in, dur):
    """출발점과 도착지에 닿는 시간 (클립 시작에서 몇 틱, 음수나 dur보다 큰 값도 있을 수 있다)."""
    p, ns = g["pts"], nodes(g)
    far = [0.0]
    for a, b in zip(p, p[1:]):
        far.append(far[-1] + math.hypot(b["x"] - a["x"], b["y"] - a["y"]))
    out = [None if p[i].get("at") is None else float(p[i]["at"] - src_in) for i in ns]
    if out[0] is None:
        out[0] = 0.0
    if out[-1] is None:
        end = ((g.get("fx") or {}).get("out") or {}).get("d", 0) * TPS
        last = max([x for x in out if x is not None])
        t = dur - min(TPS, dur * .12) - end
        out[-1] = t if t > last else last + max(dur - last, TPS) * .5
    k = 0
    while k < len(out) - 1:                                  # 정하지 않은 도착지는 앞뒤 사이를 거리만큼 나눈다 (같은 빠르기)
        j = next(x for x in range(k + 1, len(out)) if out[x] is not None)
        d0, d1 = far[ns[k]], far[ns[j]]
        for x in range(k + 1, j):
            out[x] = out[k] + (out[j] - out[k]) * ((far[ns[x]] - d0) / (d1 - d0) if d1 > d0 else (x - k) / (j - k))
        k = j
    step = TPS / 24
    for x in range(1, len(out)):
        out[x] = max(out[x], out[x - 1] + step)
    return out


def halves(c, t):
    """t에서 나눌 때 두 조각의 data. 움직임이 이어져 보이게: 앞 조각은 사라지는 효과를, 뒤 조각은 나타나는 효과를 뺀다."""
    g = of(c)
    if not g:
        return c.data, c.data
    a, b = json.loads(json.dumps(g)), json.loads(json.dumps(g))
    if g["type"] == "route":
        for i, x in zip(nodes(g), times(g, c.src_in, c.dur)):
            a["pts"][i]["at"] = b["pts"][i]["at"] = round(x + c.src_in)
    (a.get("fx") or {}).pop("out", None)
    (b.get("fx") or {}).pop("in", None)
    lp = (b.get("fx") or {}).get("loop")
    if lp:
        lp["ph"] = (lp.get("ph") or 0) + (t - c.start) / TPS
    return {**c.data, "gfx": a}, {**c.data, "gfx": b}


def local(c):
    """그릴 때 쓰는 모양: 도착 시간을 클립 시작부터의 시간으로 바꾼 것 (옮겨도 같은 그림을 다시 쓰게)."""
    g = json.loads(json.dumps(of(c)))
    for p in g.get("pts", ()):
        if p.get("at") is not None:
            p["at"] -= c.src_in
    return g

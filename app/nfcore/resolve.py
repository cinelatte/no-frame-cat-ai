"""타임라인 → '지금 무엇을 틀어야 하는가'.

재생기와 내보내기는 타임라인을 직접 읽지 않고 여기서 만든 조각 목록만 본다.
- 가공이 필요 없는 곳은 가벼운 사본(프록시)을 그대로 튼다.
- 가공이 필요한 곳(이음매 처리, 색 맞춤)은 캐시에 결과가 있으면 그것을 (펀치 인은 punch.py가 이 목록 위에 건다),
  아직 없으면 가공 전 화면을 '준비 중' 표시와 함께 튼다. 그래서 재생이 기다리지 않는다.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace

from .time import TPS

from . import CORE_VERSION, duck
from .time import secs

# 화면에 실제로 그려야만 보이는 효과 (캐시로 만들어 둔다)
RENDER_FX = ("color_match", "speed", "grade", "fit", "outfit")      # 펀치 인은 이 위에 따로 건다 (punch.py)
WHOLE_FX = ("grade", "color_match", "fit", "outfit")      # 소재 전체에 입혀 미리 만들어 두는 효과


def cache_key(kind, *parts):
    """같은 재료·같은 설정이면 같은 열쇠. 설정이 바뀌면 열쇠가 바뀌어 저절로 새로 만든다."""
    raw = json.dumps([kind, CORE_VERSION, parts], sort_keys=True, ensure_ascii=False, default=list)
    return f"{kind}-{hashlib.sha1(raw.encode()).hexdigest()[:20]}"


PIECE_EDGE = 1           # 컷 연결 화면의 가장자리 채우기 방식 (1: 어두운 끝줄이 띠로 늘어나지 않게) — 바뀌면 다시 만든다
# 처리 조각을 원본과 같은 색 행렬로 싸게 된 판 (중간본 34): 예전 조각(기본 행렬)은 다시 만든다
PIECE_COLOR = 2

SEAM_FX = ("grade", "fit", "color_match", "outfit")  # 처리 전 비교 때 끄는 효과: 이음매 처리가 붙이는 것 + 색감·선명도 맞춤


def fx_key(media_sig, fx, bypass=False):
    """소재 하나에 효과를 입힌 결과의 열쇠. 소재 전체를 한 번 만들어 두므로 잘라도 다시 만들지 않는다."""
    live = [(x.kind, x.p) for x in fx if x.on and x.kind in RENDER_FX and not (bypass and x.kind in SEAM_FX)]
    edge = (PIECE_EDGE,) if any(k == "fit" for k, _ in live) else ()
    return cache_key("fx", media_sig, live, PIECE_COLOR, *edge) if live else None


def nfc_live(s, left, right):
    """이음매 처리(nfc)가 지금 클립 자리와 맞는지. 가장자리를 손으로 옮겼으면 처리 구간을 덮지 않는다."""
    if s.kind != "nfc":
        return True
    return bool(left and right and left.src_in + left.dur == s.p.get("a_end") and right.src_in == s.p.get("b_start"))


def seam_key(seam, left, right, sigs, look=()):
    """look: 결과 화면의 규격 (크기·초당 프레임). 바뀌면 다시 만든다."""
    def side(c, at):
        # 펀치 인은 컷 연결 처리가 끝난 화면 위에 따로 걸므로 처리 구간을 다시 만들지 않는다. 전환은 만들 때 함께 확대한다
        return None if c is None else (sigs.get(c.media), at, [(x.kind, x.p) for x in c.fx if x.on and (x.kind != "punch_in" or seam.kind in TRANSITION_KINDS)])
    # 전환(디졸브·페이드)은 색을 맞춘 화면으로 만든다 (중간본 43: 예전에는 전환 구간만 원래 색이었다)
    dyed = ("fx1",) if seam.kind in TRANSITION_KINDS and any(x.on and x.kind in WHOLE_FX for c in (left, right) if c for x in c.fx) else ()
    return cache_key("seam", PIECE_COLOR, PIECE_EDGE, *dyed, seam.kind, seam.pre, seam.post, seam.p, list(look),
                     side(left, left.src_in + left.dur if left else 0), side(right, right.src_in if right else 0))


def seam_zone(s, pos):
    """이음매 처리·전환이 덮는 구간 → (왼쪽 클립, 오른쪽 클립, 시작, 끝). 한쪽은 None일 수 있다."""
    left = pos.get(s.left) if s.left else None
    right = pos.get(s.right) if s.right else None
    cut = left.end if left else right.start
    return left, right, cut - s.pre, cut + s.post


def zone_extent(tl, s, left, right):
    """컷 연결 처리 화면을 실제로 틀 수 있는 구간 → (시작, 끝). 처리 구간 안에서 클립을 나눠도 그대로 이어지지만,
    나눈 조각을 지우거나 옮기거나 짧게 다듬으면 거기까지만 (지운 화면이 남거나 다른 클립을 덮지 않게 — 중간본 49)."""
    _, _, z0, z1 = seam_zone(s, {c.id: c for c in (left, right) if c})
    if s.kind != "nfc" or not (left and right):
        return z0, z1
    clips = next(t.clips for t in tl.tracks if any(c.id == right.id for c in t.clips))
    look = lambda c: [(x.kind, x.p) for x in c.fx if x.on and x.kind in RENDER_FX]                       # noqa: E731
    at = {c.start: c for c in clips}
    to = {c.end: c for c in clips}
    a, b = left, right
    while a.start > z0:
        q = to.get(a.start)
        if q is None or q.media != a.media or q.src_in + q.dur != a.src_in or look(q) != look(a):
            break
        a = q
    while b.end < z1:
        q = at.get(b.end)
        if q is None or q.media != b.media or b.src_in + b.dur != q.src_in or look(q) != look(b):
            break
        b = q
    return max(z0, a.start), min(z1, b.end)


@dataclass(frozen=True)
class Seg:
    start: int
    dur: int
    kind: str            # media | cache | gap
    ref: str = ""        # 소재 id 또는 캐시 열쇠
    src_in: int = 0
    clip: str = ""
    wait: str = ""       # 아직 못 만든 캐시 열쇠 (있으면 '준비 중'으로 가공 전 화면을 튼다)
    over: tuple = ()     # comp: 위에 겹칠 이미지 클립 id (아래에서 위 순서). clip은 밑에 깔린 영상 클립(없으면 "")
    under: tuple = ()    # comp: 밑 영상이 컷 연결·전환 처리 화면일 때 (캐시 열쇠, 그 화면의 어디부터, 펀치 인이 이미 들어 있는지)

    @property
    def end(self):
        return self.start + self.dur


COMP_CHUNK = 10 * TPS     # 겹친 구간은 10초 눈금으로 나눠 만든다 (고친 곳만 다시 만들게)


TRANSITION_KINDS = ("tr_dissolve", "tr_black", "tr_white")


def image_ramps(tl, images):
    """위에 겹친 이미지의 전환 → {클립 id: (보이는 시작, 보이는 끝, 나타나는 길이, 사라지는 길이)}.
    이미지에서는 전환이 모두 '이미지만 투명하게' 나타나고 사라지는 것이다 (아래 영상은 그대로).
    이미지 둘 사이의 디졸브: 앞 이미지는 경계 뒤까지 이어지며 사라지고, 뒤 이미지는 경계 앞부터 나타난다."""
    pos = {c.id: c for _, c in tl.clips()}
    out = {c.id: [c.start, c.end, 0, 0] for c in pos.values() if c.media in images}
    for s in tl.seams:
        if s.kind not in TRANSITION_KINDS:
            continue
        lc, rc = pos.get(s.left), pos.get(s.right)
        if not ((lc and lc.media in images) or (rc and rc.media in images)):
            continue
        n = s.pre + s.post
        if lc and rc and lc.media in images and rc.media in images:
            out[lc.id][1] = lc.end + s.post
            out[lc.id][3] = n
            out[rc.id][0] = rc.start - s.pre
            out[rc.id][2] = n
        elif lc and lc.media in images and not rc:
            out[lc.id][3] = s.pre
        elif rc and rc.media in images and not lc:
            out[rc.id][2] = s.post
    return {k: tuple(v) for k, v in out.items()}


def is_image_seam(s, pos, images):
    lc, rc = pos.get(s.left), pos.get(s.right)
    return bool((lc and lc.media in images) or (rc and rc.media in images))


def _stacks(tl, images=frozenset(), ramps=None):
    """시간 구간마다 보이는 것: (시작, 끝, 밑에 깔린 영상 클립 또는 None, 위에 겹친 이미지 클립들).
    트랙은 목록 뒤쪽이 위. 영상 클립은 화면 전체를 덮어 그 아래를 가리고, 이미지는 위에 겹친다.
    ramps(image_ramps): 디졸브로 앞뒤로 늘어난 이미지의 보이는 구간."""
    ramps = ramps if ramps is not None else (image_ramps(tl, images) if images else {})
    tracks = [t for t in tl.tracks if t.kind == "video" and not t.hide]

    def span(c):
        r = ramps.get(c.id)
        return (r[0], r[1]) if r else (c.start, c.end)
    cuts = sorted({0, tl.end} | {x for t in tracks for c in t.clips for x in span(c)})
    out = []
    for a, b in zip(cuts, cuts[1:]):
        base, over = None, []
        for t in tracks:
            for c in sorted(t.clips, key=lambda c: span(c)[0]):
                s0, s1 = span(c)
                if s0 <= a and b <= s1:
                    if c.media in images:
                        over.append(c)
                    else:
                        base, over = c, []
        over = tuple(over)
        if out and out[-1][2] is base and out[-1][3] == over and out[-1][1] == a:
            out[-1] = (out[-1][0], b, base, over)
        else:
            out.append((a, b, base, over))
    return out


def _top_clips(tl):
    """(옛 이름) 시간 구간마다 맨 위에 보이는 영상 클립."""
    return [(a, b, over[-1] if over else base) for a, b, base, over in _stacks(tl)]


def video_segments(tl, sigs=None, cached=lambda key: False, images=frozenset(), bypass=False, prev=None):
    """화면에 틀 영상 조각을 시간 순으로. sigs: {소재 id: 파일 지문}. images: 이미지 소재 id들.
    이미지가 겹친 구간은 kind="comp" 조각으로 돌려준다 (부르는 쪽이 만들어 둔 합성 화면으로 바꾼다).
    prev: {이음매 id: (자리, 열쇠)} — 이음매 처리 화면을 다시 만들어야 할 때(옆 클립 색감을 바꾸는 등),
    자른 자리가 그대로면 새 화면이 나올 때까지 바로 전 처리 화면을 튼다 (처리 안 된 컷이 보이지 않게)."""
    sigs = sigs or {}
    segs = []
    for a, b, c, over in _stacks(tl, images):
        if over:
            t = a
            while t < b:
                n = min(b, (t // COMP_CHUNK + 1) * COMP_CHUNK) - t
                segs.append(Seg(t, n, "comp", c.media if c else "", (c.src_in + t - c.start) if c else 0,
                                c.id if c else "", over=tuple(x.id for x in over)))
                t += n
            continue
        if c is None:
            segs.append(Seg(a, b - a, "gap"))
            continue
        off = c.src_in + a - c.start
        key = fx_key(sigs.get(c.media, c.media), c.fx, bypass) if c.kind == "media" else None
        if key and cached(key):
            segs.append(Seg(a, b - a, "cache", key, off, c.id))
        else:
            segs.append(Seg(a, b - a, "media", c.media or "", off, c.id, wait=key or ""))
    # 이음매 처리 결과를 컷 앞뒤에 덮는다
    pos = {c.id: c for _, c in tl.clips()}
    look = (tl.fps, tl.size)
    for s in tl.seams:
        if s.kind in ("cut", "xfade") or not (s.pre or s.post) or is_image_seam(s, pos, images):
            continue                    # 이미지의 전환은 겹치기 합성에서 투명도로 처리한다
        if s.kind == "nfc" and bypass:
            continue
        left, right, z0, z1 = seam_zone(s, pos)
        if not nfc_live(s, left, right):
            continue
        v0, v1 = zone_extent(tl, s, left, right)
        key = seam_key(s, left, right, sigs, look)
        spot = (s.kind, s.pre, s.post, left.media if left else None, left.src_in + left.dur if left else None,
                right.media if right else None, right.src_in if right else None, list(look))
        if cached(key):
            segs = _cover(segs, Seg(v0, v1 - v0, "cache", key, v0 - z0, s.id), s.kind != "nfc")
            if prev is not None:
                prev[s.id] = (spot, key)
            continue
        old = prev.get(s.id) if prev is not None else None
        if old and old[0] == spot and old[1] != key and cached(old[1]):
            segs = _cover(segs, Seg(v0, v1 - v0, "cache", old[1], v0 - z0, s.id, wait=key), s.kind != "nfc")
        else:
            segs = [replace(g, wait=g.wait or key) if g.start < v1 and v0 < g.end else g for g in segs]
    return segs


def _cover(segs, new, zoomed=False):
    """new가 덮는 구간을 기존 조각에서 도려내고 끼운다. 위에 이미지가 겹친 곳은 이미지는 남기고 밑 영상만 new로 바꾼다."""
    out, t = [], new.start                    # t: new를 여기까지 놓았음

    def lay(a, b):
        if a < b:
            out.append(replace(new, start=a, dur=b - a, src_in=new.src_in + a - new.start))
    for g in segs:
        if g.end <= new.start or new.end <= g.start:
            out.append(g)
            continue
        if g.start < new.start:
            out.append(replace(g, dur=new.start - g.start))
        if g.kind == "comp":
            a, b = max(g.start, new.start), min(g.end, new.end)
            lay(t, a)
            out.append(replace(g, start=a, dur=b - a, src_in=g.src_in + a - g.start, under=(new.ref, new.src_in + a - new.start, zoomed), wait=new.wait))
            t = b
        if new.end < g.end:
            d = new.end - g.start
            out.append(replace(g, start=new.end, dur=g.end - new.end, src_in=g.src_in + d))
    lay(t, new.end)
    return sorted(out, key=lambda g: g.start)


def waiting(segs):
    """아직 만들어지지 않아 대기열에 넣어야 할 캐시 열쇠들 (재생 순서대로, 중복 없이)."""
    seen = []
    for g in segs:
        if g.wait and g.wait not in seen:
            seen.append(g.wait)
    return seen


def mpv_edl(segs, path_of, gap_path):
    """재생기(mpv)에 넘길 재생 목록. path_of(조각) → 틀 파일 경로."""
    def q(p):
        return f"%{len(p.encode('utf-8'))}%{p}"
    rows = []                     # [경로, 원본 시작, 길이] — 같은 파일이 끊김 없이 이어지면 한 줄로 합친다
    for g in segs:
        if g.kind == "gap":
            rows.append([gap_path, g.src_in, g.dur, True])
            continue
        p = path_of(g)
        last = rows[-1] if rows else None
        if last and not last[3] and last[0] == p and last[1] + last[2] == g.src_in:
            last[2] += g.dur          # 나누기만 한 자리: 재생 목록이 그대로라 화면을 다시 불러오지 않는다
        else:
            rows.append([p, g.src_in, g.dur, False])
    lines = ["# mpv EDL v0"] + [f"{q(p)},{secs(a):.6f},{secs(d):.6f}" for p, a, d, _ in rows]
    return "\n".join(lines) + "\n"


# ── 소리 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class ASeg:
    track: str
    media: str
    start: int
    dur: int
    src_in: int
    fx: tuple = ()       # ((종류, 설정 JSON), …) 비교할 수 있게 문자열로
    fin: int = 0         # 앞에서 서서히 커지는 길이 (겹쳐 잇기)
    fout: int = 0        # 끝에서 서서히 작아지는 길이
    src_len: int = 0     # 0이 아니면 소재 src_len 만큼을 dur 동안 튼다 (속도 맞춤 구간)
    cstart: int = 0      # 이 조각이 속한 소리 클립의 타임라인 시작·끝 (클립 페이드 인·아웃 자리)
    cend: int = 0

    @property
    def end(self):
        return self.start + self.dur


def _audio_edges(tl):
    """소리 클립마다 이음매 자리의 겹쳐 잇기와 속도 맞춤 → {클립 id: {...}}."""
    pos = {c.id: c for _, c in tl.clips()}
    tr_of = {c.id: t for t, c in tl.clips()}
    out = {}
    for s in tl.seams:
        if s.kind == "xfade":
            a, b = pos.get(s.left), pos.get(s.right)
            if not a or not b or a.end != b.start:
                continue
            h = min(s.pre, b.src_in)
            inner = int(s.p.get("inner", 0))                 # 소재 여유가 모자란 만큼은 클립 안쪽에서 줄이고 키운다
            out.setdefault(a.id, {})["after"] = s.post
            out[a.id]["fout"] = h + s.post + inner // 2
            out.setdefault(b.id, {})["before"] = h
            out[b.id]["fin"] = h + s.post + (inner - inner // 2)
        elif s.kind == "nfc" and s.p.get("ramp"):
            a, b = pos.get(s.left), pos.get(s.right)
            if not nfc_live(s, a, b):
                continue
            r, f = s.p["ramp"], tl.frame
            n, m = r["n"] * f, r["m"] * f
            src = a if r["side"] == "out" else b
            for t, c in tl.clips():
                if t.kind != "audio" or not src.link or c.link != src.link:
                    continue
                if r["side"] == "out" and c.end == a.end and c.dur > n:
                    out.setdefault(c.id, {})["ramp"] = ("out", n, m)
                elif r["side"] == "in" and c.start == b.start and c.dur > n:
                    out.setdefault(c.id, {})["ramp"] = ("in", n, m)
    return out


def _pieces(tid, c, fx, e):
    """소리 클립 하나 → 조각들 (속도 맞춤 구간은 따로, 겹쳐 잇기는 앞뒤로 늘려서)."""
    r = e.get("ramp")
    if r and r[0] == "out":
        n, m = r[1], r[2]
        ps = [[c.start, c.dur - n, c.src_in, 0], [c.end - n, n, c.src_in + c.dur - n, m]]
    elif r:
        n, m = r[1], r[2]
        ps = [[c.start, n, c.src_in + (n - m), m], [c.start + n, c.dur - n, c.src_in + n, 0]]
    else:
        ps = [[c.start, c.dur, c.src_in, 0]]
    before, after = e.get("before", 0), e.get("after", 0)
    if before:
        p = ps[0]
        k = p[3] / p[1] if p[3] else 1.0
        p[0] -= before
        p[1] += before
        p[2] -= int(round(before * k))
        p[3] += int(round(before * k)) if p[3] else 0
    if after:
        p = ps[-1]
        k = p[3] / p[1] if p[3] else 1.0
        p[1] += after
        p[3] += int(round(after * k)) if p[3] else 0
    fade = any(k == "fade" for k, _ in fx)            # 클립 자리는 페이드가 있을 때만 (나누기만 해서는 섞은 소리가 바뀌지 않게)
    segs = [ASeg(tid, c.media, a, d, max(0, s0), fx, src_len=sl, cstart=c.start if fade else 0, cend=c.end if fade else 0)
            for a, d, s0, sl in ps if d > 0]
    if e.get("fin"):
        segs[0] = replace(segs[0], fin=e["fin"])
    if e.get("fout"):
        segs[-1] = replace(segs[-1], fout=e["fout"])
    return segs


SOUND_FX = ("nobgm", "fill")   # 소리 손질 (처리 전 비교 때 끈다)


def audio_layout(tl, bypass=False):
    """섞어야 할 소리 조각 전부. 끈 트랙·끈 클립은 뺀다. bypass: 처리 전 비교 — 소리 손질 효과를 뺀다."""
    edges = _audio_edges(tl)
    low = duck.plan(tl)[0]                                         # 대사·효과음이 날 때 낮추는 곳
    out = []
    for t in tl.tracks:
        if t.kind != "audio" or t.mute:
            continue
        for c in t.clips:
            if c.mute or c.kind != "media":
                continue
            fx = tuple((x.kind, json.dumps(x.p, sort_keys=True)) for x in c.fx
                       if x.on and x.kind not in ("duck", "noduck") and not (bypass and x.kind in SOUND_FX))
            if low.get(c.id):
                fx += (("duck", json.dumps(low[c.id])),)
            for seg in _pieces(t.id, c, fx, edges.get(c.id, {})):
                last = out[-1] if out else None
                if (last and last.track == seg.track and last.media == seg.media and last.fx == seg.fx
                        and not any(k == "fade" for k, _ in seg.fx)          # 클립 페이드는 클립 자리 그대로
                        and not (last.fout or seg.fin or last.src_len or seg.src_len)
                        and last.start + last.dur == seg.start and last.src_in + last.dur == seg.src_in):
                    out[-1] = replace(last, dur=last.dur + seg.dur, fout=seg.fout)   # 나누기만 한 자리는 한 조각으로
                else:
                    out.append(seg)
    return out


def fallback_audio(tl, has_audio=lambda media_id: True):
    """섞은 소리가 준비되기 전에 틀 소리 배치: [(소재 id 또는 None(무음), 소재 시작, 길이)]가 0부터 끝까지 빈틈없이.
    기본 소리 트랙만 (여러 트랙을 섞는 일은 섞은 소리가 한다). 소리가 없는 소재·빈 곳·무음 표시는 None.
    재생기에 영상 속 소리를 맡기면 소리 트랙이 없는 영상을 건너뛰어 뒤 영상 소리가 앞당겨지므로 이 배치를 따로 준다."""
    base = next((t.id for t in tl.tracks if t.kind == "audio"), None)
    rows, t = [], 0

    def add(m, src, dur):
        if dur <= 0:
            return
        last = rows[-1] if rows else None
        if last and last[0] is None and m is None:
            rows[-1] = (None, 0, last[2] + dur)
        elif last and m is not None and last[0] == m and last[1] + last[2] == src:
            rows[-1] = (m, last[1], last[2] + dur)
        else:
            rows.append((m, src if m is not None else 0, dur))
    for seg in sorted((x for x in audio_layout(tl) if x.track == base), key=lambda x: x.start):
        if seg.start + seg.dur <= t:
            continue
        cut = max(0, t - seg.start)                      # 겹치면 앞 조각을 그대로 두고 뒤 조각은 이어지는 부분만
        start, src, dur = seg.start + cut, seg.src_in + cut, seg.dur - cut
        add(None, 0, start - t)
        if not has_audio(seg.media):
            add(None, 0, dur)
        else:
            mutes = []
            for k, v in seg.fx:
                if k == "mute":
                    mutes += json.loads(v).get("ranges", [])
            pos = src
            for r0, r1 in sorted(mutes):
                r0, r1 = max(r0, pos), min(r1, src + dur)
                if r0 >= r1:
                    continue
                add(seg.media, pos, r0 - pos)
                add(None, 0, r1 - r0)
                pos = r1
            add(seg.media, pos, src + dur - pos)
        t = start + dur
    add(None, 0, tl.end - t)
    return rows


def changed_ranges(old, new):
    """두 소리 배치에서 달라진 시간 구간만. 미리 듣기 소리는 이 구간만 다시 섞는다."""
    diff = set(old) ^ set(new)
    out = []
    for a, b in sorted((s.start, s.start + s.dur) for s in diff):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(r) for r in out]

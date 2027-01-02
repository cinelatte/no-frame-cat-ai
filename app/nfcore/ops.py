"""편집 동작.

모든 동작은 (타임라인, …) → 새 타임라인. 원래 타임라인은 건드리지 않는다.
할 수 없는 동작은 EditError를 낸다. 끌어서 다듬기(trim)처럼 '갈 수 있는 데까지'가
자연스러운 동작은 오류 대신 한계에서 멈춘다.
"""
from __future__ import annotations

from dataclasses import replace

from . import duck, gfx
from .model import Clip, Fx, Media, Seam, Track, new_id

INF = float("inf")

# 장면 전환 (컷 연결 처리와 같은 자리를 쓴다: 경계 하나에 하나만)
TRANSITIONS = ("tr_dissolve", "tr_black", "tr_white")
TR_NAMES = {"tr_dissolve": "디졸브", "tr_black": "페이드 (검은 화면)", "tr_white": "페이드 (흰 화면)"}

# 이미지 클립: 길이 제한 없이 늘이고 줄일 수 있게 '아주 긴 소재'로 다룬다.
# 처음에는 소재 한가운데(2시간 지점)를 가리켜 앞쪽으로도 늘일 수 있다.
from .time import TPS as _TPS  # noqa: E402
IMAGE_DUR = 4 * 3600 * _TPS
IMAGE_IN = 2 * 3600 * _TPS
IMAGE_LEN = 5 * _TPS


def default_xf(media, canvas):
    """이미지를 처음 놓을 때의 위치·크기 (캔버스 픽셀). 화면보다 작으면 원본 크기, 크면 화면 안에 들어오게 줄인다.
    가운데에 놓는다. (캠타시아 방식)"""
    cw, ch = canvas
    w, h = media.size or canvas
    k = min(1.0, cw / w, ch / h)
    w, h = max(1, round(w * k)), max(1, round(h * k))
    return {"x": round((cw - w) / 2), "y": round((ch - h) / 2), "w": w, "h": h}


def media_span(media):
    """타임라인에 처음 놓을 때의 (원본 시작, 길이)."""
    return (IMAGE_IN, IMAGE_LEN) if media.kind == "image" else (0, media.dur)


class EditError(Exception):
    pass


# ── 내부 도구 ─────────────────────────────────────────────

def _tracks(tl, track_ids=None, kinds=None):
    """손댈 수 있는 트랙 (잠긴 트랙 제외)."""
    return [t for t in tl.tracks if not t.lock
            and (track_ids is None or t.id in track_ids)
            and (kinds is None or t.kind in kinds)]


def _prune(tl):
    """더는 맞닿지 않는 컷 연결 처리를 지운다. 전환은 클립이 짧아졌으면 클립 길이 안으로 줄인다.
    한쪽만 있는 전환(클립 맨 앞·맨 뒤 페이드)은 그 클립이 있으면 남는다."""
    pos = {c.id: (t.id, c) for t, c in tl.clips()}
    out, changed = [], False
    for s in tl.seams:
        a, b = pos.get(s.left), pos.get(s.right)
        if s.kind in TRANSITIONS and not (s.left and s.right):
            ok = bool(a or b) and not (s.left and not a) and not (s.right and not b)
        else:
            ok = bool(a and b and a[0] == b[0] and a[1].end == b[1].start)
        if not ok:
            changed = True
            continue
        if s.kind in TRANSITIONS:
            pre = min(s.pre, a[1].dur) if a else 0
            post = min(s.post, b[1].dur) if b else 0
            if pre + post <= 0:
                changed = True
                continue
            if (pre, post) != (s.pre, s.post):
                s, changed = replace(s, pre=pre, post=post), True
        out.append(s)
    return replace(tl, seams=tuple(out)) if changed else tl


def _need(tl, clip_ids):
    """고른 클립이 타임라인에 모두 있는지 (화면이 낡은 상태로 부른 경우를 막는다)."""
    have = {c.id for _, c in tl.clips()}
    if set(clip_ids) - have:
        raise EditError("고른 클립을 찾을 수 없습니다. 화면을 새로 고쳐 주세요")


def _links(tl, clip_ids):
    """연결된 짝까지 포함한 id 모음."""
    ids = set(clip_ids)
    links = {c.link for _, c in tl.clips() if c.id in ids and c.link}
    return ids | {c.id for _, c in tl.clips() if c.link in links}


def _set_tracks(tl, tracks):
    return _prune(pin_base(replace(tl, tracks=tuple(tracks))))


def base_pair(tl):
    """맨 아래에 붙어 있는 기본 영상·소리 트랙 id (첫 영상 트랙, 첫 소리 트랙)."""
    v = next((t.id for t in tl.tracks if t.kind == "video"), None)
    a = next((t.id for t in tl.tracks if t.kind == "audio"), None)
    return tuple(x for x in (v, a) if x)


def pin_base(tl):
    """기본 영상 트랙을 맨 아래, 그 바로 위에 기본 소리 트랙. 나머지(이미지 등)는 그 위로 순서 그대로."""
    pair = base_pair(tl)
    ts = [tl.track(i) for i in pair] + [t for t in tl.tracks if t.id not in pair]
    if [t.id for t in ts] == [t.id for t in tl.tracks]:
        return tl
    return replace(tl, tracks=tuple(ts))


def problems(tl, media_dur=None):
    """지켜야 할 규칙을 어긴 곳을 모두 찾아 문장으로 돌려준다. 없으면 빈 목록."""
    out, seen, u = [], set(), tl.frame
    for tr in tl.tracks:
        prev = 0
        for c in tr.clips:
            if c.id in seen:
                out.append(f"클립 id 중복: {c.id}")
            seen.add(c.id)
            if c.dur <= 0:
                out.append(f"길이가 0 이하: {c.id}")
            if c.start < prev:
                out.append(f"겹치거나 순서가 틀림: {tr.id}/{c.id}")
            prev = max(prev, c.end)
            if tr.kind != "audio" and (c.start % u or c.dur % u or c.src_in % u):
                out.append(f"프레임 경계가 아님: {tr.id}/{c.id}")
            if c.kind == "media":
                if c.src_in < 0:
                    out.append(f"소재 시작 전을 가리킴: {c.id}")
                if media_dur and c.media in media_dur and c.src_in + c.dur > media_dur[c.media]:
                    out.append(f"소재 끝을 넘어감: {c.id}")
    if _prune(tl) is not tl:
        out.append("맞닿지 않은 컷 연결 처리가 남아 있음")
    return out


def check(tl, media_dur=None):
    bad = problems(tl, media_dur)
    if bad:
        raise EditError("; ".join(bad))
    return tl


def _no_overlap(tl):
    for tr in tl.tracks:
        prev = 0
        for c in tr.clips:
            if c.start < prev:
                raise EditError("다른 클립과 겹칩니다")
            prev = c.end
    return tl


# ── 트랙 ──────────────────────────────────────────────────

def add_track(tl, kind, name="", track_id=None, at=None):
    """트랙 추가. 트랙은 아래에서부터 쌓인다 (목록의 뒤쪽이 위, 위 트랙이 아래 트랙을 덮는다).
    at: 넣을 자리 (0이 맨 아래). 없으면 맨 위."""
    n = sum(t.kind == kind for t in tl.tracks) + 1
    label = {"video": "영상", "audio": "소리", "text": "글자"}[kind]
    tr = Track(id=track_id or new_id("t"), kind=kind, name=name or f"{label} {n}")
    ts = list(tl.tracks)
    low = len(base_pair(tl))                 # 기본 영상·소리 트랙 사이나 아래로는 넣지 않는다
    ts.insert(len(ts) if at is None else max(low, min(at, len(ts))), tr)
    return pin_base(replace(tl, tracks=tuple(ts)))


def move_track(tl, track_id, index):
    """트랙 순서 바꾸기 (0이 맨 아래). 화면에서 겹치는 순서도 바뀐다."""
    tr = tl.track(track_id)
    pair = base_pair(tl)
    if track_id in pair:
        raise EditError("맨 아래 영상·소리 트랙은 옮길 수 없습니다")
    ts = [t for t in tl.tracks if t.id != track_id]
    index = max(len(pair), min(int(index), len(ts)))
    ts.insert(index, tr)
    if [t.id for t in ts] == [t.id for t in tl.tracks]:
        return tl
    return replace(tl, tracks=tuple(ts))


def remove_track(tl, track_id):
    """트랙을 그 안의 클립과 함께 지운다. 영상·소리 트랙은 종류마다 하나는 남긴다."""
    tr = tl.track(track_id)
    if tr.kind in ("video", "audio") and sum(t.kind == tr.kind for t in tl.tracks) <= 1:
        raise EditError(f"{'영상' if tr.kind == 'video' else '소리'} 트랙은 하나는 남겨 두어야 합니다")
    if tr.lock:
        raise EditError("잠긴 트랙입니다. 자물쇠를 풀고 지워 주세요")
    return _set_tracks(tl, [t for t in tl.tracks if t.id != track_id])


def set_track(tl, track_id, **flags):
    """mute, lock, hide, name 바꾸기."""
    return replace(tl, tracks=tuple(replace(t, **flags) if t.id == track_id else t for t in tl.tracks))


# ── 놓기 ──────────────────────────────────────────────────

def place(tl, track_id, clip):
    """빈자리에 클립을 놓는다. 겹치면 오류."""
    tr = tl.track(track_id)
    if tr.lock:
        raise EditError("잠긴 트랙입니다")
    if clip.start < 0:
        raise EditError("타임라인 시작보다 앞입니다")
    clips = tuple(sorted(tr.clips + (clip,), key=lambda c: c.start))
    return _no_overlap(_set_tracks(tl, [replace(t, clips=clips) if t.id == track_id else t for t in tl.tracks]))


def append_media(tl, media: Media, v=None, a=None, at=None):
    """소재를 트랙 끝에 붙인다. 영상과 그 소리는 연결된 한 쌍으로 들어간다."""
    vt = tl.track(v) if v else (tl.first("video") if media.kind != "audio" else None)
    at_track = tl.track(a) if a else (tl.first("audio") if media.audio or media.kind == "audio" else None)
    used = [t for t in (vt, at_track) if t]
    start = at if at is not None else max((t.clips[-1].end for t in used if t.clips), default=0)
    link = new_id("l") if len(used) == 2 else None
    src, dur = media_span(media)
    data = {"xf": default_xf(media, tl.size)} if media.kind == "image" else {}
    for t in used:
        tl = place(tl, t.id, Clip(id=new_id("c"), start=start, dur=dur, media=media.id, src_in=src, link=link,
                                  data=dict(data)))
    return tl


def insert(tl, t, items):
    """t 자리에 끼워 넣고 뒤를 민다. items: [(트랙 id, 클립), …] 클립의 start는 무시한다."""
    span = max(c.dur for _, c in items)
    tl = split(tl, t)
    tl = _shift_after(tl, t, span)
    for tid, c in items:
        tl = place(tl, tid, replace(c, start=t))
    return tl


def _shift_after(tl, t, d, track_ids=None):
    """t 이후에 시작하는 클립을 d만큼 민다 (잠기지 않은 트랙)."""
    if not d:
        return tl
    ids = {tr.id for tr in _tracks(tl, track_ids)}
    out = [replace(tr, clips=tuple(replace(c, start=c.start + d) if c.start >= t else c for c in tr.clips))
           if tr.id in ids else tr for tr in tl.tracks]
    return _no_overlap(_set_tracks(tl, out))


# ── 자르기 ────────────────────────────────────────────────

def split(tl, t, track_ids=None, clip_ids=None, linked=True):
    """t에서 자른다.

    clip_ids를 주면 그 클립(과 연결된 짝)만, 안 주면 대상 트랙에서 t에 걸친 클립 전부.
    왼쪽 조각이 원래 id를 갖는다.
    """
    only = None
    if clip_ids is not None:
        _need(tl, clip_ids)
        only = _links(tl, clip_ids) if linked else set(clip_ids)
    target = {tr.id for tr in _tracks(tl, track_ids)}
    cut = {c.id for tr, c in tl.clips()
           if tr.id in target and c.start < t < c.end and (only is None or c.id in only)}
    if not cut:
        return tl
    # 묶음에서 t에 걸친 것이 전부 잘리면, t 뒤쪽은 새 묶음으로 떨어져 나간다
    crossing = {}
    for _, c in tl.clips():
        if c.link and c.start < t < c.end:
            crossing.setdefault(c.link, set()).add(c.id)
    relink = {l: new_id("l") for l, ids in crossing.items() if ids <= cut}
    moved, out = {}, []
    for tr in tl.tracks:
        clips = []
        for c in tr.clips:
            if c.id in cut:
                rid = new_id("c")
                moved[c.id] = rid
                fl, fr = _split_fades(c, t)
                dl, dr = gfx.halves(c, t)
                clips.append(replace(c, dur=t - c.start, fx=fl, data=dl))
                clips.append(replace(c, id=rid, start=t, dur=c.end - t, src_in=c.src_in + t - c.start,
                                     link=relink.get(c.link, c.link), fx=fr, data=dr))
            elif c.start >= t and c.link in relink:
                clips.append(replace(c, link=relink[c.link]))
            else:
                clips.append(c)
        out.append(replace(tr, clips=tuple(clips)))
    # 잘린 클립의 끝에 있던 컷 연결 처리는 오른쪽 조각으로 넘어간다
    seams = tuple(replace(s, left=moved.get(s.left, s.left)) for s in tl.seams)
    return _prune(replace(tl, tracks=tuple(out), seams=seams))


# ── 지우기 ────────────────────────────────────────────────

def delete_range(tl, t0, t1, track_ids=None, ripple=False):
    """구간을 지운다. ripple이면 뒤를 당겨 붙인다 (대상 트랙 전부 함께)."""
    if t1 <= t0:
        return tl
    tl = split(split(tl, t0, track_ids), t1, track_ids)
    ids, span = {tr.id for tr in _tracks(tl, track_ids)}, t1 - t0
    out = []
    for tr in tl.tracks:
        if tr.id in ids:
            tr = replace(tr, clips=tuple(
                replace(c, start=c.start - span) if ripple and c.start >= t1 else c
                for c in tr.clips if not (t0 <= c.start and c.end <= t1)))
        out.append(tr)
    return _no_overlap(_set_tracks(tl, out))


def delete_clips(tl, clip_ids, ripple=False, linked=True):
    """클립을 지운다 (Delete: 고른 클립과 그 소리만, 빈자리를 남김).
    ripple이면 같은 트랙의 뒤 클립만 당긴다. 화면의 Ctrl+Delete는 ripple_delete_clips를 쓴다."""
    _need(tl, clip_ids)
    ids = _links(tl, clip_ids) if linked else set(clip_ids)
    out = []
    for tr in tl.tracks:
        if tr.lock or not any(c.id in ids for c in tr.clips):
            out.append(tr)
            continue
        clips, shift = [], 0
        for c in tr.clips:
            if c.id in ids:
                shift += c.dur if ripple else 0
            else:
                clips.append(replace(c, start=c.start - shift) if shift else c)
        out.append(replace(tr, clips=tuple(clips)))
    return _set_tracks(tl, out)


XFADE = 7_056_000        # 소리를 잘라 이은 자리에서 겹쳐 잇는 길이 (10ms). 툭 끊기는 소리를 막는다


def _spans(tl, clip_ids):
    """고른 클립(과 연결된 짝)이 차지한 시간 구간들을 합친 것."""
    ids = _links(tl, clip_ids)
    return _merge([[c.start, c.end] for _, c in tl.clips() if c.id in ids])


def span_report(tl, clip_ids):
    """Ctrl+Delete로 고른 클립과 함께 지워지거나 잘리는 다른 것들 (지운 뒤 알림에 쓴다).

    [{"track", "kind", "clip", "action": removed | cut | shortened}]
    """
    own = _links(tl, clip_ids)
    spans = _spans(tl, clip_ids)
    aligned = all(a % tl.frame == 0 and b % tl.frame == 0 for a, b in spans)
    out = []
    for tr in _tracks(tl):
        if not aligned and tr.kind != "audio":
            continue
        for c in tr.clips:
            if c.id in own:
                continue
            cover = sum(max(0, min(c.end, b) - max(c.start, a)) for a, b in spans)
            if cover:
                action = "removed" if cover >= c.dur else ("shortened" if tr.kind == "text" else "cut")
                out.append({"track": tr.id, "kind": tr.kind, "clip": c.id, "action": action})
    return out


def ripple_delete_clips(tl, clip_ids):
    """고른 클립을 지우고 그 시간을 모든 트랙에서 잘라 내어 뒤를 당겨 붙인다 (Ctrl+Delete).

    - 연결된 짝(영상의 소리)도 함께 지운다.
    - 다른 영상·소리 트랙: 그 구간만 잘라 내고 앞뒤를 잇는다. 소리는 이은 자리를 XFADE만큼 겹쳐 잇는다.
    - 글자 트랙: 구간 안에 있던 자막은 지우고, 걸친 자막은 길이만 줄여 한 덩어리로 둔다.
    - 잠긴 트랙은 건드리지 않는다.
    - 고른 것이 프레임 경계에 있지 않은 소리 클립이면, 영상·글자 트랙은 건드리지 않고 소리 트랙끼리만 당긴다.
    """
    _need(tl, clip_ids)
    own = _links(tl, clip_ids)
    for tr, c in tl.clips():
        if c.id in own and tr.lock:
            raise EditError("잠긴 트랙입니다")
    spans = _spans(tl, clip_ids)
    if not spans:
        return tl
    aligned = all(a % tl.frame == 0 and b % tl.frame == 0 for a, b in spans)
    cut_ids = {tr.id for tr in _tracks(tl, kinds=("video", "audio") if aligned else ("audio",))}
    text_ids = {tr.id for tr in _tracks(tl, kinds=("text",))} if aligned else set()
    for t0, t1 in reversed(spans):                     # 뒤쪽 구간부터 (앞이 밀리지 않게)
        before = {c.id: (tr.id, c) for tr, c in tl.clips()}
        tl = delete_range(tl, t0, t1, track_ids=cut_ids, ripple=True)
        tl = _shorten_text(tl, t0, t1, text_ids)
        tl = _join_audio(tl, before, t0, t1)
    return tl


def _shorten_text(tl, t0, t1, track_ids):
    span = t1 - t0
    out = []
    for tr in tl.tracks:
        if tr.id not in track_ids:
            out.append(tr)
            continue
        clips = []
        for c in tr.clips:
            if c.end <= t0:
                clips.append(c)
            elif c.start >= t1:
                clips.append(replace(c, start=c.start - span))
            else:
                cover = min(c.end, t1) - max(c.start, t0)
                if cover < c.dur:
                    clips.append(replace(c, start=min(c.start, t0), dur=c.dur - cover))
        out.append(replace(tr, clips=tuple(clips)))
    return _no_overlap(_set_tracks(tl, out))


def _join_audio(tl, before, t0, t1):
    """구간을 잘라 낸 자리에서, 같은 소리 클립의 앞뒤 조각이 맞닿았으면 겹쳐 잇기를 건다."""
    for tr in tl.tracks:
        if tr.kind != "audio" or tr.lock:
            continue
        for a, b in zip(tr.clips, tr.clips[1:]):
            if a.end != t0 or b.start != t0 or a.id not in before or before[a.id][1].end <= t0:
                continue
            if a.media == b.media and b.src_in == a.src_in + a.dur + (t1 - t0):     # 한 클립이 잘린 두 조각
                x = min(XFADE // 2, a.dur, b.dur)
                if x > 0:
                    tl = set_seam(tl, a.id, b.id, "xfade", pre=x, post=x)
    return tl


# ── 다듬기·옮기기 ─────────────────────────────────────────

def trim(tl, clip_id, edge, t, linked=True, ripple=False, media_dur=None):
    """클립의 앞(edge='in')이나 뒤('out')를 t까지 늘이거나 줄인다.

    갈 수 없는 곳이면 갈 수 있는 데까지만 간다 (소재 끝, 옆 클립, 최소 1프레임).
    linked: 같은 자리에 가장자리가 있는 연결 짝도 함께.
    ripple: 옆 클립에 막히지 않고, 바뀐 길이만큼 뒤 전체(모든 트랙)를 민다.
    """
    _, c0 = tl.find(clip_id)
    unit = tl.frame
    at = c0.start if edge == "in" else c0.end
    group = {clip_id}
    if linked and c0.link:
        group |= {c.id for _, c in tl.clips()
                  if c.link == c0.link and (c.start if edge == "in" else c.end) == at}
    lo, hi = -INF, INF
    for tr, c in tl.clips():
        if c.id not in group:
            continue
        if tr.lock:
            raise EditError("잠긴 트랙입니다")
        i = tr.clips.index(c)
        if edge == "in":
            hi = min(hi, c.dur - unit)
            if c.kind == "media":
                lo = max(lo, -c.src_in)
            if not ripple:
                lo = max(lo, (tr.clips[i - 1].end if i else 0) - c.start)
        else:
            lo = max(lo, unit - c.dur)
            if media_dur and c.media in media_dur:
                hi = min(hi, media_dur[c.media] - c.src_in - c.dur)
            if not ripple and i + 1 < len(tr.clips):
                hi = min(hi, tr.clips[i + 1].start - c.end)
    d = int(max(lo, min(hi, t - at)))
    if d == 0:
        return tl
    old_end = c0.end
    out = []
    for tr in tl.tracks:
        clips = []
        for c in tr.clips:
            if c.id in group:
                if edge == "out":
                    c = replace(c, dur=c.dur + d)
                elif ripple:
                    c = replace(c, src_in=c.src_in + d, dur=c.dur - d)
                else:
                    c = replace(c, start=c.start + d, src_in=c.src_in + d, dur=c.dur - d)
            elif ripple and not tr.lock and c.start >= old_end:
                c = replace(c, start=c.start + (d if edge == "out" else -d))
            clips.append(c)
        out.append(replace(tr, clips=tuple(clips)))
    return _no_overlap(_set_tracks(tl, out))


def move(tl, clip_ids, dt, to_track=None, linked=True):
    """클립을 dt만큼 옮긴다. to_track: {클립 id: 옮겨 갈 트랙 id} (같은 종류 트랙만)."""
    _need(tl, clip_ids)
    ids = _links(tl, clip_ids) if linked else set(clip_ids)
    to_track = to_track or {}
    moving, rest = [], {}
    for tr in tl.tracks:
        keep = []
        for c in tr.clips:
            if c.id in ids:
                if tr.lock:
                    raise EditError("잠긴 트랙입니다")
                dst = tl.track(to_track.get(c.id, tr.id))
                if dst.kind != tr.kind or dst.lock:
                    raise EditError("그 트랙으로는 옮길 수 없습니다")
                moving.append((dst.id, replace(c, start=c.start + dt)))
            else:
                keep.append(c)
        rest[tr.id] = keep
    if any(c.start < 0 for _, c in moving):
        raise EditError("타임라인 시작보다 앞입니다")
    for tid, c in moving:
        rest[tid].append(c)
    out = [replace(tr, clips=tuple(sorted(rest[tr.id], key=lambda c: c.start))) for tr in tl.tracks]
    return _no_overlap(_set_tracks(tl, out))


def _moving(tl, clip_ids, dt, to_track, linked):
    """옮길 클립들: [(갈 트랙 id, 원래 트랙 id, 클립)]"""
    _need(tl, clip_ids)
    ids = _links(tl, clip_ids) if linked else set(clip_ids)
    to_track = to_track or {}
    out = []
    for tr, c in tl.clips():
        if c.id not in ids:
            continue
        if tr.lock:
            raise EditError("잠긴 트랙입니다")
        dst = tl.track(to_track.get(c.id, tr.id))
        if dst.kind != tr.kind or dst.lock:
            raise EditError("그 트랙으로는 옮길 수 없습니다")
        out.append((dst.id, tr.id, c))
    if any(c.start + dt < 0 for _, _, c in out):
        raise EditError("타임라인 시작보다 앞입니다")
    return ids, out


def _lands_free(tl, ids, items, dt):
    for dst, _, c in items:
        a, b = c.start + dt, c.end + dt
        if any(o.id not in ids and o.start < b and a < o.end for o in tl.track(dst).clips):
            return False
    return True


def drop_clips(tl, clip_ids, dt, to_track=None, linked=True, mode="push"):
    """끌어 옮긴 클립을 놓는다.

    가는 자리가 비어 있으면 그냥 옮긴다 (원래 자리는 빈자리).
    다른 클립과 겹치면
      mode='push'      : 원래 자리를 닫고, 놓은 곳에서 가까운 클립 경계에 끼워 넣어 그 트랙들의 뒤를 민다
                         (장면 순서 바꾸기. 배경 소리처럼 옮기지 않은 트랙은 그대로)
      mode='overwrite' : 원래 자리는 빈자리로 두고, 놓은 자리에 있던 부분을 지우고 그 위에 놓는다
    """
    ids, items = _moving(tl, clip_ids, dt, to_track, linked)
    if not items:
        return tl
    if _lands_free(tl, ids, items, dt):
        return move(tl, clip_ids, dt, to_track, linked)
    if mode == "overwrite":
        out = delete_clips(tl, list(ids), ripple=False, linked=False)
        for dst, _, c in items:
            out = delete_range(out, c.start + dt, c.end + dt, track_ids=[dst])
        for dst, _, c in items:
            out = place(out, dst, replace(c, start=c.start + dt))
        return out
    # 밀어내기 (순서 바꾸기)
    g0 = min(c.start for _, _, c in items)
    g1 = max(c.end for _, _, c in items)
    prim = next((d for d, _, c in items if tl.track(d).kind == "video"), items[0][0])
    removed = [c for _, src, c in items if src == prim]
    target = g0 + dt

    def mapped(t):                                  # 원래 자리를 닫은 뒤의 시간으로
        return t - sum(min(max(t - r.start, 0), r.dur) for r in removed)
    out = delete_clips(tl, list(ids), ripple=True, linked=False)
    t = fsnap_edge(out.track(prim), mapped(target))
    dsts = sorted({d for d, _, _ in items})
    out = split(out, t, track_ids=dsts)
    span = g1 - g0
    out = _shift_after(out, t, span, track_ids=dsts)
    for dst, _, c in items:
        out = place(out, dst, replace(c, start=t + c.start - g0))
    return out


def fsnap_edge(track, t):
    """t가 클립 안이면 가까운 클립 경계로, 빈자리면 그대로."""
    for c in track.clips:
        if c.start < t < c.end:
            return c.start if t - c.start <= c.end - t else c.end
    return max(0, t)


# ── 끌어 옮기기 (중간본 46) ───────────────────────────────
# 화면의 미리보기와 실제로 놓는 일이 모두 _drag 하나를 쓴다 → 보이는 자리에 그대로 놓인다.
#   클립 위에 놓기(커서가 다른 클립 위) : 순서 바꾸기 — 그 클립의 앞이나 뒤에 끼우고 원래 자리는 닫는다
#                                        (이미지·배경 소리 트랙은 원래 자리를 닫지 않아 나머지가 제자리에 있다)
#   그 밖                              : 놓은 자리 그대로. 뒤 클립과 겹치면 겹친 만큼만 뒤를 민다
#   Shift                              : 고른 클립과 그 뒤 전체가 함께
#   자석 트랙                          : 빈틈 없이 순서만 바뀐다 (pack)
# 밀리는 영상의 소리는 어느 트랙에 있든 함께 밀린다. 소리만 따로 옮기다 다른 영상의 소리와 겹치면
# 밀지 않고 빈 소리 트랙에 놓는다 (밀면 그 영상과 소리가 어긋나므로).

def _synced(tl, ids=()):
    """영상과 연결된 소리 클립 id들 (ids에 든 영상은 빼고 본다)."""
    vids = {c.link for tr, c in tl.clips() if tr.kind == "video" and c.link and c.id not in ids}
    return {c.id for tr, c in tl.clips() if tr.kind == "audio" and c.link in vids}


def _audio_room(tl, t0, t1, first=(), skip=()):
    """t0~t1이 빈 소리 트랙 id. 없으면 새로 만든다 → (타임라인, 트랙 id)"""
    auds = [t for t in tl.tracks if t.kind == "audio" and not t.lock and not t.magnet]
    for tr in sorted(auds, key=lambda t: t.id not in first):
        if _free(tr, t0, t1, skip):
            return tl, tr.id
    tid = new_id("t")
    return add_track(tl, "audio", track_id=tid), tid


def _arrange(tl, starts, track_of=None, fixed=()):
    """클립들의 새 시작 자리(starts)와 트랙(track_of)대로 놓고, 겹치는 곳을 푼다.
    fixed: 움직이지 않을 것(사용자가 놓은 것). 나머지는 겹친 만큼 뒤로 밀리고, 연결된 짝도 같이 밀린다."""
    track_of, fixed, f = dict(track_of or {}), set(fixed), tl.frame
    home, by = {}, {}
    for tr, c in tl.clips():
        home[c.id], by[c.id] = track_of.get(c.id, tr.id), c
    pos = {i: starts.get(i, c.start) for i, c in by.items()}
    group = {}
    for i, c in by.items():
        if c.link:
            group.setdefault(c.link, []).append(i)
    order = {t.id: [i for i in by if home[i] == t.id] for t in tl.tracks}
    sync = _synced(tl)
    kind = {t.id: t.kind for t in tl.tracks}
    spill = []

    def push(i, d):
        d = (d + f - 1) // f * f
        for j in group.get(by[i].link, [i]) if by[i].link else [i]:
            if j not in fixed:
                pos[j] += d
    for _ in range(8 * len(by) + 8):
        moved = False
        for t in sorted(tl.tracks, key=lambda t: t.kind == "audio"):         # 영상부터: 영상이 밀리면 소리는 따라간다
            end, prev = 0, None
            order[t.id].sort(key=lambda i: (pos[i], i not in fixed, by[i].start))
            for i in order[t.id]:
                if i in spill:
                    continue
                if pos[i] < end:
                    if kind[t.id] == "audio" and (i in fixed or i in sync):
                        spill.append(i if i in fixed or prev not in fixed else prev)
                        moved = True
                        break
                    if i in fixed and prev in fixed:
                        raise EditError("다른 클립과 겹칩니다")
                    if i in fixed:                       # 놓은 것은 그대로, 앞에서 걸친 것이 그 뒤로
                        push(prev, pos[i] + by[i].dur - pos[prev])
                    else:
                        push(i, end - pos[i])
                    moved = True
                end, prev = pos[i] + by[i].dur, i
            if moved:
                break
        if not moved:
            break
    else:
        raise EditError("다른 클립과 겹칩니다")
    for tr, c in tl.clips():
        if tr.lock and (pos[c.id] != c.start or home[c.id] != tr.id):
            raise EditError("잠긴 트랙의 클립이 밀려야 해서 옮길 수 없습니다")
    out = []
    for t in tl.tracks:
        cs = [replace(by[i], start=pos[i]) if pos[i] != by[i].start else by[i] for i in order[t.id] if i not in spill]
        out.append(replace(t, clips=tuple(sorted(cs, key=lambda c: c.start))))
    new = replace(tl, tracks=tuple(out))
    for i in spill:                                   # 겹치는 소리: 빈 소리 트랙에
        new, tid = _audio_room(new, pos[i], pos[i] + by[i].dur)
        new = replace(new, tracks=tuple(replace(t, clips=tuple(sorted(t.clips + (replace(by[i], start=pos[i]),), key=lambda c: c.start)))
                                        if t.id == tid else t for t in new.tracks))
    return _no_overlap(_set_tracks(new, new.tracks))


def pack(tl):
    """자석 트랙들의 빈틈을 없앤다. 연결된 소리는 함께 움직이고, 연결되지 않은 다른 트랙(배경 소리 등)은 그대로."""
    for tid in [t.id for t in tl.tracks if t.magnet and not t.lock]:
        tr = tl.track(tid)
        if tr.kind == "audio" and any(c.id in _synced(tl) for c in tr.clips):
            continue                                    # 영상과 짝인 소리가 섞인 소리 트랙은 붙이면 화면과 어긋난다
        at, starts, link = 0, {}, {}
        for c in tr.clips:
            if c.start != at:
                starts[c.id] = at
                if c.link:
                    link[c.link] = at - c.start
            at += c.dur
        if not starts:
            continue
        for t, c in tl.clips():
            if t.id != tid and c.link in link:
                starts[c.id] = max(0, c.start + link[c.link])
        tl = _arrange(tl, starts, fixed={c.id for c in tr.clips} | set(starts))
    return tl


def _ripple_move(tl, ids, dt):
    """Shift 끌기: 고른 클립이 있는 트랙마다 그 클립부터 뒤 전체를 함께. 앞으로 당길 때는 앞 클립에 닿을 때까지만."""
    first = {}
    for tr, c in tl.clips():
        if c.id in ids:
            first[tr.id] = min(first.get(tr.id, INF), c.start)
    go = _links(tl, [c.id for tr, c in tl.clips() if tr.id in first and c.start >= first[tr.id]])
    for tr in tl.tracks:
        prev = 0
        for c in tr.clips:
            if c.id in go:
                if tr.lock:
                    raise EditError("잠긴 트랙의 클립이 함께 움직여야 해서 옮길 수 없습니다")
                if prev is not None:
                    dt = max(dt, prev - c.start)
                prev = None                              # 바로 뒤의 함께 가는 것들은 간격이 그대로
            else:
                prev = c.end
    if not dt:
        return tl
    return _arrange(tl, {c.id: c.start + dt for _, c in tl.clips() if c.id in go}, fixed=go)


def _drag(tl, clip_ids, dt, to_track=None, linked=True, pt=None, shift=False, over=False, info=None):
    """info에는 끼워 넣는 자리를 적는다: edge(지금 화면의 시각), after·before(그 앞뒤 클립). to_track의 "+"는 맨 위에 새로 만드는 트랙.
    → (새 타임라인, 어떻게 놓였는지: "free" 그 자리 | "order" 순서 바꾸기 | "ripple" 뒤까지 함께 | "over" 덮어쓰기 | "room" 다른 소리 트랙)"""
    _need(tl, clip_ids)
    mine = _links(tl, clip_ids) if linked else set(clip_ids)
    dt = max(int(dt), -min((c.start for _, c in tl.clips() if c.id in mine), default=0))
    if to_track and "+" in to_track.values():
        kind = tl.find(next(i for i, t in to_track.items() if t == "+"))[0].kind
        tid = new_id("t")
        tl = add_track(tl, kind, track_id=tid)
        to_track = {i: tid if t == "+" else t for i, t in to_track.items()}
    if over:
        return drop_clips(tl, clip_ids, dt, to_track, linked, "overwrite"), "over"
    ids, items = _moving(tl, clip_ids, dt, to_track, linked)
    if shift and not to_track and not any(tl.track(s).magnet for _, s, _ in items):
        return _ripple_move(tl, ids, dt), "ripple"
    g0, g1 = min(c.start for _, _, c in items), max(c.end for _, _, c in items)
    dst, src, lead = next((x for x in items if tl.track(x[0]).kind == "video"), items[0])
    prim = tl.track(dst)
    rest = [c for c in prim.clips if c.id not in ids]
    pt = (g0 + g1) // 2 + dt if pt is None else int(pt)
    track_of = {c.id: d for d, s, c in items if d != s}
    sync = _synced(tl, ids)
    hit = next((c for c in rest if c.start <= pt < c.end), None)
    if hit is None and prim.magnet and rest:
        hit = rest[-1] if pt >= rest[-1].end or pt >= sum(c.dur for c in rest) else next(c for c in rest if c.end > pt)
    lone = prim.kind == "audio" and any(c.id in sync for c in rest)
    if info is not None and hit is not None and not lone:
        k = rest.index(hit) + (0 if pt - hit.start < hit.end - pt else 1)
        info.update(edge=hit.start if k == rest.index(hit) else hit.end, after=rest[k - 1].id if k else "", before=rest[k].id if k < len(rest) else "", track=dst)
    if hit is not None and not lone and not prim.magnet and dst != next((t.id for t in tl.tracks if t.kind == "video"), None):
        # 이미지·배경 소리 트랙: 아래 영상에 맞춰 둔 것들이라 원래 자리를 닫지 않는다. 그 클립의 앞이나 뒤에 놓고 겹친 만큼만 민다
        at = hit.start if pt - hit.start < hit.end - pt else hit.end
        return _arrange(tl, {c.id: max(0, at + c.start - g0) for _, _, c in items}, track_of, fixed=ids), "order"
    if hit is not None and not lone:
        gone = [c for d, s, c in items if s == dst]

        def closed(t):                                   # 원래 자리를 닫은 뒤의 시간으로
            return t - sum(min(max(t - r.start, 0), r.dur) for r in gone)

        def own(t):                                      # 고른 것들 사이에 끼어 있던 다른 클립만큼은 좁힌다
            return t - sum(min(max(t - o.start, 0), o.dur) for o in rest)
        edge = closed(hit.start if pt - hit.start < hit.end - pt else hit.end)
        starts, link, span = {}, {}, own(g1) - own(g0)
        for c in rest:
            s = closed(c.start)
            starts[c.id] = s + (span if s >= edge else 0)
            if c.link:
                link[c.link] = starts[c.id] - c.start
        for t, c in tl.clips():
            if c.id in ids or t.id == dst:
                continue
            if c.link in link:
                starts[c.id] = max(0, c.start + link[c.link])
        for _, _, c in items:
            starts[c.id] = max(0, edge + own(c.start) - own(g0))
        return _arrange(tl, starts, track_of, fixed=ids | {c.id for c in rest}), "order"
    # 놓은 자리 그대로: 앞 클립과 겹치면 그 끝에 붙인다
    if lone:
        a, b = lead.start + dt, lead.end + dt
        if len(items) == 1 and not _free(prim, a, b, ids):
            tl, tid = _audio_room(tl, a, b, first=(dst,), skip=ids)
            return _arrange(tl, {lead.id: a}, {lead.id: tid}, fixed=ids), "room"
    else:
        again = True
        while again:
            again = False
            for d, _, c in items:
                if tl.track(d).kind == "audio" and prim.kind != "audio":
                    continue
                for o in tl.track(d).clips:
                    if o.id not in ids and o.start < c.start + dt < o.end:
                        dt, again = o.end - c.start, True
    return _arrange(tl, {c.id: c.start + dt for _, _, c in items}, track_of, fixed=ids), "free"


def _duck_follow(old, new):
    """낮아지던 음악을 빈 트랙으로 옮기면 그 트랙도 낮출 트랙에 넣는다 (옮겼다고 낮추기가 풀리지 않게)."""
    low = duck.plan(old)[0]
    if not low:
        return new
    was = {c.id: tr.id for tr, c in old.clips()}
    add = {}
    for tr, c in new.clips():
        if c.id in low and was.get(c.id) != tr.id and len(tr.clips) == 1:
            add.setdefault(was[c.id], []).append(tr.id)
    if not add:
        return new

    def fix(c):
        f = duck.fx_of(c, "duck")
        more = [t for s in (f.p.get("to") or []) for t in add.get(s, [])] if f else []
        if not more:
            return c
        return replace(c, fx=tuple(replace(x, p={**x.p, "to": [*x.p["to"], *(t for t in more if t not in x.p["to"])]}) if x.id == f.id else x for x in c.fx))
    return replace(new, tracks=tuple(replace(t, clips=tuple(fix(c) for c in t.clips)) for t in new.tracks))


def drag_clips(tl, clip_ids, dt, to_track=None, linked=True, pt=None, shift=False, over=False):
    """끌어 옮긴 클립을 놓는다 (규칙은 위 설명). pt: 커서가 있는 시간."""
    new = _drag(tl, clip_ids, dt, to_track, linked, pt, shift, over)[0]
    return _duck_follow(tl, new) if to_track else new


def drag_preview(tl, **kw):
    """놓으면 어떻게 될지: {"how", "moves": {클립: [시작, 트랙]}, "lost": 풀리는 이음매 수, "room": 새로 생기는 트랙 수}. 아무것도 바꾸지 않는다."""
    info = {}
    new, how = _drag(tl, **kw, info=info)
    new = pack(new)
    old = {c.id: (c.start, tr.id) for tr, c in tl.clips()}
    keep = {s.id for s in new.seams}
    return {"how": how, "room": len(new.tracks) - len(tl.tracks), "end": new.end,
            "line": info if how == "order" else None, "fresh": [t.id for t in new.tracks if t.id not in {x.id for x in tl.tracks}],
            "moves": {c.id: [c.start, tr.id] for tr, c in new.clips() if old.get(c.id) != (c.start, tr.id)},
            "lost": sum(1 for s in tl.seams if s.id not in keep and s.kind != "xfade")}


# ── 클립 속성 ─────────────────────────────────────────────

def _map_clip(tl, clip_id, fn):
    tl.find(clip_id)
    return replace(tl, tracks=tuple(
        replace(tr, clips=tuple(fn(c) if c.id == clip_id else c for c in tr.clips)) for tr in tl.tracks))


def set_clip(tl, clip_id, **fields):
    """mute, data 같은 속성 바꾸기. 위치·길이는 trim/move로만 바꾼다."""
    if set(fields) - {"mute", "data", "link"}:
        raise EditError("이 동작으로 바꿀 수 없는 속성입니다")
    return _map_clip(tl, clip_id, lambda c: replace(c, **fields))


def set_fx(tl, clip_id, fx: Fx):
    """효과를 붙이거나(같은 id면) 바꾼다."""
    fx = fx if fx.id else replace(fx, id=new_id("f"))

    def fn(c):
        if any(x.id == fx.id for x in c.fx):
            return replace(c, fx=tuple(fx if x.id == fx.id else x for x in c.fx))
        return replace(c, fx=c.fx + (fx,))
    return _map_clip(tl, clip_id, fn)


def set_user_match(tl, clip_id, fx: Fx, drop=()):
    """우클릭 '색감만 맞추기': 효과를 붙이고, 같은 클립의 컷 연결 색 맞춤(drop의 id들)은 뗀다 — 색 맞춤이 겹치지 않게."""
    tl = _map_clip(tl, clip_id, lambda c: replace(c, fx=tuple(x for x in c.fx if x.id not in tuple(drop))))
    return set_fx(tl, clip_id, fx)


def set_outfit(tl, sets):
    """옷 색만 맞추기를 여러 클립에 한 번에 (되돌리기 한 번). sets: {클립 id: 효과의 p, 지우려면 None}."""
    for cid, p in sets.items():
        def fn(c, p=p):
            rest = tuple(x for x in c.fx if x.id != OUTFIT)
            return replace(c, fx=((Fx("outfit", OUTFIT, p=dict(p)),) if p else ()) + rest)
        tl = _map_clip(tl, cid, fn)
    return tl


PUNCH = "punch"                  # 펀치 인 효과의 id (클립에 하나)
PUNCH_MAX = 3.0


def punch_params(c, mode=None, z=None, z0=None, z1=None, x=None, y=None, ease=None, refit=False):
    """클립의 펀치 인 설정에 바꿀 것만 얹은 값 (nfcore/punch.py). mode: hold 고정 · in 당겨 들어가기 · out 물러나기."""
    old = next((f.p for f in c.fx if f.id == PUNCH and "z0" in f.p), None)
    p = dict(old or {"z0": 1.0, "z1": 1.0, "x": .5, "y": .5, "a": c.src_in, "b": c.src_in + c.dur, "ease": False})
    big = max(p["z0"], p["z1"])
    if mode is not None:
        big = float(z) if z is not None else big if big > 1.0001 else 1.2
        p["z0"], p["z1"] = {"hold": (big, big), "in": (1.0, big), "out": (big, 1.0)}[mode]
    elif z is not None:
        p["z0"] = p["z1"] = float(z)
    for k, v in (("z0", z0), ("z1", z1)):
        if v is not None:
            p[k] = float(v)
    for k, v in (("x", x), ("y", y)):
        if v is not None:
            p[k] = round(min(1.0, max(0.0, float(v))), 4)
    if ease is not None:
        p["ease"] = bool(ease)
    if mode is not None or refit or old is None:
        p["a"], p["b"] = c.src_in, c.src_in + c.dur                 # 움직임은 지금 클립 길이에 맞춘다
    for k in ("z0", "z1"):
        p[k] = round(min(PUNCH_MAX, max(1.0, p[k])), 4)
    return p


def set_punch(tl, clip_id, **kw):
    """펀치 인을 넣거나 바꾼다. 확대가 남지 않으면(처음·끝 모두 100%) 효과를 뗀다."""
    tr, c = tl.find(clip_id)
    if tr.kind != "video" or c.kind != "media":
        raise EditError("영상 클립에만 넣을 수 있습니다")
    p = punch_params(c, **kw)
    if p["z0"] <= 1.0001 and p["z1"] <= 1.0001:
        return del_fx(tl, clip_id, PUNCH)
    return set_fx(tl, clip_id, Fx("punch_in", PUNCH, p=p))


def cut_punch(tl, clip_id, t, z, x=.5, y=.5):
    """t에서 나누고(연결된 소리도 함께) 뒤 조각만 확대한다. 앞 조각에 걸린 확대가 있으면 그보다 z배 더."""
    from .punch import params, zoom_at
    tr, c = tl.find(clip_id)
    if not c.start < t < c.end:
        raise EditError("재생 위치를 이 클립 안에 두세요")
    now = zoom_at(params(c), c.src_in + t - c.start)[0]
    new = split(tl, t, clip_ids=[clip_id])
    right = next(q for q in new.track(tr.id).clips if q.start == t)
    return set_punch(new, right.id, mode="hold", z=now * z, x=x, y=y)


def del_fx(tl, clip_id, fx_id):
    return _map_clip(tl, clip_id, lambda c: replace(c, fx=tuple(x for x in c.fx if x.id != fx_id)))


def unlink(tl, clip_ids):
    ids = set(clip_ids)
    return replace(tl, tracks=tuple(
        replace(tr, clips=tuple(replace(c, link=None) if c.id in ids else c for c in tr.clips))
        for tr in tl.tracks))


def silence(tl, t0, t1, track_ids=None, kind="mute"):
    """소리 구간을 무음으로. 클립을 자르지 않고 '무음 구간'을 소재 시간으로 적어 둔다.
    kind="fill": 같은 자리를 '비슷한 배경 소리로 채우기' 구간으로 적는다 (NO BGM CAT 구간 채우기)."""
    if t1 <= t0:
        return tl
    ids = {tr.id for tr in _tracks(tl, track_ids, kinds=("audio",))}
    out = []
    for tr in tl.tracks:
        if tr.id not in ids:
            out.append(tr)
            continue
        clips = []
        for c in tr.clips:
            a, b = max(t0, c.start), min(t1, c.end)
            if a < b:
                rng = [a - c.start + c.src_in, b - c.start + c.src_in]
                old = next((x for x in c.fx if x.kind == kind), None)
                merged = _merge((old.p.get("ranges", []) if old else []) + [rng])
                fx = replace(old, p={"ranges": merged}) if old else Fx(kind, new_id("f"), p={"ranges": merged})
                c = replace(c, fx=tuple(x for x in c.fx if x.kind != kind) + (fx,))
            clips.append(c)
        out.append(replace(tr, clips=tuple(clips)))
    return replace(tl, tracks=tuple(out))


def _merge(ranges):
    out = []
    for a, b in sorted(map(list, ranges)):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


# ── 컷 연결 ────────────────────────────────────────────────

def set_seam(tl, left, right, kind="cut", pre=0, post=0, p=None, info=None, cands=(), pick=-1):
    """맞닿은 두 클립 사이의 처리를 정한다. kind='cut'이고 후보도 없으면 처리를 지운다."""
    (ta, a), (tb, b) = tl.find(left), tl.find(right)
    if ta.id != tb.id or a.end != b.start:
        raise EditError("맞닿은 클립이 아닙니다")
    if pre > a.dur or post > b.dur or pre < 0 or post < 0:
        raise EditError("컷 연결 처리 구간이 클립보다 깁니다")
    old = next((s for s in tl.seams if s.left == left and s.right == right), None)
    rest = tuple(s for s in tl.seams if s is not old)
    if kind == "cut" and not cands:
        return replace(tl, seams=rest)
    s = Seam(id=old.id if old else new_id("s"), left=left, right=right, kind=kind, pre=pre, post=post,
             p=p or {}, info=info if info is not None else (old.info if old else {}),
             cands=tuple(cands) or (old.cands if old else ()), pick=pick)
    return replace(tl, seams=rest + (s,))


AUDIO_FADE = 21_168_000   # 컷 연결 처리한 자리의 소리 겹쳐 잇기 길이 (0.03초, 0.1.13과 같음)
SEAM_GRADE = "seamgrade"  # 컷 연결 처리가 뒤 클립에 붙이는 색감 맞춤 효과의 id
SEAM_MATCH = "seammatch"  # 컷 체크리스트가 뒤 클립에 붙이는 색감·선명도 맞춤(영역별 방식) 효과의 id
USER_MATCH = "colormatch"  # 우클릭 '색감만 맞추기' 효과의 id
OUTFIT = "outfit"          # '옷 색만 맞추기' 효과의 id (늘 맨 앞: 원본 화면에서 옷을 찾아야 하므로)
SEAM_FIT = "seamfit"      # 컷 연결 처리가 뒤 클립에 붙이는 고정 보정(크기·위치) 효과의 id


def _own_ends(tl, clip, edge):
    """clip과 연결된 짝 중 같은 자리(edge='out'이면 끝, 'in'이면 시작)에 가장자리가 있는 것들."""
    at = clip.end if edge == "out" else clip.start
    ids = {clip.id}
    if clip.link:
        ids |= {c.id for _, c in tl.clips() if c.link == clip.link and (c.end if edge == "out" else c.start) == at}
    return ids


def seam_retrim(tl, left, right, a_end, b_start, media_dur=None):
    """맞닿은 두 클립의 컷 연결 자리를 다시 자른다: 앞 클립 끝을 소재 시간 a_end, 뒤 클립 시작을 b_start로.
    연결된 소리도 함께. 길이가 바뀐 만큼 모든 트랙(잠긴 트랙 제외)을 당기거나 민다 (Ctrl+Delete처럼)."""
    (ta, a), (tb, b) = tl.find(left), tl.find(right)
    if ta.id != tb.id or a.end != b.start:
        raise EditError("맞닿은 클립이 아닙니다")
    u = tl.frame
    if a_end % u or b_start % u:
        raise EditError("프레임 경계가 아닙니다")
    da = a_end - (a.src_in + a.dur)
    db = b.src_in - b_start
    if a.dur + da < u or b.dur + db < u:
        raise EditError("컷 연결 처리 뒤 클립이 너무 짧아집니다")
    if b_start < 0:
        raise EditError("뒤 영상 시작 전을 가리킵니다")
    if media_dur and a.media in media_dur and a_end > media_dur[a.media]:
        raise EditError("앞 영상 끝을 넘어갑니다")
    if not da and not db:
        return tl
    cut, D = a.end, da + db
    own_a, own_b = _own_ends(tl, a, "out"), _own_ends(tl, b, "in")
    own = own_a | own_b
    keep = {}
    for tr, c in tl.clips():
        if c.id in own:
            if tr.lock:
                raise EditError("잠긴 트랙입니다")
            keep[c.id] = (tr.id, c)
    rest = _set_tracks(tl, [replace(tr, clips=tuple(c for c in tr.clips if c.id not in own)) for tr in tl.tracks])
    # 이미지만 있는 트랙은 자막처럼 길이만 줄이거나 늘린다 (이미지를 두 조각으로 나누지 않게)
    soft = {tr.id for tr in _tracks(rest) if tr.kind == "text" or
            (tr.kind == "video" and tr.clips and all(c.src_in >= IMAGE_IN for c in tr.clips))}
    if D < 0:
        before = {c.id: (tr.id, c) for tr, c in rest.clips()}
        cut_ids = {tr.id for tr in _tracks(rest, kinds=("video", "audio"))} - soft
        lo = cut + min(da, 0)                # 실제로 잘려 나가는 시간 (뒤 클립이 짧아도 그다음 클립은 건드리지 않는다)
        rest = delete_range(rest, lo, lo - D, track_ids=cut_ids, ripple=True)
        rest = _shorten_text(rest, lo, lo - D, soft)
        rest = _join_audio(rest, before, lo, lo - D)
    elif D > 0:
        grow = {c.id for tr, c in rest.clips() if tr.id in soft and c.start < cut < c.end}
        rest = _shift_after(rest, cut, D)
        rest = _set_tracks(rest, [replace(tr, clips=tuple(replace(c, dur=c.dur + D) if c.id in grow else c
                                                          for c in tr.clips)) for tr in rest.tracks])
    add = {}
    for cid, (tid, c) in keep.items():
        if cid in own_a:
            c = replace(c, dur=c.dur + da)
        if cid in own_b:
            c = replace(c, start=cut + da, src_in=c.src_in - db, dur=c.dur + db)
        add.setdefault(tid, []).append(c)
    out = [replace(tr, clips=tuple(sorted(tr.clips + tuple(add.get(tr.id, ())), key=lambda c: c.start)))
           for tr in rest.tracks]
    # 잠시 빼 둔 클립에 걸린 컷 연결·전환은 되살린다 (다른 트랙에서 잘려 바뀐 것은 그대로)
    have = {x.id for x in rest.seams}
    back = tuple(x for x in tl.seams if x.id not in have and (x.left in own or x.right in own))
    return _no_overlap(_set_tracks(replace(rest, seams=rest.seams + back), out))


def trim_cut(tl, left, right, a_end=None, b_start=None, media_dur=None):
    """트림 화면: 앞 클립 끝·뒤 클립 시작을 소재 시간으로 다시 정한다 (갈 수 있는 데까지만, 뒤는 모두 함께 당기거나 민다).
    둘을 같은 길이만큼 반대로 바꾸면 컷 자리만 옮겨지고 전체 길이는 그대로다."""
    (_, a), (_, b) = tl.find(left), tl.find(right)
    u = tl.frame
    a0, b0 = a.src_in + a.dur, b.src_in
    top = (media_dur or {}).get(a.media, INF)
    a1 = a0 if a_end is None else max(a.src_in + u, min(int(a_end), top // u * u if top < INF else INF))
    b1 = b0 if b_start is None else max(0, min(int(b_start), b.src_in + b.dur - u))
    if a_end is not None and b_start is not None:             # 컷 자리만: 한쪽이 막히면 그만큼만
        d = min(abs(a1 - a0), abs(b1 - b0))
        a1, b1 = a0 + (d if a1 > a0 else -d), b0 + (d if b1 > b0 else -d)
    off = sound_offset(tl, left, right)
    if not off:
        return seam_retrim(tl, left, right, a1, b1, media_dur)
    # 소리가 컷을 넘어가 있으면: 잠시 컷에 맞춰 두고 다듬은 뒤 되돌린다 (이어 둔 소리 가운데가 잘리지 않게)
    tl = seam_retrim(sound_cut(tl, left, right, 0, media_dur), left, right, a1, b1, media_dur)
    return sound_cut(tl, left, right, off, media_dur)


# ── 소리 잇기: 소리가 바뀌는 자리를 화면이 바뀌는 자리와 다르게 (중간본 49) ─────

def sound_pair(tl, left, right):
    """두 영상 클립에 연결된 소리 클립 중 같은 트랙에서 맞닿은 짝 (소리가 컷을 넘어가 있어도 찾는다)."""
    _, a = tl.find(left)
    _, b = tl.find(right)
    if a is None or b is None or not a.link or not b.link or a.link == b.link:
        return None
    for tr in tl.tracks:
        if tr.kind == "audio":
            for x, y in zip(tr.clips, tr.clips[1:]):
                if x.link == a.link and y.link == b.link and x.end == y.start:
                    return tr, x, y
    return None


def sound_offset(tl, left, right):
    """소리가 바뀌는 자리 - 화면이 바뀌는 자리 (틱). +면 앞 소리가 뒤 컷까지, -면 뒤 소리가 먼저."""
    got = sound_pair(tl, left, right)
    return got[1].end - tl.find(left)[1].end if got else 0


def sound_room(tl, left, right, media_dur=None):
    """소리를 옮길 수 있는 끝 → (뒤 소리를 먼저 들려줄 수 있는 길이, 앞 소리를 더 이어 갈 수 있는 길이). 화면 컷 기준."""
    got = sound_pair(tl, left, right)
    if not got:
        return None
    u, (_, x, y) = tl.frame, got
    off = x.end - tl.find(left)[1].end
    tail = (media_dur or {}).get(x.media, x.src_in + x.dur) - (x.src_in + x.dur)
    late = off + max(0, min(tail // u * u, y.dur - u))
    early = -off + max(0, min(y.src_in, x.dur - u))
    return max(0, early), max(0, late)


def sound_cut(tl, left, right, off, media_dur=None):
    """소리가 바뀌는 자리를 화면 컷에서 off만큼 옮긴다 (+ 앞 소리를 더 이어 감 · - 뒤 소리를 먼저). 갈 수 있는 데까지만.
    화면과 다른 소리는 그대로다. 바뀌는 자리는 짧게 겹쳐 '틱' 소리가 나지 않게 한다 (정해 둔 겹쳐 잇기는 지킨다)."""
    got = sound_pair(tl, left, right)
    if not got:
        raise EditError("영상과 연결된 두 소리가 맞닿아 있지 않습니다")
    tr, x, y = got
    if tr.lock:
        raise EditError("잠긴 트랙입니다")
    early, late = sound_room(tl, left, right, media_dur)
    u = tl.frame
    d = max(-early, min(late, round(int(off) / u) * u)) - (x.end - tl.find(left)[1].end)
    if not d:
        return tl
    old = next((s for s in tl.seams if s.kind == "xfade" and s.left == x.id and s.right == y.id), None)
    new = {x.id: replace(x, dur=x.dur + d), y.id: replace(y, start=y.start + d, src_in=y.src_in + d, dur=y.dur - d)}
    tl = _set_tracks(tl, [replace(t, clips=tuple(new.get(c.id, c) for c in t.clips)) if t.id == tr.id else t for t in tl.tracks])
    if old and old.p.get("len"):
        return set_xfade(tl, x.id, y.id, old.p["len"], media_dur)
    x, y = new[x.id], new[y.id]
    tail = max(0, (media_dur or {}).get(x.media, 0) - (x.src_in + x.dur))
    pre, post = min(XFADE // 2, y.src_in, x.dur), min(XFADE // 2, tail, y.dur)
    keep = replace(tl, seams=tuple(s for s in tl.seams if not (s.kind == "xfade" and s.left == x.id and s.right == y.id)))
    return set_seam(keep, x.id, y.id, "xfade", pre=pre, post=post) if pre + post > 0 else keep


def sound_pull(tl, left, right, d, media_dur=None):
    """남은 소리가 없을 때: 화면을 줄여서 소리를 넘긴다. d>0 앞 화면을 d만큼 먼저 넘기고 앞 소리는 끝까지 ·
    d<0 뒤 화면을 그만큼 늦게 시작하고 뒤 소리는 처음부터. 전체 길이는 d만큼 짧아진다."""
    (_, a), (_, b) = tl.find(left), tl.find(right)
    off, u = sound_offset(tl, left, right), tl.frame
    n = min(abs(int(d)) // u * u, (a if d > 0 else b).dur - u)
    if n <= 0:
        return tl
    if d > 0:
        tl = trim_cut(tl, left, right, a_end=a.src_in + a.dur - n, media_dur=media_dur)
    else:
        tl = trim_cut(tl, left, right, b_start=b.src_in + n, media_dur=media_dur)
    return sound_cut(tl, left, right, off + (n if d > 0 else -n), media_dur)


def _audio_pair(tl, left, right):
    """컷 연결 양쪽 영상 클립에 연결된 소리 클립 중 같은 트랙에서 맞닿은 짝 (없으면 None)."""
    _, a = tl.find(left)
    _, b = tl.find(right)
    if not a.link or not b.link:
        return None
    for tr in tl.tracks:
        if tr.kind != "audio":
            continue
        for x, y in zip(tr.clips, tr.clips[1:]):
            if x.link == a.link and y.link == b.link and x.end == y.start == a.end:
                return x.id, y.id
    return None


def set_nfc_seam(tl, left, right, a_end, b_start, pre=0, post=0, p=None, info=None, cands=(), pick=-1,
                 grade=None, media_dur=None, fit=None, match=None):
    """컷 연결 처리(엔진)를 적용한다 — 되돌리기 한 번에 모두 풀린다.
    - 앞·뒤 클립을 고른 지점으로 다시 자르고 모든 트랙을 당기거나 민다
    - 컷 연결(kind='nfc')에 처리 구간(pre/post)과 설정(p)을 적는다. 'plain'(그냥 붙이기)도 고른 것으로 남긴다
    - 뒤 클립 전체 색감 맞춤 효과(grade: {'gk','base','b'})를 붙이거나 뗀다
    - 뒤 클립 전체 고정 보정(fit: seamfit.estimate 결과)을 붙이거나 뗀다 — 색감 맞춤보다 먼저 건다
    - 뒤 클립 색감·선명도 맞춤(match: color_match 효과의 p)을 붙이거나 뗀다
    - 색을 맞추면(grade·match) 그 클립의 우클릭 색감 맞춤은 뗀다 — 한 클립에 색 맞춤은 하나만 (나중 것이 대신함)
    - 연결된 소리는 컷 연결 자리에서 짧게 겹쳐 잇는다"""
    p = dict(p or {})
    tl = seam_retrim(tl, left, right, a_end, b_start, media_dur)
    _, b = tl.find(right)
    drop = (SEAM_GRADE, SEAM_FIT, SEAM_MATCH) + ((USER_MATCH,) if grade or match else ())
    fx = [x for x in b.fx if x.id not in drop]
    if fit:
        fx.append(Fx("fit", SEAM_FIT, p=dict(fit)))
    if grade:
        fx.append(Fx("grade", SEAM_GRADE, p=dict(grade)))
    if match:
        fx.append(Fx("color_match", SEAM_MATCH, p=dict(match)))
    tl = _map_clip(tl, right, lambda c: replace(c, fx=tuple(fx)))
    p.update(a_end=a_end, b_start=b_start)
    old = next((s for s in tl.seams if s.left == left and s.right == right), None)
    if old:
        tl = replace(tl, seams=tuple(s for s in tl.seams if s is not old))
    tl = set_seam(tl, left, right, "nfc", pre=pre, post=post, p=p, info=info or {}, cands=cands, pick=pick)
    ap = _audio_pair(tl, left, right)
    if ap:
        _, x = tl.find(ap[0])
        _, y = tl.find(ap[1])
        h = min(AUDIO_FADE // 2, x.dur, y.dur)
        if h > 0:
            tl = set_seam(tl, ap[0], ap[1], "xfade", pre=h, post=h)
    return tl


def clear_nfc_seam(tl, left, right, a_end, b_start, media_dur=None):
    """컷 연결 처리를 걷어 낸다: 앞·뒤 클립을 처리 전 자리로 다시 자르고, 뒤 클립의 색감 맞춤·고정 보정을 떼고,
    컷 연결 기록을 지운다 (컷 체크리스트에서 다시 고를 때). 소리 겹침(xfade)은 그대로."""
    tl = seam_retrim(tl, left, right, a_end, b_start, media_dur)
    _, b = tl.find(right)
    fx = tuple(x for x in b.fx if x.id not in (SEAM_GRADE, SEAM_FIT, SEAM_MATCH))
    if fx != b.fx:
        tl = _map_clip(tl, right, lambda c: replace(c, fx=fx))
    return replace(tl, seams=tuple(s for s in tl.seams if not (s.left == left and s.right == right and s.kind == "nfc")))


def unsilence(tl, t0, t1, track_ids=None, kind="mute"):
    """무음 풀기: 고른 구간의 무음 표시를 지운다 (일부만 고르면 그 부분만)."""
    if t1 <= t0:
        return tl
    ids = {tr.id for tr in _tracks(tl, track_ids, kinds=("audio",))}
    out, hit = [], False
    for tr in tl.tracks:
        if tr.id not in ids:
            out.append(tr)
            continue
        clips = []
        for c in tr.clips:
            old = next((x for x in c.fx if x.kind == kind), None)
            a, b = max(t0, c.start), min(t1, c.end)
            if old and a < b:
                s0, s1 = a - c.start + c.src_in, b - c.start + c.src_in
                rs = []
                for r0, r1 in old.p.get("ranges", []):
                    if r1 <= s0 or s1 <= r0:
                        rs.append([r0, r1])
                        continue
                    hit = True
                    if r0 < s0:
                        rs.append([r0, s0])
                    if s1 < r1:
                        rs.append([s1, r1])
                fx = tuple(x for x in c.fx if x.kind != kind)
                c = replace(c, fx=fx + ((replace(old, p={"ranges": rs}),) if rs else ()))
            clips.append(c)
        out.append(replace(tr, clips=tuple(clips)))
    return replace(tl, tracks=tuple(out)) if hit else tl


def muted(tl, t0, t1, track_ids=None):
    """고른 구간의 소리가 모두 무음 표시되어 있으면 True (소리가 있는 곳만 본다)."""
    any_audio = False
    for tr in _tracks(tl, track_ids, kinds=("audio",)):
        for c in tr.clips:
            a, b = max(t0, c.start), min(t1, c.end)
            if a >= b:
                continue
            any_audio = True
            s0, s1 = a - c.start + c.src_in, b - c.start + c.src_in
            old = next((x for x in c.fx if x.kind == "mute"), None)
            rs = _merge(old.p.get("ranges", [])) if old else []
            if not any(r0 <= s0 and s1 <= r1 for r0, r1 in rs):
                return False
    return any_audio


# ── 소리 조절: 음량 · 페이드 · 겹쳐 잇기 (소리 탭) ─────────────
GAIN_MIN, GAIN_MAX = -60.0, 12.0     # dB. GAIN_MIN 이하는 무음


def _split_fades(c, t):
    """나눌 때 페이드는 바깥쪽에만 남긴다 (앞 조각은 페이드 인, 뒤 조각은 페이드 아웃)."""
    f = next((x for x in c.fx if x.kind == "fade"), None)
    if not f:
        return c.fx, c.fx
    rest = tuple(x for x in c.fx if x.kind != "fade")
    fin, fout = int(f.p.get("fin", 0)), int(f.p.get("fout", 0))
    left = rest + ((replace(f, p={"fin": min(fin, t - c.start), "fout": 0}),) if fin else ())
    right = rest + ((replace(f, id=new_id("f"), p={"fin": 0, "fout": min(fout, c.end - t)}),) if fout else ())
    return left, right


def _points(pts):
    """음량 점들을 정리: 소재 시간 순서로, 같은 시간은 하나만."""
    out = {}
    for t, d in pts or ():
        out[int(t)] = round(max(GAIN_MIN, min(GAIN_MAX, float(d))), 2)
    return [[t, out[t]] for t in sorted(out)]


def set_audio(tl, clip_id, db=None, fin=None, fout=None, pts=None):
    """소리 클립의 음량(dB, 무음~+12)과 페이드 인·아웃 길이(틱). None 은 그대로. 0 dB·페이드 0 이면 효과를 뗀다.
    pts: 음량 점들 [[소재 시간, dB], …] — 점 사이는 선으로 잇는다. 점이 있으면 db 대신 점을 따른다. 빈 목록이면 점을 모두 지운다."""
    tr, c = tl.find(clip_id)
    if not tr or tr.kind != "audio" or c.kind != "media":
        raise EditError("소리 클립이 아닙니다")
    if tr.lock:
        raise EditError("잠긴 트랙입니다")
    fx = list(c.fx)
    if db is not None or pts is not None:
        old = next((x for x in fx if x.kind == "gain"), None)
        db = max(GAIN_MIN, min(GAIN_MAX, float(db if db is not None else old.p.get("db", 0.0) if old else 0.0)))
        new = _points(pts)                            # db만 주면 점은 지워지고 한 값으로
        fx = [x for x in fx if x.kind != "gain"]
        if new or abs(db) > 0.05:
            fx.append(Fx("gain", old.id if old else new_id("f"), p={"db": round(db, 2), **({"pts": new} if new else {})}))
    if fin is not None or fout is not None:
        old = next((x for x in fx if x.kind == "fade"), None)
        a = int(fin if fin is not None else (old.p.get("fin", 0) if old else 0))
        b = int(fout if fout is not None else (old.p.get("fout", 0) if old else 0))
        a, b = max(0, min(a, c.dur)), max(0, min(b, c.dur))
        if a + b > c.dur:                                  # 둘이 겹치면 방금 바꾼 쪽을 줄인다
            if fin is not None:
                a = c.dur - b
            else:
                b = c.dur - a
        fx = [x for x in fx if x.kind != "fade"]
        if a or b:
            fx.append(Fx("fade", old.id if old else new_id("f"), p={"fin": a, "fout": b}))
    return _map_clip(tl, clip_id, lambda x: replace(x, fx=tuple(fx)))


def set_duck(tl, clip_ids, p):
    """이 소리들이 날 때 다른 트랙의 배경음악을 낮춘다 (duck.py). p: {클립 id: 설정} 또는 None(빼기)."""
    _need(tl, clip_ids)
    for i in clip_ids:
        tr, c = tl.find(i)
        if tr.kind != "audio" or c.kind != "media":
            raise EditError("소리 클립이 아닙니다")
        if tr.lock:
            raise EditError("잠긴 트랙입니다")
        old = next((x for x in c.fx if x.kind == "duck"), None)
        fx = tuple(x for x in c.fx if x.kind != "duck")
        if p is not None:
            q = {**(old.p if old else {}), **p[i]}
            q["db"] = max(GAIN_MIN, min(-1.0, float(q.get("db", -12))))
            q["in"], q["out"] = (max(0, min(10 * _TPS, int(q.get(k, 0)))) for k in ("in", "out"))
            fx += (Fx("duck", old.id if old else new_id("f"), p=q),)
        tl = _map_clip(tl, i, lambda x, fx=fx: replace(x, fx=fx))
    return tl


def duck_skip(tl, clip_id, s0, s1, skip=True):
    """'여기는 낮추지 않기' (소재 시간 s0~s1의 소리에는 낮추지 않는다). skip=False면 다시 낮춘다."""
    _, c = tl.find(clip_id)
    f = next((x for x in c.fx if x.kind == "duck"), None)
    if not f:
        raise EditError("배경음악을 낮추는 소리가 아닙니다")
    rows = [r for r in f.p.get("skip") or [] if min(r[1], s1) <= max(r[0], s0)] + ([[int(s0), int(s1)]] if skip else [])
    return _map_clip(tl, clip_id, lambda x: replace(x, fx=tuple(replace(y, p={**y.p, "skip": sorted(rows)}) if y.id == f.id else y for y in x.fx)))


def set_noduck(tl, clip_id, on=True):
    """이 배경음악은 낮추지 않기."""
    tr, c = tl.find(clip_id)
    if tr.kind != "audio":
        raise EditError("소리 클립이 아닙니다")
    fx = tuple(x for x in c.fx if x.kind != "noduck") + ((Fx("noduck", new_id("f"), p={}),) if on else ())
    return _map_clip(tl, clip_id, lambda x: replace(x, fx=fx))


def shift_audio(tl, clip_ids, d):
    """고른 소리 클립들의 음량을 함께 d(dB)만큼 올리거나 내린다 (점이 있으면 점들도 함께, 서로의 차이는 그대로)."""
    _need(tl, clip_ids)
    for tr, c in list(tl.clips()):
        if c.id not in set(clip_ids) or tr.kind != "audio" or c.kind != "media":
            continue
        p = next((x.p for x in c.fx if x.kind == "gain"), {})
        up = lambda v: v if v <= GAIN_MIN else v + float(d)                       # noqa: E731  (무음은 무음 그대로)
        tl = set_audio(tl, c.id, db=up(p.get("db", 0.0)), pts=[[t, up(v)] for t, v in p["pts"]] if p.get("pts") else None)
    return tl


XFADE_LENS = (7_056_000, 70_560_000, 352_800_000, 705_600_000)   # 0.01 · 0.1 · 0.5 · 1초 (NO BGM CAT과 같음)


def set_xfade(tl, left, right, length, media_dur=None):
    """맞닿은 두 소리 클립을 length(틱)만큼 겹쳐 잇는다. 소재에 남는 부분(앞 클립 뒤·뒤 클립 앞)으로 겹치고,
    모자라면 그만큼 클립 안쪽에서 서서히 줄이고 키운다 (p.inner). length 0 이면 겹쳐 잇기를 지운다."""
    (ta, a), (tb, b) = tl.find(left), tl.find(right)
    if not ta or ta.kind != "audio" or ta.id != tb.id or a.end != b.start:
        raise EditError("맞닿은 소리 클립이 아닙니다")
    length = int(length)
    if length <= 0:
        return replace(tl, seams=tuple(x for x in tl.seams if not (x.left == left and x.right == right)))
    length = min(length, a.dur + b.dur)
    half = length // 2
    room_a = max(0, (media_dur or {}).get(a.media, a.src_in + a.dur) - (a.src_in + a.dur)) if media_dur else 0
    post = min(half, room_a, b.dur)
    pre = min(length - half, b.src_in, a.dur)
    inner = max(0, length - pre - post)
    return set_seam(tl, left, right, "xfade", pre=pre, post=post, p={"len": length, "inner": inner})


def fill_range(tl, t0, t1, track_ids=None):
    """고른 구간을 같은 소리의 비슷한 배경 소리로 채운다 (NO BGM CAT 구간 채우기). 무음 구간처럼 소재 시간으로 적는다."""
    return silence(tl, t0, t1, track_ids, kind="fill")


def unfill_range(tl, t0, t1, track_ids=None):
    return unsilence(tl, t0, t1, track_ids, kind="fill")


NOBGM_KEYS = ("strong", "voice", "denoise", "loud")


def set_nobgm(tl, clip_ids, p=None):
    """소리 클립들의 배경음악 없애기를 켜거나(p: strong·voice·denoise·loud) 끈다(p=None). 한 번에 되돌릴 수 있게 한 동작."""
    ids = set(clip_ids)
    if p is not None:
        p = {k: bool(p.get(k)) for k in NOBGM_KEYS}

    def fn(c):
        rest = tuple(x for x in c.fx if x.kind != "nobgm")
        if p is None:
            return replace(c, fx=rest)
        old = next((x for x in c.fx if x.kind == "nobgm"), None)
        return replace(c, fx=rest + (Fx("nobgm", old.id if old else new_id("f"), p=dict(p)),))
    out, hit = [], False
    for tr in tl.tracks:
        if tr.kind != "audio":
            out.append(tr)
            continue
        cl = []
        for c in tr.clips:
            if c.id in ids and c.kind == "media" and not tr.lock:
                c, hit = fn(c), True
            cl.append(c)
        out.append(replace(tr, clips=tuple(cl)))
    if not hit:
        raise EditError("배경음악을 없앨 소리 클립이 없습니다")
    return replace(tl, tracks=tuple(out))


def set_transition(tl, left="", right="", kind="tr_dissolve", pre=None, post=None):
    """장면 전환을 놓거나 바꾼다. 두 클립 사이면 left·right 모두, 클립 맨 앞이면 right만(페이드 인),
    맨 뒤면 left만(페이드 아웃). pre/post: 경계 앞뒤로 전환이 덮는 길이 (없으면 처음 길이 1초,
    같은 자리에 있던 전환을 바꾸는 것이면 그 길이를 그대로 쓴다). 그 자리에 있던 컷 연결 처리는 바뀐다."""
    if kind not in TRANSITIONS:
        raise EditError("모르는 전환입니다")
    if not left and not right:
        raise EditError("전환을 놓을 클립이 없습니다")
    a = tl.find(left) if left else None
    b = tl.find(right) if right else None
    if a and b and (a[0].id != b[0].id or a[1].end != b[1].start):
        raise EditError("맞닿은 두 클립 사이에 놓아 주세요")
    for tr in (a, b):
        if tr and tr[0].lock:
            raise EditError("잠긴 트랙입니다")
    if a and b is None and kind == "tr_dissolve":
        kind = "tr_black"                     # 이어질 장면이 없으면 검은 화면으로 사라지기
    if b and a is None and kind == "tr_dissolve":
        kind = "tr_black"
    f = tl.frame
    here = [x for x in tl.seams if (left and x.left == left) or (right and x.right == right)]
    old = next((x for x in here if x.kind in TRANSITIONS and x.left == left and x.right == right), None)
    if pre is None and post is None and old:
        pre, post = old.pre, old.post
    if pre is None or post is None:
        whole = round(_TPS / f) * f           # 1초
        half = (whole // 2) // f * f
        if a and b:
            pre, post = half, whole - half
        else:
            pre, post = (whole, 0) if a else (0, whole)
        pre = min(pre, a[1].dur) if a else 0
        post = min(post, b[1].dur) if b else 0
    pre, post = (pre // f) * f, (post // f) * f
    if (pre and not a) or (post and not b):
        raise EditError("클립이 없는 쪽으로는 늘일 수 없습니다")
    if pre < 0 or post < 0 or pre + post < f:
        raise EditError("전환은 한 프레임보다 길어야 합니다")
    if (a and pre > a[1].dur) or (b and post > b[1].dur):
        raise EditError("전환이 클립보다 길 수 없습니다")
    rest = tuple(x for x in tl.seams if x not in here)
    sid = old.id if old else (here[0].id if here else new_id("s"))
    return replace(tl, seams=rest + (Seam(id=sid, left=left, right=right, kind=kind, pre=pre, post=post),))


def remove_seam(tl, seam_id):
    keep = tuple(x for x in tl.seams if x.id != seam_id)
    if len(keep) == len(tl.seams):
        raise EditError("지울 전환을 찾을 수 없습니다")
    return replace(tl, seams=keep)


def _free(tr, t0, t1, skip=()):
    return not any(c.start < t1 and t0 < c.end for c in tr.clips if c.id not in skip)


def place_image(tl, media, at, track_id=None, xf=None, clip_id=None, data=None, dur=None, name="이미지"):
    """이미지를 영상 위에 놓는다. 영상·소리 트랙은 맨 아래에 붙어 있고, 이미지는 그 위로 쌓인다.
    track_id: 놓은 트랙. 위쪽(이미지) 트랙이면 거기서부터, 기본 영상·소리 트랙이면 소리 트랙 위부터
    그 시간이 빈 트랙을 찾고, 없으면 맨 위에 새 트랙을 만든다. track_id가 없으면(가운데 화면에 놓기) 소리 트랙 위부터."""
    src, dur = IMAGE_IN, dur or IMAGE_LEN
    f = tl.frame
    at = max(0, (int(at) + f // 2) // f * f)
    t0, t1 = at, at + dur
    tl = pin_base(tl)
    low = len(base_pair(tl))
    ids = [t.id for t in tl.tracks]
    start = max(low, ids.index(track_id)) if track_id in ids else low
    clip = Clip(id=clip_id or new_id("c"), start=at, dur=dur, media=media.id, src_in=src,
                data={**(data or {}), "xf": dict(xf or default_xf(media, tl.size))})
    for tr in tl.tracks[start:]:
        if tr.kind == "video" and not tr.lock and _free(tr, t0, t1):
            return place(tl, tr.id, clip)
    tid = new_id("t")
    tl = add_track(tl, "video", name=f"{name} {sum(t.kind == 'video' for t in tl.tracks)}", track_id=tid)
    return place(tl, tid, clip)


# ── 소리 쌓기 (중간본 61-1) ───────────────────────────────
# 기본 소리 트랙은 무비에 든 소리의 자리다. 따로 넣는 소리(배경음악·효과음)는 그 위에 층층이 쌓고, 무비는 밀지 않는다.

def _layers(tl):
    """소리를 쌓는 트랙들 (아래에서 위로): 기본 소리 트랙과 영상의 짝이 든 트랙은 뺀다."""
    pair, sync = base_pair(tl), _synced(tl)
    return [t for t in tl.tracks if t.kind == "audio" and t.id not in pair and not t.lock and not any(c.id in sync for c in t.clips)]


def sound_spot(tl, dur, at, track_id=None):
    """소리를 at에 놓으면 들어갈 트랙 id. ""이면 새 트랙. 화면의 미리보기와 실제로 놓는 일이 함께 쓴다.
    track_id: 놓은 트랙. 소리 트랙이고 그 시간이 비었으면 거기, 차 있으면 그 위의 빈 소리 트랙, 그다음 아래쪽.
    영상·이미지 트랙이면 쌓는 트랙의 맨 아래부터. "+"면 새 트랙."""
    if track_id == "+":
        return ""
    ids = [t.id for t in tl.tracks]
    here = ids.index(track_id) if track_id in ids else -1
    if here >= 0 and tl.tracks[here].kind == "audio" and not tl.tracks[here].lock and _free(tl.tracks[here], at, at + dur):
        return track_id
    rows = [t for t in _layers(tl) if not t.magnet]
    if here >= 0 and tl.tracks[here].kind == "audio":
        rows.sort(key=lambda t: ids.index(t.id) < here)              # 놓은 트랙의 위쪽 먼저
    return next((t.id for t in rows if _free(t, at, at + dur)), "")


def place_sound(tl, media, at=None, track_id=None, clip_id=None):
    """소리 파일을 놓은 시간 그대로 얹는다. 다른 클립은 하나도 움직이지 않는다.
    at이 없으면(불러오기) 쌓는 첫 트랙의 맨 뒤, 그런 트랙이 없으면 새 트랙의 맨 앞."""
    src, dur = media_span(media)
    f = tl.frame
    if at is None:
        row = next((t for t in _layers(tl) if not t.magnet), None)
        tid, at = (row.id, row.clips[-1].end if row.clips else 0) if row else ("", 0)
        at = -(-at // f) * f
    else:
        at = max(0, (int(at) + f // 2) // f * f)
        tid = sound_spot(tl, dur, at, track_id)
    if not tid:
        tid = new_id("t")
        tl = add_track(tl, "audio", track_id=tid)
    return place(tl, tid, Clip(id=clip_id or new_id("c"), start=at, dur=dur, media=media.id, src_in=src))


def insert_movie(tl, t, items):
    """무비를 t에 끼운다. 위에 쌓은 소리 가운데 t에 걸친 것(배경음악)은 갈라지지 않고 그대로 있고, 그 뒤에 시작하는 것은 무비와 함께 밀린다.
    뒤에 무비가 없으면(맨 뒤에 붙이기) 아무것도 밀지 않는다."""
    keep = {c.id for tr in _layers(tl) for c in tr.clips if c.start < t < c.end}
    keep |= {c.id for _, c in tl.clips() if gfx.of(c)}            # 여러 컷에 걸친 글자·이동 경로도 갈라지지 않는다 (중간본 62)
    cut = [c.id for tr, c in tl.clips() if c.start < t < c.end and not tr.lock and c.id not in keep]
    if cut:
        tl = split(tl, t, clip_ids=cut)
    if any(c.end > t for i in {tid for tid, _ in items} | set(base_pair(tl)) for c in tl.track(i).clips):
        tl = _shift_after(tl, t, max(c.dur for _, c in items))
    for tid, c in items:
        tl = place(tl, tid, replace(c, start=t))
    return tl


def set_xform(tl, clip_ids, xf):
    """이미지의 위치·크기 (캔버스 픽셀: x, y, w, h)."""
    xf = {k: round(float(xf[k])) for k in ("x", "y", "w", "h")}
    if xf["w"] < 1 or xf["h"] < 1:
        raise EditError("크기가 너무 작습니다")
    ids = set(clip_ids)
    if not ids:
        raise EditError("고른 클립이 없습니다")
    _need(tl, ids)
    tracks = [replace(t, clips=tuple(replace(c, data={**c.data, "xf": xf}) if c.id in ids else c for c in t.clips))
              for t in tl.tracks]
    return replace(tl, tracks=tuple(tracks))


def set_gfx(tl, clip_id, gfx_data, xf=None):
    """그래픽의 모양을 통째로 바꾼다 (화면이 고친 모양과 그 네모를 함께 보낸다)."""
    try:
        g = gfx.clean(gfx_data)
    except ValueError as e:
        raise EditError(str(e)) from None
    tr, c = tl.find(clip_id)
    if not gfx.of(c):
        raise EditError("그래픽 클립이 아닙니다")
    if tr.lock:
        raise EditError("잠긴 트랙입니다")
    data = {**c.data, "gfx": g}
    if xf:
        data["xf"] = {k: round(float(xf[k])) for k in ("x", "y", "w", "h")}
    return _set_tracks(tl, [replace(t, clips=tuple(replace(x, data=data) if x.id == clip_id else x for x in t.clips)) if t.id == tr.id else t for t in tl.tracks])


def set_ani(tl, clip_id, fx=None):
    """이미지 클립의 효과(나타날 때·떠 있는 동안·사라질 때)를 통째로 바꾼다. 비면 효과를 뺀다 (중간본 63)."""
    try:
        q = gfx.clean_ani(fx or {})
    except ValueError as e:
        raise EditError(str(e)) from None
    tr, c = tl.find(clip_id)
    if gfx.of(c) or tr.kind != "video":
        raise EditError("이미지 클립이 아닙니다")
    if tr.lock:
        raise EditError("잠긴 트랙입니다")
    data = {**{k: v for k, v in (c.data or {}).items() if k != "ani"}, **({"ani": q} if q else {})}
    return _set_tracks(tl, [replace(t, clips=tuple(replace(x, data=data) if x.id == clip_id else x for x in t.clips)) if t.id == tr.id else t for t in tl.tracks])


def set_markers(tl, markers):
    return replace(tl, markers=tuple(markers))


# 이름으로 부를 수 있는 동작들 (화면, 진단 제안, 단축키가 함께 쓴다)
OPS = {
    "add_track": add_track, "set_track": set_track, "remove_track": remove_track,
    "place": place, "append_media": append_media, "insert": insert,
    "split": split, "delete_range": delete_range, "delete_clips": delete_clips,
    "ripple_delete_clips": ripple_delete_clips,
    "trim": trim, "trim_cut": trim_cut, "sound_cut": sound_cut, "sound_pull": sound_pull, "move": move, "drop_clips": drop_clips, "drag_clips": drag_clips,
    "set_clip": set_clip, "set_fx": set_fx, "set_user_match": set_user_match, "set_outfit": set_outfit, "set_punch": set_punch, "cut_punch": cut_punch, "del_fx": del_fx, "unlink": unlink, "silence": silence,
    "set_seam": set_seam, "set_markers": set_markers,
    "set_transition": set_transition, "remove_seam": remove_seam,
    "move_track": move_track, "set_xform": set_xform, "set_gfx": set_gfx, "set_ani": set_ani,
    "set_nfc_seam": set_nfc_seam, "clear_nfc_seam": clear_nfc_seam, "unsilence": unsilence,
    "fill_range": fill_range, "unfill_range": unfill_range, "set_nobgm": set_nobgm,
    "set_duck": set_duck, "duck_skip": duck_skip, "set_noduck": set_noduck, "set_audio": set_audio, "shift_audio": shift_audio, "set_xfade": set_xfade,
}

# 되돌리기 목록에 보일 이름
LABELS = {
    "add_track": "트랙 추가", "set_track": "트랙 설정", "remove_track": "트랙 지우기", "place": "놓기", "append_media": "영상 추가",
    "insert": "끼워 넣기", "split": "자르기", "delete_range": "구간 지우기", "delete_clips": "지우기", "ripple_delete_clips": "지우고 당겨 붙이기",
    "trim": "다듬기", "trim_cut": "컷 다듬기", "sound_cut": "소리 잇기", "sound_pull": "소리 잇기", "move": "옮기기", "drop_clips": "옮기기", "drag_clips": "옮기기", "shift_audio": "음량", "set_clip": "클립 설정", "set_punch": "펀치 인", "cut_punch": "나누고 확대", "set_fx": "효과", "set_user_match": "색감만 맞추기", "set_outfit": "옷 색만 맞추기", "del_fx": "효과 지우기",
    "unlink": "연결 풀기", "silence": "무음으로", "set_seam": "컷 연결 처리", "set_markers": "표시",
    "set_transition": "전환", "remove_seam": "전환 지우기",
    "move_track": "트랙 순서 바꾸기", "set_xform": "이미지 크기·위치", "set_gfx": "그래픽 고치기", "set_ani": "이미지 효과",
    "set_nfc_seam": "컷 연결 정리", "clear_nfc_seam": "컷 연결 다시 고르기", "unsilence": "무음 풀기",
    "fill_range": "배경 소리로 채우기", "unfill_range": "채우기 풀기", "set_nobgm": "배경음악 없애기",
    "set_duck": "배경음악 낮추기", "duck_skip": "낮추지 않기", "set_noduck": "낮추지 않기", "set_audio": "소리 조절", "set_xfade": "소리 겹쳐 잇기",
}

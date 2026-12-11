"""다른 편집 프로그램이 읽는 편집 파일로 내보내기.

- FCP7 XML (.xml)  : 프리미어, 다빈치 리졸브가 모두 읽는다. 트랙·소리까지 담긴다.
- OTIO (.otio)     : 다빈치 리졸브 등이 읽는 공개 형식.
- EDL  (.edl)      : 가장 오래되고 단순한 형식. 영상 1트랙 + 소리 1트랙만.

담기는 것은 '어느 파일의 어디부터 어디까지를 어디에 놓았는가'다.
이음매 처리·색 맞춤·펀치 인 같은 NO FRAME CAT의 가공은 이 형식들로 표현할 수 없으므로,
부르는 쪽에서 가공된 클립을 '가공 결과 파일'로 바꿔 끼운 타임라인을 넘긴다 (swap 인자).
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import quote
from xml.sax.saxutils import escape

from .time import fps_ticks, tc


def _frames(t, fps):
    """틱 → 프레임 번호 (가장 가까운 프레임)."""
    u = fps_ticks(fps)
    return (t + u // 2) // u


def _url(path, localhost=False):
    p = path.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", p):
        p = "/" + p
    return ("file://localhost" if localhost else "file://") + quote(p, safe="/:")


def _base(path):
    """파일 이름만 (어느 운영체제에서 돌려도 \\ 와 / 를 모두 구분자로 본다)."""
    return re.split(r"[\\/]", path)[-1]


def _rate(fps):
    return round(fps[0] / fps[1]), fps[1] == 1001


def _swap(clip, media, swap):
    """(파일 경로, 소재 안 시작 위치, 소재 길이, 이름). swap이 가공 결과 파일을 주면 그것을 쓴다."""
    alt = swap(clip) if swap else None
    if alt:
        path, src_in, dur = alt
        return path, src_in, dur, _base(path)
    m = media[clip.media]
    return m.path, clip.src_in, m.dur, _base(m.path)


def _media_clips(track):
    return [c for c in track.clips if c.kind == "media"]


# ── FCP7 XML ──────────────────────────────────────────────

def to_fcp7xml(tl, media, name="NO FRAME CAT", swap=None):
    fps = tl.fps
    tb, ntsc = _rate(fps)
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{'TRUE' if ntsc else 'FALSE'}</ntsc></rate>"
    files, n = {}, [0]

    def file_el(path, mdur, kind, fname):
        if path in files:
            return f'<file id="{files[path]}"/>'
        fid = files[path] = f"file-{len(files) + 1}"
        v = (f"<video><samplecharacteristics><width>{tl.size[0]}</width><height>{tl.size[1]}</height>"
             f"</samplecharacteristics></video>") if kind == "video" else ""
        return (f'<file id="{fid}"><name>{escape(fname)}</name><pathurl>{escape(_url(path, True))}</pathurl>'
                f"{rate}<duration>{_frames(mdur, fps)}</duration><media>{v}"
                f"<audio><channelcount>2</channelcount></audio></media></file>")

    def clip_el(c, kind, channel=0):
        n[0] += 1
        path, src_in, mdur, fname = _swap(c, media, swap)
        a, b = _frames(c.start, fps), _frames(c.end, fps)
        i = _frames(src_in, fps)
        src = (f"<sourcetrack><mediatype>audio</mediatype><trackindex>{channel}</trackindex></sourcetrack>"
               if kind == "audio" else "")
        return (f'<clipitem id="clipitem-{n[0]}"><name>{escape(fname)}</name>'
                f"<enabled>{'FALSE' if c.mute else 'TRUE'}</enabled>"
                f"<duration>{_frames(mdur, fps)}</duration>{rate}"
                f"<start>{a}</start><end>{b}</end><in>{i}</in><out>{i + b - a}</out>"
                f"{file_el(path, mdur, kind, fname)}"
                f"{src}</clipitem>")

    vt = "".join("<track>" + "".join(clip_el(c, "video") for c in _media_clips(t)) + "</track>"
                 for t in tl.tracks if t.kind == "video")
    at = ""
    for t in tl.tracks:
        if t.kind != "audio":
            continue
        for ch in (1, 2):       # 스테레오는 왼쪽·오른쪽 두 트랙으로 적는다
            at += "<track>" + "".join(clip_el(c, "audio", ch) for c in _media_clips(t)) + "</track>"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5">'
        f'<sequence id="sequence-1"><name>{escape(name)}</name><duration>{_frames(tl.end, fps)}</duration>{rate}'
        f"<timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>"
        f"<media><video><format><samplecharacteristics>{rate}<width>{tl.size[0]}</width>"
        f"<height>{tl.size[1]}</height><pixelaspectratio>square</pixelaspectratio>"
        f"</samplecharacteristics></format>{vt}</video>"
        f"<audio><numOutputChannels>2</numOutputChannels><format><samplecharacteristics>"
        f"<depth>16</depth><samplerate>48000</samplerate></samplecharacteristics></format>{at}</audio>"
        "</media></sequence></xmeml>\n")


# ── OTIO ──────────────────────────────────────────────────

def to_otio(tl, media, name="NO FRAME CAT", swap=None):
    fps = tl.fps
    rate = fps[0] / fps[1]

    def rt(frames):
        return {"OTIO_SCHEMA": "RationalTime.1", "rate": rate, "value": float(frames)}

    def rng(start, dur):
        return {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(start), "duration": rt(dur)}

    tracks = []
    for t in tl.tracks:
        if t.kind not in ("video", "audio"):
            continue
        kids, pos = [], 0
        for c in _media_clips(t):
            a, b = _frames(c.start, fps), _frames(c.end, fps)
            if a > pos:
                kids.append({"OTIO_SCHEMA": "Gap.1", "name": "", "source_range": rng(0, a - pos)})
            path, src_in, mdur, fname = _swap(c, media, swap)
            kids.append({
                "OTIO_SCHEMA": "Clip.1", "name": fname, "enabled": not c.mute,
                "source_range": rng(_frames(src_in, fps), b - a),
                "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "target_url": _url(path),
                                    "available_range": rng(0, _frames(mdur, fps))},
                "metadata": {"nfc": {"clip": c.id}}})
            pos = b
        tracks.append({"OTIO_SCHEMA": "Track.1", "name": t.name, "kind": "Video" if t.kind == "video" else "Audio",
                       "children": kids, "enabled": not (t.mute or t.hide)})
    doc = {"OTIO_SCHEMA": "Timeline.1", "name": name, "global_start_time": rt(0),
           "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "tracks", "children": tracks}}
    return json.dumps(doc, ensure_ascii=False, indent=1)


# ── EDL (CMX3600) ─────────────────────────────────────────

def to_edl(tl, media, name="NO FRAME CAT", swap=None):
    fps = tl.fps
    lines = [f"TITLE: {name}", "FCM: NON-DROP FRAME", ""]
    events = []
    for kind, code in (("video", "V"), ("audio", "AA")):
        t = next((t for t in tl.tracks if t.kind == kind), None)
        for c in (_media_clips(t) if t else []):
            if not c.mute:
                events.append((c.start, code, c))
    for i, (_, code, c) in enumerate(sorted(events, key=lambda e: (e[0], e[1] != "V")), 1):
        path, src_in, _mdur, fname = _swap(c, media, swap)
        lines.append(f"{i:03d}  AX       {code:<5} C        "
                     f"{tc(src_in, fps)} {tc(src_in + c.dur, fps)} {tc(c.start, fps)} {tc(c.end, fps)}")
        lines.append(f"* FROM CLIP NAME: {fname}")
        lines.append(f"* SOURCE FILE: {path}")
    return "\n".join(lines) + "\n"


FORMATS = {
    "fcp7xml": (".xml", to_fcp7xml, "프리미어 · 다빈치 리졸브 (FCP7 XML)"),
    "otio": (".otio", to_otio, "다빈치 리졸브 등 (OTIO)"),
    "edl": (".edl", to_edl, "EDL (영상 1트랙 + 소리 1트랙)"),
}


def export(tl, media, path, fmt, name=None, swap=None):
    ext, fn, _ = FORMATS[fmt]
    if not path.lower().endswith(ext):
        path += ext
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(fn(tl, media, name or os.path.splitext(_base(path))[0], swap))
    return path

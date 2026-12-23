"""진단과 제안의 틀.

검사(check)는 문제를 찾아 Finding으로 돌려주고, 각 Finding에는 바로 적용할 수 있는
고침(Fix)이 붙는다. Fix는 보통의 편집 동작 묶음이라서 적용하면 되돌리기 한 단계가 된다.
프로그램은 제안만 하고, 적용·무시는 사용자가 정한다.

문제의 위치는 '어느 소재의 몇 초'로 기억한다. 그래서 사용자가 클립을 옮기거나 잘라도
제안이 그 장면을 따라가고, '무시'한 것은 다시 진단해도 무시된 채로 남는다.

화면을 읽어야 하는 검사(흰 프레임, 겹침, 색 차이, 소리 끊김 …)는 nfc 쪽에 두고
여기에는 등록만 한다. 이 파일은 무거운 것을 불러오지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import ops
from .resolve import cache_key


@dataclass(frozen=True)
class Fix:
    id: str
    label: str                   # 버튼 글자. 예: "이 프레임 빼기"
    steps: tuple = ()            # ((동작 이름, 인자), …)  인자 값 "$t0" "$t1" "$clip" "$track"은 적용할 때 채운다
    needs: str = ""              # "" 바로 됨 | "render" 가공 필요 | "generate" 생성 필요(비용 확인)
    note: str = ""


@dataclass(frozen=True)
class Finding:
    id: str
    check: str
    kind: str                    # flash, dark, ghost, color, drop, silence, loud, gap, sync …
    title: str                   # 한 줄 설명 (쉬운 말)
    on: str = "video"            # video | audio
    media: str | None = None     # 소재 기준 위치 (media, m0, m1)
    m0: int = 0
    m1: int = 0
    span: tuple | None = None    # 소재와 무관한 문제는 타임라인 기준 (t0, t1)
    level: int = 2               # 1 참고 | 2 권장 | 3 꼭 확인
    conf: float = 1.0            # 확신 정도. 낮으면 '확인 필요'로 보여 준다
    note: str = ""
    evidence: dict = field(default_factory=dict)
    fixes: tuple = ()


def fid(check, *parts):
    return cache_key("f", check, *parts)


def locate(tl, f: Finding):
    """지금 타임라인에서 이 문제가 보이는 자리들. 잘려 나갔으면 빈 목록."""
    if f.span:
        return [{"t0": f.span[0], "t1": f.span[1], "clip": "", "track": ""}]
    out = []
    for tr, c in tl.clips():
        if tr.kind != f.on or c.media != f.media:
            continue
        a, b = max(f.m0, c.src_in), min(f.m1, c.src_in + c.dur)
        if a < b:
            out.append({"t0": c.start + a - c.src_in, "t1": c.start + b - c.src_in, "clip": c.id, "track": tr.id})
    return out


def plan(tl, f: Finding, fix_id):
    """고침을 지금 타임라인에 맞는 편집 동작 목록으로 푼다. 뒤쪽 자리부터 (당겨 붙여도 앞이 안 밀리게)."""
    fix = next(x for x in f.fixes if x.id == fix_id)
    steps = []
    for at in sorted(locate(tl, f), key=lambda a: -a["t0"]):
        for op, kw in fix.steps:
            def fill(v):
                if isinstance(v, str) and v[:1] == "$":
                    return at[v[1:]]
                if isinstance(v, list):
                    return [fill(x) for x in v]
                return v
            steps.append((op, {k: fill(v) for k, v in kw.items()}))
        if f.span:
            break                                     # 타임라인 기준 문제는 한 번만
    return steps


def preview(tl, f: Finding, fix_id, media_dur=None):
    """고침을 적용해 본 타임라인 (기록은 남기지 않는다) — 비교 화면용."""
    for op, kw in plan(tl, f, fix_id):
        if op in ("trim", "set_xfade") and media_dur is not None:
            kw = dict(kw, media_dur=media_dur)
        tl = ops.OPS[op](tl, **kw)
    return tl


def apply(editor, f: Finding, fix_id):
    """고침 적용. 타임라인 변경과 '적용함' 표시가 되돌리기 한 단계로 묶인다."""
    fix = next(x for x in f.fixes if x.id == fix_id)
    tl = editor.timeline
    tl = preview(tl, f, fix_id, editor.media_dur())
    ops.check(tl, editor.media_dur())
    p = editor.project
    return editor.history.commit(replace(p, timeline=ops.pack(tl), diag={**p.diag, f.id: "applied"}), f"제안 적용: {fix.label}")


def ignore(editor, f: Finding):
    p = editor.project
    return editor.set_project("제안 무시", diag={**p.diag, f.id: "ignored"})


def open_findings(project, findings):
    """아직 처리하지 않았고 지금 타임라인에 보이는 것만, 시간 순으로."""
    out = []
    for f in findings:
        if project.diag.get(f.id, "open") == "open":
            at = locate(project.timeline, f)
            if at:
                out.append((min(a["t0"] for a in at), f))
    return [f for _, f in sorted(out, key=lambda x: x[0])]


# ── 검사 등록 ─────────────────────────────────────────────

CHECKS = {}


def check(name, level="fast", needs=()):
    """검사를 등록한다. level: fast(불러올 때 기본 진단) | deep(사용자가 따로 요청).
    needs: 화면·소리를 읽어야 하면 ("video",) ("audio",). 비어 있으면 타임라인만 본다."""
    def deco(fn):
        CHECKS[name] = {"fn": fn, "level": level, "needs": tuple(needs)}
        return fn
    return deco


def run(project, level="fast", probe=None, only=None, on_progress=None):
    """검사를 돌려 Finding 목록을 만든다. probe: 화면·소리 측정값을 주는 객체 (nfc가 제공)."""
    names = [n for n, c in CHECKS.items()
             if (only is None or n in only) and (c["level"] == "fast" or level == "deep")
             and (probe is not None or not c["needs"])]
    out = []
    for i, n in enumerate(names):
        out.extend(CHECKS[n]["fn"](project, probe))
        if on_progress:
            on_progress((i + 1) / len(names), n)
    return out


# ── 타임라인만 보고 아는 검사 ─────────────────────────────

@check("gap")
def _gaps(project, probe):
    """영상 사이의 짧은 빈자리 (1초 미만). 재생하면 검은 화면이 번쩍인다."""
    tl = project.timeline
    for tr in tl.tracks:
        if tr.kind != "video":
            continue
        for a, b in zip(tr.clips, tr.clips[1:]):
            gap = b.start - a.end
            if 0 < gap < tl.frame * round(tl.fps[0] / tl.fps[1]):
                yield Finding(
                    id=fid("gap", a.id, b.id), check="gap", kind="gap", span=(a.end, b.start),
                    title="영상 사이에 짧은 빈자리가 있습니다",
                    note=f"{gap // tl.frame}프레임 동안 검은 화면이 나옵니다.",
                    fixes=(Fix("close", "당겨 붙이기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),)),))


@check("sync")
def _sync(project, probe):
    """같은 영상의 화면과 소리가 서로 어긋나 있는 곳."""
    tl = project.timeline
    by_link = {}
    for tr, c in tl.clips():
        if c.link and c.kind == "media":
            by_link.setdefault((c.link, c.media), []).append((tr, c))
    for (link, media), items in by_link.items():
        vids = [c for tr, c in items if tr.kind == "video"]
        for tr, c in items:
            if tr.kind != "audio" or not vids:
                continue
            v = min(vids, key=lambda x: abs(x.start - c.start))
            off = (c.start - c.src_in) - (v.start - v.src_in)
            if off:
                yield Finding(
                    id=fid("sync", v.id, c.id, off), check="sync", kind="sync", on="audio", span=(c.start, c.end),
                    title="화면과 소리가 어긋나 있습니다", level=3,
                    note=f"소리가 {abs(off) / tl.frame:.1f}프레임 {'늦습니다' if off > 0 else '빠릅니다'}.",
                    fixes=(Fix("resync", "소리를 화면에 맞추기",
                               (("move", {"clip_ids": [c.id], "dt": -off, "linked": False}),)),))

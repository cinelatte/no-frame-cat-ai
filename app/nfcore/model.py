"""편집 데이터 구조.

전부 '바꿀 수 없는 값'이다. 편집은 원래 것을 고치지 않고 새 것을 만들어 돌려준다.
그래서 되돌리기는 이전 값을 다시 꺼내기만 하면 되고, 어긋날 일이 없다.
(dict 필드도 고치지 말고 새 dict로 바꿔 끼운다.)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, fields, replace, asdict

from .time import fps_ticks


def new_id(prefix="x"):
    return prefix + uuid.uuid4().hex[:10]


def _known(cls, d):
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in d.items() if k in names}


@dataclass(frozen=True)
class Fx:
    """클립에 붙는 효과. 시간 값(키프레임 등)은 소재 시간 기준이라 잘라도 어긋나지 않는다.

    kind 예: color_match, punch_in, gain, fade, mute(구간 무음), speed
    """
    kind: str
    id: str = ""
    on: bool = True
    p: dict = field(default_factory=dict)

    @classmethod
    def load(cls, d):
        return cls(**_known(cls, d))


@dataclass(frozen=True)
class Clip:
    id: str
    start: int                    # 타임라인 위치 (틱)
    dur: int                      # 길이 (틱)
    media: str | None = None      # 소재 id. 글자 클립은 None
    src_in: int = 0               # 소재에서 시작하는 위치 (규격 변환 뒤의 소재 시간)
    kind: str = "media"           # media | text(2차) | gen(생성 대기 자리)
    link: str | None = None       # 같은 값끼리 함께 움직인다 (영상과 그 소리)
    mute: bool = False
    fx: tuple = ()
    data: dict = field(default_factory=dict)   # 글자 내용·스타일 등

    @property
    def end(self):
        return self.start + self.dur

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        d["fx"] = tuple(Fx.load(x) for x in d.get("fx", ()))
        return cls(**d)


@dataclass(frozen=True)
class Track:
    id: str
    kind: str                     # video | audio | text
    name: str = ""
    clips: tuple = ()             # 시작 순서, 서로 겹치지 않음
    mute: bool = False
    lock: bool = False
    hide: bool = False
    magnet: bool = False          # 자석: 켜면 이 트랙은 빈틈 없이 붙어 있고, 옮기면 순서만 바뀐다

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        d["clips"] = tuple(Clip.load(x) for x in d.get("clips", ()))
        return cls(**d)


@dataclass(frozen=True)
class Seam:
    """맞닿은 두 클립 사이의 이음매 처리. 그냥 컷이면 Seam이 없다.

    pre/post: 컷 지점 앞뒤로 가공 결과가 덮는 길이. 타임라인 길이는 바꾸지 않는다.
    (길이가 늘어나는 연결 영상은 Seam이 아니라 사이에 끼우는 클립이다.)
    """
    id: str
    left: str
    right: str
    kind: str = "cut"             # cut | dissolve | morph | xfade(소리 겹쳐 잇기)
    pre: int = 0
    post: int = 0
    p: dict = field(default_factory=dict)      # 처리 옵션
    info: dict = field(default_factory=dict)   # 분석 결과 (ghost_px 등)
    cands: tuple = ()                          # 비교할 후보들
    pick: int = -1

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        d["cands"] = tuple(d.get("cands", ()))
        return cls(**d)


@dataclass(frozen=True)
class Timeline:
    fps: tuple = (24, 1)
    size: tuple = (1920, 1080)
    tracks: tuple = ()            # 아래 → 위 순서. 위 영상 트랙이 아래를 가린다
    seams: tuple = ()
    markers: tuple = ()

    @property
    def frame(self):
        return fps_ticks(self.fps)

    @property
    def end(self):
        return max((t.clips[-1].end for t in self.tracks if t.clips), default=0)

    def track(self, tid):
        for t in self.tracks:
            if t.id == tid:
                return t
        raise KeyError(tid)

    def clips(self):
        for t in self.tracks:
            for c in t.clips:
                yield t, c

    def find(self, cid):
        for t, c in self.clips():
            if c.id == cid:
                return t, c
        raise KeyError(cid)

    def first(self, kind):
        for t in self.tracks:
            if t.kind == kind:
                return t
        raise KeyError(kind)

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        d["fps"] = tuple(d.get("fps", (24, 1)))
        d["size"] = tuple(d.get("size", (1920, 1080)))
        d["tracks"] = tuple(Track.load(x) for x in d.get("tracks", ()))
        d["seams"] = tuple(Seam.load(x) for x in d.get("seams", ()))
        d["markers"] = tuple(d.get("markers", ()))
        return cls(**d)


@dataclass(frozen=True)
class Media:
    """불러온 소재 하나."""
    id: str
    path: str
    kind: str = "video"           # video | audio | image
    dur: int = 0                  # 규격 변환 뒤 길이 (틱)
    fps: tuple | None = None      # 원본의 초당 프레임 수
    size: tuple | None = None
    audio: bool = False
    sig: str = ""                 # 파일 지문 (크기·수정 시각·일부 내용). 캐시 열쇠에 쓴다
    prompt: str = ""              # 이 영상을 만들 때 쓴 프롬프트 (연결 영상 프롬프트에 사용)
    conform: dict = field(default_factory=dict)   # 프레임 정리 계획 (cadence)
    stems: dict = field(default_factory=dict)     # 분리한 소리 파일 (목소리·효과음·음악)
    origin: dict = field(default_factory=dict)    # 어디서 왔는지 (생성 작업 번호 등)

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        for k in ("fps", "size"):
            if d.get(k) is not None:
                d[k] = tuple(d[k])
        return cls(**d)


@dataclass(frozen=True)
class Project:
    id: str = ""
    name: str = ""
    media: tuple = ()
    timeline: Timeline = field(default_factory=Timeline)
    diag: dict = field(default_factory=dict)      # 진단 항목 id → open | applied | ignored
    notes: dict = field(default_factory=dict)

    def media_by_id(self):
        return {m.id: m for m in self.media}

    @classmethod
    def load(cls, d):
        d = _known(cls, d)
        d["media"] = tuple(Media.load(x) for x in d.get("media", ()))
        d["timeline"] = Timeline.load(d.get("timeline", {}))
        return cls(**d)


def to_dict(obj):
    return asdict(obj)


def new_timeline(fps=(24, 1), size=(1920, 1080)):
    return Timeline(fps=tuple(fps), size=tuple(size), tracks=(
        Track(id="v1", kind="video", name="영상 1"),
        Track(id="a1", kind="audio", name="소리 1"),
    ))


def new_project(name="", fps=(24, 1), size=(1920, 1080)):
    return Project(id=new_id("p"), name=name, timeline=new_timeline(fps, size))


__all__ = ["Fx", "Clip", "Track", "Seam", "Timeline", "Media", "Project",
           "new_id", "new_timeline", "new_project", "to_dict", "replace"]

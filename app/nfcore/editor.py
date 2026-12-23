"""화면이 쓰는 입구. 프로젝트 하나 + 되돌리기 기록.

화면은 여기의 do / undo / redo / view 만 부른다. 모든 편집이 한 길로만 지나가므로
'되돌리기에 안 잡히는 변경'이 생길 수 없다.
"""
from __future__ import annotations

from dataclasses import replace

from . import ops, project as projfile
from .history import History
from .model import Project, to_dict


class Editor:
    def __init__(self, project: Project, strict=True):
        self.history = History(project)
        self.strict = strict          # 편집할 때마다 규칙 검사 (가벼워서 항상 켜 둔다)
        self.path = None

    @property
    def project(self) -> Project:
        return self.history.state

    @property
    def timeline(self):
        return self.project.timeline

    def media_dur(self):
        return {m.id: m.dur for m in self.project.media}

    def do(self, op, label=None, merge=None, **kw):
        """이름으로 편집 동작을 실행하고 기록한다. 실패하면 아무것도 바뀌지 않는다."""
        tl = ops.pack(ops.OPS[op](self.timeline, **kw))          # 자석 트랙은 편집할 때마다 빈틈을 닫는다
        if tl == self.timeline:                 # 아무것도 바뀌지 않았으면 되돌리기 목록에 남기지 않는다
            return self.history.rev
        if self.strict:
            ops.check(tl, self.media_dur())
        return self.history.commit(replace(self.project, timeline=tl), label or ops.LABELS.get(op, op), merge)

    def batch(self, steps, label):
        """여러 동작을 되돌리기 한 단계로. steps: [(동작 이름, 인자 dict), …]"""
        tl = self.timeline
        for op, kw in steps:
            tl = ops.OPS[op](tl, **kw)
        tl = ops.pack(tl)
        if tl == self.timeline:
            return self.history.rev
        if self.strict:
            ops.check(tl, self.media_dur())
        return self.history.commit(replace(self.project, timeline=tl), label)

    def set_project(self, label, **fields):
        """소재 목록·진단 상태처럼 타임라인 밖의 것을 바꾼다 (이것도 되돌릴 수 있다)."""
        if fields.get("timeline") is not None:
            fields["timeline"] = ops.pack(fields["timeline"])
        return self.history.commit(replace(self.project, **fields), label)

    def add_media(self, media, to_timeline=True):
        p = replace(self.project, media=self.project.media + (media,))
        if to_timeline:
            p = replace(p, timeline=ops.pack(ops.append_media(p.timeline, media)))
        return self.history.commit(p, "영상 추가")

    def undo(self):
        return self.history.undo()

    def redo(self):
        return self.history.redo()

    def view(self):
        """화면에 넘길 현재 상태."""
        h = self.history
        return {"rev": h.rev, "dirty": h.dirty, "undo": h.undo_label, "redo": h.redo_label,
                "project": to_dict(self.project)}

    def save(self, path=None):
        self.path = path or self.path
        projfile.save(self.project, self.path)
        self.history.mark_saved()

    @classmethod
    def open(cls, path):
        ed = cls(projfile.load(path))
        ed.path = path
        return ed

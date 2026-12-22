"""되돌리기 · 다시 하기.

상태(프로젝트 전체)가 바꿀 수 없는 값이라, 이전 상태를 그대로 쌓아 두기만 한다.
바뀌지 않은 부분은 서로 같은 것을 가리키므로 메모리를 거의 쓰지 않는다.
"""
from __future__ import annotations


class History:
    def __init__(self, state, limit=300):
        self.state = state
        self.rev = 0                # 바뀔 때마다 1씩 오른다. 화면이 '내가 본 것이 최신인가' 확인하는 데 쓴다
        self.saved_rev = 0
        self._past, self._future = [], []
        self._limit = limit
        self._merge = None

    def commit(self, state, label, merge=None):
        """새 상태를 기록한다. merge가 직전과 같으면 한 단계로 합친다 (끌기 도중의 잔걸음)."""
        if state is self.state:
            return self.rev
        if not (merge is not None and merge == self._merge and self._past):
            self._past.append((self.state, label))
            del self._past[:-self._limit]
        self._merge = merge
        self._future.clear()
        self.state = state
        self.rev += 1
        return self.rev

    def patch(self, fn):
        """편집이 아닌 덧붙임(소재 설명 등)을 지금과 되돌리기 목록의 모든 상태에 똑같이. 단계가 늘지 않고 저장 표시도 그대로."""
        self.state = fn(self.state)
        self._past = [(fn(s), l) for s, l in self._past]
        self._future = [(fn(s), l) for s, l in self._future]

    def undo(self):
        if not self._past:
            return None
        before, label = self._past.pop()
        self._future.append((self.state, label))
        self.state, self._merge = before, None
        self.rev += 1
        return label

    def redo(self):
        if not self._future:
            return None
        after, label = self._future.pop()
        self._past.append((self.state, label))
        self.state, self._merge = after, None
        self.rev += 1
        return label

    @property
    def undo_label(self):
        return self._past[-1][1] if self._past else None

    @property
    def redo_label(self):
        return self._future[-1][1] if self._future else None

    @property
    def dirty(self):
        return self.rev != self.saved_rev

    def mark_saved(self):
        self.saved_rev = self.rev

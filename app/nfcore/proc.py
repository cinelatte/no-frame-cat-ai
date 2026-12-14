"""뒤에서 도는 계산은 편집 화면에 양보하게 (윈도우).

- 작업 일꾼 스레드는 우선순위를 '보통 아래'로 낮춘다.
- 그 스레드에서 띄우는 ffmpeg·RIFE 같은 프로그램도 '보통 아래'로 띄운다.
  (편집 화면이 부른 일 — 불러오기 검사·미리 보기 등 — 은 그대로 보통 우선순위)
"""
from __future__ import annotations

import os
import sys
import threading
from collections.abc import Mapping

NO_WINDOW = 0x08000000
BELOW_NORMAL = 0x00004000
_local = threading.local()


def mark_background():
    """지금 스레드를 뒤 작업으로 표시하고 우선순위를 낮춘다."""
    _local.bg = True
    if sys.platform == "win32":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetThreadPriority(k.GetCurrentThread(), -1)        # THREAD_PRIORITY_BELOW_NORMAL
        except Exception:      # noqa: BLE001
            pass


def is_background():
    return bool(getattr(_local, "bg", False))


def flags():
    """subprocess의 creationflags (윈도우가 아니면 0)."""
    if os.name != "nt":
        return 0
    return NO_WINDOW | (BELOW_NORMAL if is_background() else 0)


class _Kw(Mapping):
    """**NOWIN 처럼 펼쳐 쓰는 자리에서 그때그때 맞는 값을 준다."""

    def _d(self):
        return {"creationflags": flags()} if os.name == "nt" else {}

    def __getitem__(self, k):
        return self._d()[k]

    def __iter__(self):
        return iter(self._d())

    def __len__(self):
        return len(self._d())


KW = _Kw()

"""준비물 화질: 재생용(빠르게, 1080까지) · 내보내기용(원본 크기, 좋은 화질).

내보내기는 재생용 준비물(컷 연결 처리·전환·이미지 겹치기·색감 맞춤·프레임 정리 사본)을 쓰지 않고, 같은 재료로
내보내기 화질로 다시 만든다. 만드는 함수들은 이 모듈에 물어 인코더 설정과 크기 상한을 정한다 (스레드마다).
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

_local = threading.local()
EXPORT_CRF = "12"            # 중간 준비물: 최종 인코딩(CRF 16) 전에 손실이 거의 없게
EXPORT_PRESET = "medium"


def exporting():
    return bool(getattr(_local, "export", False))


@contextmanager
def export_mode():
    old = exporting()
    _local.export = True
    try:
        yield
    finally:
        _local.export = old


def enc(preset, crf):
    """['-preset', …, '-crf', …] — 내보내기 중이면 내보내기 화질."""
    if exporting():
        return ["-preset", EXPORT_PRESET, "-crf", EXPORT_CRF]
    return ["-preset", preset, "-crf", str(crf)]


def max_h(default=1080):
    return 100000 if exporting() else default

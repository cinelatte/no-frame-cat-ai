"""시간 단위.

모든 위치와 길이는 정수 '틱'으로 다룬다. 1초 = 705,600,000틱.
24·25·30·60fps, 23.976·29.97fps, 44.1·48kHz가 모두 정수로 떨어져서
아무리 잘라도 오차가 쌓이지 않는다. fps는 (분자, 분모) 쌍으로 쓴다. 예: (24, 1)
"""
from __future__ import annotations

TPS = 705_600_000


def fps_ticks(fps):
    """한 프레임의 틱 수."""
    num, den = fps
    q, r = divmod(TPS * den, num)
    if r:
        raise ValueError(f"지원하지 않는 초당 프레임 수: {num}/{den}")
    return q


def f2t(frames, fps):
    return frames * fps_ticks(fps)


def t2f(t, fps):
    """t가 속한 프레임 번호 (내림)."""
    return t // fps_ticks(fps)


def snap(t, fps, how="round"):
    """프레임 경계에 맞춘다. how: round | floor | ceil"""
    u = fps_ticks(fps)
    if how == "floor":
        return t // u * u
    if how == "ceil":
        return -(-t // u) * u
    return (t + u // 2) // u * u


def secs(t):
    return t / TPS


def from_secs(s, fps=None):
    t = round(s * TPS)
    return snap(t, fps) if fps else t


def _base(fps):
    """타임코드에 쓰는 초당 프레임 수 (23.976 → 24)."""
    return round(fps[0] / fps[1])


def tc(t, fps):
    """틱 → 'HH:MM:SS:FF'"""
    n = t2f(max(t, 0), fps)
    b = _base(fps)
    ff, s = n % b, n // b
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{ff:02d}"


def parse_tc(text, fps):
    """사용자가 친 시간을 틱으로.

    '1:02:10' (분:초:프레임), '83.5' 또는 '83.5s' (초),
    '120' (프리미어처럼 뒤에서부터 두 자리씩: 1초 20프레임)
    """
    s = text.strip().lower()
    if not s:
        raise ValueError("빈 값")
    b = _base(fps)
    if s.endswith("s") or "." in s:
        return from_secs(float(s.rstrip("s")), fps)
    if ":" in s or ";" in s:
        parts = [int(p or 0) for p in s.replace(";", ":").split(":")]
    else:
        if not s.isdigit():
            raise ValueError(f"시간으로 읽을 수 없음: {text}")
        parts = [int(s[max(i - 2, 0):i]) for i in range(len(s), 0, -2)][::-1]
    if len(parts) > 4:
        raise ValueError(f"시간으로 읽을 수 없음: {text}")
    parts = [0] * (4 - len(parts)) + parts
    h, m, sec, ff = parts
    return f2t(((h * 60 + m) * 60 + sec) * b + ff, fps)

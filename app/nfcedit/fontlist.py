"""이 컴퓨터에 깔린 글꼴 이름들 (그래픽의 글꼴 고르기)."""
from __future__ import annotations

import subprocess
import sys

_got = None


def _windows():
    import ctypes
    from ctypes import wintypes as w

    class LOGFONT(ctypes.Structure):
        _fields_ = [(n, w.LONG) for n in ("h", "wd", "esc", "ori", "weight")] + \
                   [(n, w.BYTE) for n in ("italic", "under", "strike", "charset", "out", "clip", "quality", "pitch")] + [("face", w.WCHAR * 32)]
    names = set()
    PROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.POINTER(LOGFONT), ctypes.c_void_p, w.DWORD, w.LPARAM)

    def each(lf, _tm, kind, _):
        if kind & 4 or kind == 0:                     # TrueType·OpenType (옛 점 글꼴 1은 뺀다)
            names.add(lf.contents.face)
        return 1
    g, u = ctypes.windll.gdi32, ctypes.windll.user32
    u.GetDC.restype, u.GetDC.argtypes = w.HDC, [w.HWND]
    u.ReleaseDC.argtypes = [w.HWND, w.HDC]
    g.EnumFontFamiliesExW.argtypes = [w.HDC, ctypes.POINTER(LOGFONT), PROC, w.LPARAM, w.DWORD]
    dc = u.GetDC(None)
    try:
        lf = LOGFONT()
        lf.charset = 1                                # 모든 글자 묶음
        g.EnumFontFamiliesExW(dc, ctypes.byref(lf), PROC(each), 0, 0)
    finally:
        u.ReleaseDC(None, dc)
    return names


def _unix():
    r = subprocess.run(["fc-list", ":", "family"], capture_output=True, timeout=20)
    return {x.split(",")[-1].strip() for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()}


def families():
    """한글 이름이 앞, 그다음 영어 이름 (가나다·알파벳 순). 찾지 못하면 빈 목록."""
    global _got
    if _got is None:
        try:
            names = _windows() if sys.platform == "win32" else _unix()
        except Exception:      # noqa: BLE001  글꼴 목록이 없어도 기본 글꼴은 쓸 수 있다
            names = set()
        ok = [n for n in names if n and not n.startswith("@")]
        _got = sorted(ok, key=lambda n: (not any("가" <= ch <= "힣" for ch in n), n.lower()))
    return _got

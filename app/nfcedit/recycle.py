"""파일과 폴더를 휴지통으로 (중간본 54). 되살릴 수 없게 지우는 길은 두지 않는다 — 휴지통에 넣지 못하면 그대로 둔다."""
from __future__ import annotations

import os
import shutil
import sys


def _windows(paths):
    """Windows 탐색기와 같은 방법(SHFileOperationW)으로 휴지통에. 휴지통이 없는 드라이브면 Windows가 먼저 물어본다."""
    import ctypes
    from ctypes import wintypes as w

    class Op(ctypes.Structure):
        _fields_ = [("hwnd", w.HWND), ("wFunc", w.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", w.BOOL), ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_void_p)]
    buf = ctypes.create_unicode_buffer(joined(paths))
    # FO_DELETE=3 · ALLOWUNDO 0x40 · NOCONFIRMATION 0x10 · SILENT 0x4 · NOERRORUI 0x400 · WANTNUKEWARNING 0x4000
    op = Op(None, 3, ctypes.cast(buf, ctypes.c_void_p), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, 0, None, None)
    fn = ctypes.windll.shell32.SHFileOperationW
    fn.argtypes, fn.restype = [ctypes.POINTER(Op)], ctypes.c_int
    return fn(ctypes.byref(op)) == 0 and not op.fAnyOperationsAborted


def joined(paths):
    """경로들을 '\\0'으로 잇고 맨 끝에 하나 더 (버퍼가 붙이는 것까지 '\\0' 두 개로 끝난다)."""
    return "".join(os.path.normpath(os.path.abspath(p)) + "\0" for p in paths)


def _move(paths, bin_dir):
    os.makedirs(bin_dir, exist_ok=True)
    for p in paths:
        base, ext = os.path.splitext(os.path.basename(p.rstrip("/")))
        to, n = os.path.join(bin_dir, base + ext), 2
        while os.path.exists(to):
            to, n = os.path.join(bin_dir, f"{base} {n}{ext}"), n + 1
        shutil.move(p, to)
    return True


def trash(paths, fallback=""):
    """휴지통으로 보낸다 → 됐는지. fallback: 휴지통이 없는 곳(시험하는 리눅스)에서 옮겨 둘 폴더."""
    paths = [p for p in paths if os.path.exists(p)]
    if not paths:
        return True
    try:
        if os.name == "nt":
            ok = _windows(paths)
        elif sys.platform == "darwin":
            ok = _move(paths, os.path.expanduser("~/.Trash"))
        else:
            ok = bool(fallback) and _move(paths, fallback)
        return bool(ok) and not any(os.path.exists(p) for p in paths)
    except OSError:
        return False

"""재생 엔진(libmpv, LGPL 판) 준비. 처음 실행할 때 한 번 내려받는다 (설치 프로그램에 넣기 전까지 임시).

깨진 파일을 쓰지 않도록:
- 압축은 임시 폴더에 풀고, 압축 목록의 크기와 맞는지 확인한 뒤에야 제자리로 옮긴다.
- 확인이 끝나면 'libmpv-2.ok'에 파일 크기를 적어 둔다. 이 표시가 없거나 맞지 않으면 다시 받는다.
- 그래도 불러오기에 실패하면 지우고 한 번 더 받는다. Windows의 '잘못된 이미지' 알림 창은 띄우지 않는다.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import time
import urllib.request

MPV_URL = ("https://github.com/zhongfly/mpv-winbuild/releases/download/2026-11-19-b7339522cd/"
           "mpv-dev-lgpl-x86_64-20261119-git-b7339522cd.7z")
MPV_SHA256 = "c48d6d4c689669de054a8c1be9b795d951aa14e45cb0330b1c9146e541ced5e8"
DLL = "libmpv-2.dll"


def _remove(path):
    for _ in range(10):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.5)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def is_ready(folder):
    dll, mark = os.path.join(folder, DLL), os.path.join(folder, DLL[:-4] + ".ok")
    try:
        with open(mark, encoding="utf-8") as f:
            return os.path.getsize(dll) == int(f.read().strip())
    except (OSError, ValueError):
        return False


def ensure(folder, say=lambda s: None, url=MPV_URL, sha=MPV_SHA256, force=False):
    """folder에 확인된 libmpv-2.dll을 둔다. Windows가 아니면 시스템의 libmpv를 쓴다 (force는 시험용)."""
    if os.name != "nt" and not force:
        return
    dll, mark = os.path.join(folder, DLL), os.path.join(folder, DLL[:-4] + ".ok")
    arc = os.path.join(folder, "download.7z")
    if is_ready(folder):
        _remove(arc)
        return
    os.makedirs(folder, exist_ok=True)
    _remove(dll)
    _remove(mark)
    if not (os.path.exists(arc) and _sha256(arc) == sha):          # 받다 만 파일이면 처음부터
        part = arc + ".part"
        h = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            total, got = int(r.headers.get("Content-Length") or 0), 0
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                h.update(b)
                got += len(b)
                if total:
                    say(f"재생 엔진 내려받는 중… {got * 100 // total}%")
        if h.hexdigest() != sha:
            _remove(part)
            raise RuntimeError("내려받은 재생 엔진 파일이 예상과 다릅니다.")
        os.replace(part, arc)
    say("재생 엔진 준비 중…")
    import py7zr
    tmp = os.path.join(folder, "_extract")
    _remove(tmp)
    with py7zr.SevenZipFile(arc) as z:
        info = [i for i in z.list() if i.filename.lower().endswith(DLL)]
        if not info:
            raise RuntimeError("재생 엔진 압축 파일에 libmpv-2.dll이 없습니다.")
        want = info[0].uncompressed
        z.extract(tmp, targets=[info[0].filename])
    got = next((os.path.join(b, DLL) for b, _, fs in os.walk(tmp) if DLL in fs), None)
    if not got or os.path.getsize(got) != want:
        _remove(tmp)
        raise RuntimeError("재생 엔진 압축을 제대로 풀지 못했습니다.")
    os.replace(got, dll)
    with open(mark, "w", encoding="utf-8") as f:
        f.write(str(want))
    _remove(tmp)
    _remove(arc)


def load(folder, say=lambda s: None):
    """libmpv를 불러온다. 깨진 파일이라 실패하면 지우고 한 번 다시 받아 본다."""
    if os.name != "nt":
        import mpv
        return mpv
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)     # '잘못된 이미지' 같은 시스템 알림 창 막기
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
    os.add_dll_directory(folder)
    for attempt in (1, 2):
        try:
            ctypes.CDLL(os.path.join(folder, DLL))
            break
        except OSError:
            if attempt == 2:
                raise RuntimeError("재생 엔진 파일을 불러오지 못했습니다.")
            _remove(os.path.join(folder, DLL))
            _remove(os.path.join(folder, DLL[:-4] + ".ok"))
            ensure(folder, say)
    import mpv
    return mpv

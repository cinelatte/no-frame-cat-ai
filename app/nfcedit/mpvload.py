"""재생 엔진(libmpv, LGPL 판) 준비. 처음 실행할 때 한 번 내려받는다 (설치 프로그램에 넣기 전까지 임시)."""
from __future__ import annotations

import hashlib
import os
import time
import urllib.request

MPV_URL = ("https://github.com/zhongfly/mpv-winbuild/releases/download/2026-11-19-b7339522cd/"
           "mpv-dev-lgpl-x86_64-20261119-git-b7339522cd.7z")
MPV_SHA256 = "c48d6d4c689669de054a8c1be9b795d951aa14e45cb0330b1c9146e541ced5e8"


def _remove(path):
    for _ in range(10):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.5)


def ensure(folder, say=lambda s: None):
    """folder에 libmpv-2.dll이 없으면 내려받아 푼다. Windows가 아니면 시스템의 libmpv를 쓴다."""
    if os.name != "nt":
        return
    dll = os.path.join(folder, "libmpv-2.dll")
    arc = os.path.join(folder, "download.7z")
    if os.path.exists(dll):
        _remove(arc)
        return
    os.makedirs(folder, exist_ok=True)
    h = hashlib.sha256()
    with urllib.request.urlopen(MPV_URL, timeout=60) as r, open(arc, "wb") as f:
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
    if h.hexdigest() != MPV_SHA256:
        _remove(arc)
        raise RuntimeError("내려받은 재생 엔진 파일이 예상과 다릅니다.")
    say("재생 엔진 준비 중…")
    import py7zr
    with py7zr.SevenZipFile(arc) as z:
        z.extract(folder, targets=[n for n in z.getnames() if n.lower().endswith("libmpv-2.dll")])
    for base, _, files in os.walk(folder):
        if "libmpv-2.dll" in files and base != folder:
            os.replace(os.path.join(base, "libmpv-2.dll"), dll)
    _remove(arc)


def load(folder):
    if os.name == "nt":
        os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
        os.add_dll_directory(folder)
    import mpv
    return mpv

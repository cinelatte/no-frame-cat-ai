"""설치된 NO BGM CAT 찾기와 일꾼 프로세스.

NO FRAME CAT은 PyTorch·분리 모델(약 3GB)을 따로 받지 않고, 이미 설치한 NO BGM CAT의 것을 빌려 쓴다:
  <설치 폴더>/runtime/python/python.exe · models/ · tools/ffmpeg.exe
분리 코드는 NO FRAME CAT에 든 bgm/app/nobgmcat 을 먼저 쓰고(한 곳에서만 고친다), 없으면 설치본의 것을 쓴다.
일꾼은 처음 일할 때 한 번 띄워 모델을 올려 두고, 5분 동안 일이 없으면 닫는다 (그래픽카드 메모리를 돌려준다).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # app/
IDLE_SEC = 300
MODEL_FILES = ("bandit-v2-multi.ckpt", "tiger-dnr.safetensors")


class NbcError(Exception):
    def __init__(self, msg, code="E900", detail=""):
        super().__init__(msg)
        self.msg, self.code, self.detail = msg, code, detail


def _registry_root():
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\NoBgmCat") as k:
            return winreg.QueryValueEx(k, "InstallLocation")[0]
    except OSError:
        return ""


def check_root(root):
    """그 폴더가 쓸 수 있는 NO BGM CAT 설치인지 → (python 경로, 문제 설명)."""
    if not root:
        return "", "NO BGM CAT 설치 폴더를 찾지 못했습니다."
    py = os.path.join(root, "runtime", "python", "python.exe" if os.name == "nt" else "python")
    if not os.path.exists(py):
        return "", f"이 폴더에 NO BGM CAT 실행 파일이 없습니다: {root}"
    if not all(os.path.exists(os.path.join(root, "models", f)) for f in MODEL_FILES):
        return "", "NO BGM CAT의 분리 모델이 없습니다. NO BGM CAT을 다시 설치해 주세요."
    return py, ""


def locate(saved=""):
    """→ {"ok", "root", "python", "reason"}. 시험용: NFC_NBC_PYTHON(+NFC_NBC_HOME) 이 있으면 그것."""
    if os.environ.get("NFC_NBC_PYTHON"):
        return {"ok": True, "root": os.environ.get("NFC_NBC_HOME", ""), "python": os.environ["NFC_NBC_PYTHON"], "reason": ""}
    tried = []
    for root in (saved, _registry_root(), os.path.join(os.environ.get("LOCALAPPDATA", ""), "NoBgmCat"), r"E:\NOBGMCAT"):
        if not root or root in tried:
            continue
        tried.append(root)
        py, why = check_root(root)
        if py:
            return {"ok": True, "root": root, "python": py, "reason": ""}
    why = check_root(saved)[1] if saved else "NO BGM CAT 설치 폴더를 찾지 못했습니다."
    return {"ok": False, "root": "", "python": "", "reason": why}


def _code_paths():
    """일꾼이 먼저 볼 코드 폴더: app/ (nfsound), 그리고 NO BGM CAT 코드 (묶음: app/bgm, 저장소: ../bgm/app)."""
    out = [APP]
    for p in (os.path.join(APP, "bgm"), os.path.join(os.path.dirname(APP), "bgm", "app")):
        if os.path.isdir(os.path.join(p, "nobgmcat")):
            out.append(p)
            break
    return out


class Worker:
    """일꾼 프로세스 하나. run()은 한 번에 하나씩 (호출하는 쪽이 '소리' 줄 하나로 돌린다)."""

    def __init__(self, info, log=None):
        self.info, self._log = info, log
        self._p = None
        self._lock = threading.Lock()
        self._seq = 0
        self._idle = None
        self.device = {}

    def _start(self):
        code = ("import sys;sys.path[:0]=" + repr(_code_paths()) + ";from nfsound.worker import main;sys.exit(main())")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        if self.info.get("root"):
            env["NOBGMCAT_HOME"] = self.info["root"]
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000 | 0x00004000          # 창 없이, 보통 아래 우선순위
        self._p = subprocess.Popen([self.info["python"], "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=env, **kw)
        threading.Thread(target=self._drain_err, args=(self._p,), daemon=True).start()
        msg = self._read()
        if not msg or msg.get("t") != "ready":
            self.close()
            if msg and msg.get("t") == "fatal":
                raise NbcError(_explain(msg.get("code"), msg.get("msg")), msg.get("code", "E900"), msg.get("detail", ""))
            raise NbcError("NO BGM CAT을 띄우지 못했습니다. 기록 폴더의 editor.log를 봐 주세요.")
        self.device = msg.get("info") or {}
        if self._log:
            self._log.info("NO BGM CAT 일꾼 시작: %s", self.device)

    def _drain_err(self, p):
        for line in p.stderr:
            if self._log:
                t = line.decode("utf-8", "replace").rstrip()
                if t:
                    self._log.debug("NO BGM CAT: %s", t[-400:])

    def _read(self):
        while True:
            line = self._p.stdout.readline()
            if not line:
                return None
            try:
                return json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue                     # 라이브러리가 찍은 다른 글은 넘긴다

    def run(self, job, progress=None, cancelled=lambda: False):
        """job: worker.py 받기 형식(id 빼고). 취소되면 일꾼을 끝내고 False."""
        with self._lock:
            if self._idle:
                self._idle.cancel()
            if not self._p or self._p.poll() is not None:
                self._start()
            self._seq += 1
            jid = self._seq
            self._p.stdin.write((json.dumps(dict(job, id=jid), ensure_ascii=False) + "\n").encode("utf-8"))
            self._p.stdin.flush()
            stop = threading.Event()

            def watch():
                while not stop.wait(0.2):
                    if cancelled():
                        self.close()
                        return
            threading.Thread(target=watch, daemon=True).start()
            try:
                while True:
                    m = self._read()
                    if m is None:
                        if cancelled():
                            return False
                        raise NbcError("NO BGM CAT 일꾼이 갑자기 끝났습니다. 기록 폴더의 editor.log를 봐 주세요.")
                    if m.get("id") != jid:
                        continue
                    if m["t"] == "p" and progress:
                        progress(m["f"], m.get("msg", ""))
                    elif m["t"] == "done":
                        return True
                    elif m["t"] == "err":
                        raise NbcError(_explain(m.get("code"), m.get("msg")), m.get("code", "E999"), m.get("detail", ""))
            finally:
                stop.set()
                self._idle = threading.Timer(IDLE_SEC, self.close)
                self._idle.daemon = True
                self._idle.start()

    def close(self):
        p, self._p = self._p, None
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass


def _explain(code, msg):
    if code == "E202":
        return "그래픽카드 메모리가 모자랍니다. 다른 프로그램을 닫고 다시 해 주세요."
    if code == "E203":
        return "NVIDIA 그래픽카드를 찾지 못했습니다. NO BGM CAT은 NVIDIA 그래픽카드가 있어야 합니다."
    return msg or "배경음악을 없애지 못했습니다."

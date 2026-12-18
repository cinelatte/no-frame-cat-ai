"""배경음악 없애기 일꾼 프로세스.

NO FRAME CAT 자기 파이썬으로 따로 띄운다 (편집 화면이 멈추지 않게, 다 쓰면 그래픽카드 메모리를 돌려주게).
PyTorch·모델은 받아 둔 부품 폴더(parts.py)에서, FFmpeg는 NO FRAME CAT 것을 쓴다.
분리 코드는 NO FRAME CAT에 든 bgm/app/nobgmcat (저장소 한 곳에서만 고친다).
일꾼은 처음 일할 때 띄워 모델을 올려 두고, 5분 동안 일이 없으면 닫는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

from . import parts as partsmod

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # app/
IDLE_SEC = 300


class NbcError(Exception):
    def __init__(self, msg, code="E900", detail=""):
        super().__init__(msg)
        self.msg, self.code, self.detail = msg, code, detail


def _code_paths(parts_root=""):
    """일꾼이 볼 코드 폴더: app/ (nfsound), 분리 코드 (묶음: app/bgm, 저장소: ../bgm/app), 지금 편집기가 쓰는 폴더들,
    맨 뒤에 받아 둔 부품(site) — numpy 같은 것은 NO FRAME CAT 것을 먼저 쓴다."""
    out = [APP]
    for p in (os.path.join(APP, "bgm"), os.path.join(os.path.dirname(APP), "bgm", "app")):
        if os.path.isdir(os.path.join(p, "nobgmcat")):
            out.append(p)
            break
    out += [p for p in sys.path if p and p not in out and os.path.isdir(p)]
    if parts_root:
        out.append(partsmod.site_dir(parts_root))
    return out


class Worker:
    """일꾼 프로세스 하나. run()은 한 번에 하나씩 (호출하는 쪽이 '소리' 줄 하나로 돌린다)."""

    def __init__(self, parts_root, ffmpeg="", log=None):
        self.root, self.ffmpeg, self._log = parts_root, ffmpeg, log
        self._p = None
        self._lock = threading.Lock()
        self._seq = 0
        self._idle = None
        self.device = {}

    def _start(self):
        code = ("import sys;sys.path[:]=" + repr(_code_paths(self.root)) + "+sys.path;from nfsound.worker import main;sys.exit(main())")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                   NOBGMCAT_HOME=self.root, NOBGMCAT_MODELS=partsmod.models_dir(self.root))
        if self.ffmpeg and os.path.dirname(self.ffmpeg):           # 분리 코드가 NO FRAME CAT의 FFmpeg를 찾게
            env["PATH"] = os.path.dirname(self.ffmpeg) + os.pathsep + env.get("PATH", "")
        py = sys.executable
        if os.name == "nt" and py.lower().endswith("pythonw.exe"):
            py = py[:-5] + ".exe" if os.path.exists(py[:-5] + ".exe") else py
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000 | 0x00004000          # 창 없이, 보통 아래 우선순위
        self._p = subprocess.Popen([py, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=env, **kw)
        threading.Thread(target=self._drain_err, args=(self._p,), daemon=True).start()
        msg = self._read()
        if not msg or msg.get("t") != "ready":
            self.close()
            if msg and msg.get("t") == "fatal":
                raise NbcError(_explain(msg.get("code"), msg.get("msg")), msg.get("code", "E900"), msg.get("detail", ""))
            raise NbcError("배경음악 없애기를 시작하지 못했습니다. 기록 폴더의 editor.log를 봐 주세요.")
        self.device = msg.get("info") or {}
        if self._log:
            self._log.info("배경음악 없애기 일꾼 시작: %s", self.device)

    def _drain_err(self, p):
        for line in p.stderr:
            if self._log:
                t = line.decode("utf-8", "replace").rstrip()
                if t:
                    self._log.debug("배경음악 일꾼: %s", t[-400:])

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
                        raise NbcError("배경음악 없애기 일꾼이 갑자기 끝났습니다. 기록 폴더의 editor.log를 봐 주세요.")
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
        return "NVIDIA 그래픽카드를 찾지 못했습니다. 배경음악 없애기는 NVIDIA 그래픽카드가 있어야 합니다."
    if code == "E201":
        return "배경음악 없애기 부품(모델)이 없습니다. 부품을 다시 받아 주세요."
    return msg or "배경음악을 없애지 못했습니다."

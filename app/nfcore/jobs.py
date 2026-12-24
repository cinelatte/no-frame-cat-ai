"""작업 대기열.

무거운 일이 화면을 붙잡지 않게 하는 한 곳.
- heavy : 그래픽카드·CPU를 크게 쓰는 일 (가벼운 사본 만들기, 이음매 가공, 소리 분리). 한 번에 하나.
          사용자가 재생·편집하는 동안은 hold로 잠시 세운다.
- light : 썸네일, 소리 파형, 미리 듣기 섞기처럼 짧은 일.
- net   : 영상 생성 요청·내려받기처럼 기다리는 일. PC 자원을 거의 쓰지 않는다.

같은 key의 작업이 이미 있으면 새로 만들지 않는다 (같은 캐시를 두 번 만들지 않게).
작업 함수는 fn(ctx) 꼴이고, 틈틈이 ctx.check()를 불러 '멈춤·취소'에 응한다.
"""
from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field

LANES = {"heavy": 1, "light": 2, "net": 2, "seam": 1, "sound": 1, "export": 1, "pre": 1}
# seam: 이음매 계산 · sound: 배경음악 없애기 (둘 다 재생 중에도 멈추지 않음) · pre: 미리 해 두는 일 (재생·편집 중에는 스스로 쉰다)


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: int
    kind: str
    fn: object
    lane: str = "heavy"
    prio: int = 0            # 클수록 먼저. 예: 재생 위치 근처 가공 10, 진단 0
    key: str | None = None
    label: str = ""
    tag: str | None = None   # 묶어 볼 이름 (예: 컷 연결 자리 '앞클립-뒤클립' — 진행 카드를 자리마다 한 장씩)
    status: str = "wait"     # wait | run | done | error | cancel
    progress: float = 0.0
    result: object = None
    error: str = ""
    _cancel: bool = field(default=False, repr=False)


class Ctx:
    def __init__(self, queue, job):
        self._q, self.job = queue, job

    def progress(self, f, label=None):
        self.job.progress = f
        if label:
            self.job.label = label
        self._q._emit(self.job, "progress")
        self.check()

    def check(self):
        """취소됐으면 Cancelled를 내고, 잠시 멈춤이면 풀릴 때까지 기다린다."""
        q = self._q
        with q._cv:
            while self.job.lane in q._held and not self.job._cancel and not q._closed:
                q._cv.wait(0.2)
            if self.job._cancel or q._closed:
                raise Cancelled()


class Queue:
    def __init__(self, on_event=None, lanes=None):
        self._lanes = dict(lanes or LANES)
        self._cv = threading.Condition()
        self._jobs = []                  # 기다리는 작업
        self._all = {}
        self._held = set()
        self._closed = False
        self._seq = itertools.count(1)
        self._threads = []
        self._busy = {l: 0 for l in self._lanes}
        self.on_event = on_event or (lambda job, what: None)

    def _emit(self, job, what):
        try:
            self.on_event(job, what)
        except Exception:
            pass

    def add(self, kind, fn, lane="heavy", prio=0, key=None, label="", tag=None):
        with self._cv:
            if key:
                for j in self._all.values():
                    if j.key == key and j.status in ("wait", "run"):
                        j.prio = max(j.prio, prio)
                        return j
            job = Job(next(self._seq), kind, fn, lane, prio, key, label, tag)
            self._all[job.id] = job
            self._jobs.append(job)
            if sum(t.lane == lane for t in self._threads) < self._lanes[lane]:   # 필요할 때만 일꾼을 만든다
                t = threading.Thread(target=self._work, args=(lane,), daemon=True)
                t.lane = lane
                self._threads.append(t)
                t.start()
            self._cv.notify_all()
        self._emit(job, "add")
        return job

    def _next(self, lane):
        ready = [j for j in self._jobs if j.lane == lane]
        return max(ready, key=lambda j: (j.prio, -j.id)) if ready and lane not in self._held else None

    def _work(self, lane):
        from .proc import mark_background
        mark_background()                    # 편집 화면에 양보 (윈도우: 우선순위 낮춤)
        while True:
            with self._cv:
                job = self._next(lane)
                while job is None and not self._closed:
                    self._cv.wait(0.5)
                    job = self._next(lane)
                if self._closed:
                    return
                self._jobs.remove(job)
                job.status = "run"
            self._emit(job, "start")
            try:
                job.result = job.fn(Ctx(self, job))
                job.status, job.progress = "done", 1.0
            except Cancelled:
                job.status = "cancel"
            except Exception as e:      # 작업 하나가 죽어도 대기열은 계속 돈다
                job.status, job.error = "error", f"{type(e).__name__}: {e}"
            with self._cv:
                self._cv.notify_all()
            self._emit(job, job.status)

    def cancel(self, job_id=None, key=None, kind=None):
        with self._cv:
            for j in list(self._all.values()):
                if j.status in ("wait", "run") and (j.id == job_id or (key and j.key == key) or (kind and j.kind == kind)):
                    j._cancel = True
                    if j in self._jobs:
                        self._jobs.remove(j)
                        j.status = "cancel"
                        self._emit(j, "cancel")
            self._cv.notify_all()

    def hold(self, lane="heavy"):
        """그 줄의 작업을 잠시 세운다 (하던 작업은 다음 check()에서 멈춘다)."""
        with self._cv:
            self._held.add(lane)

    def release(self, lane="heavy"):
        with self._cv:
            self._held.discard(lane)
            self._cv.notify_all()

    def pending(self):
        with self._cv:
            return [j for j in self._all.values() if j.status in ("wait", "run")]

    def wait(self, timeout=10.0):
        """(시험용) 모든 작업이 끝날 때까지 기다린다."""
        import time
        end = time.time() + timeout
        while self.pending() and time.time() < end:
            time.sleep(0.01)
        return not self.pending()

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify_all()

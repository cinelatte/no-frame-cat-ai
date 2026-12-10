"""영상 목록과 처리 순서. 창 프로그램(3단계)은 이 클래스만 사용한다.

    q = JobQueue(on_event=창에_알리는_함수)
    q.add(["a.mp4", "b.mov"])   # 목록에 올리기
    q.start()                     # 대기 중인 영상을 차례로 처리
    q.stop()                      # 지금 처리 중인 영상 중지, 나머지는 대기로 남김
    q.strong(job_id)              # 끝난 영상을 '더 강하게' 다시 처리 (모델을 다시 돌리지 않음, _strong 파일로 따로 저장)
    q.save_audio(job_id, "default"|"strong", "mp3"|"wav")   # 소리 파일 저장 (판단 결과가 남아 있을 때만)
    q.save(job_id, "default"|"strong"|"both") / q.save_all()   # 결과는 임시 폴더에 만들어 두고, 들어본 뒤 저장할 때 원본 옆으로 옮긴다
    q.remove(job_id)              # 목록에서 빼기 (판단 결과 파일도 지움)
    q.close()                     # 프로그램 종료 시: 중지하고 임시 파일 정리
"""
import itertools
import json
import os
import shutil
import threading
import time
import traceback
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import config, media
from .errors import Cancelled, NoBgmCatError
from .log import get_logger

log = get_logger()

WAITING, RUNNING, DONE, ERROR, CANCELLED = "waiting", "running", "done", "error", "cancelled"
_ids = itertools.count(1)


@dataclass
class Job:
    id: int
    path: Path
    status: str = WAITING
    progress: float = 0.0
    message: str = ""
    duration: float = 0.0
    size: int = 0
    output: Optional[str] = None          # 기본값 결과를 저장할 곳 (원본 옆)
    output_strong: Optional[str] = None   # 더 강하게 결과를 저장할 곳
    tmp: Optional[str] = None             # 저장 전: 임시 폴더에 만들어 둔 기본값 결과 (저장하면 None)
    tmp_strong: Optional[str] = None
    saving: bool = False
    strong: bool = False                  # 마지막 처리가 '더 강하게'였는지
    output_tags: str = ""                 # 기본값 결과에 적용한 처리 설정 (예: "voice clean loud")
    strong_tags: str = ""                 # 더 강하게 결과에 적용한 처리 설정
    error_code: str = ""
    job_dir: Optional[Path] = field(default=None, repr=False)
    probe: Optional[media.Probe] = field(default=None, repr=False)

    def can_save(self) -> bool:
        """소리 저장 가능 여부: 판단 결과가 있고, 원본 영상이 처리했을 때와 같아야 한다."""
        if self.job_dir is None or self.output is None:
            return False
        try:
            meta = json.loads((self.job_dir / "meta.json").read_text(encoding="utf-8"))
            st = self.path.stat()
            return (meta["mtime"] == st.st_mtime and meta["size"] == st.st_size
                    and (self.job_dir / "est_bandit.f32").exists() and (self.job_dir / "est_tiger.f32").exists())
        except (OSError, ValueError, KeyError):
            return False

    @property
    def unsaved(self) -> int:
        return int(self.tmp is not None) + int(self.tmp_strong is not None)

    def play_path(self, which: str) -> Optional[str]:
        """들어볼 파일: 저장 전이면 임시 파일, 저장했으면 저장한 파일."""
        if which == "strong":
            return self.tmp_strong or self.output_strong
        if which == "default":
            return self.tmp or self.output
        return str(self.path)

    def to_dict(self) -> dict:
        can = self.status != RUNNING and self.can_save()
        return {"id": self.id, "name": self.path.name, "path": str(self.path), "status": self.status,
                "progress": round(self.progress, 4), "message": self.message, "duration": self.duration,
                "size": self.size, "output": self.output, "output_strong": self.output_strong,
                "saved": self.output is not None and self.tmp is None,
                "saved_strong": self.output_strong is not None and self.tmp_strong is None,
                "unsaved": self.unsaved, "saving": self.saving,
                "play": self.play_path("default") if self.output else None,
                "play_strong": self.play_path("strong") if self.output_strong else None,
                "output_tags": self.output_tags, "strong_tags": self.strong_tags,
                "is_audio": self.path.suffix.lower() in config.AUDIO_EXTENSIONS,
                "strong": self.strong, "error_code": self.error_code,
                "startable": self.status in (WAITING, CANCELLED, ERROR) and self.probe is not None,
                "can_save": can, "can_strong": self.status == DONE and self.output is not None and self.output_strong is None and can}


def _tags(cfg: dict) -> str:
    """결과에 적용한 설정 표시용 ("voice clean loud" 순서)."""
    return " ".join(k for k, key in (("voice", "voice"), ("clean", "denoise"), ("loud", "loud")) if cfg.get(key))


class JobQueue:
    def __init__(self, on_event: Callable[[dict], None] = lambda e: None, engine_factory=None):
        self.on_event = on_event
        self.jobs: "OrderedDict[int, Job]" = OrderedDict()
        self._pending: deque = deque()     # (job_id, strong: bool)
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._current: Optional[int] = None
        self._side: set = set()              # 바로 처리 중인 '더 강하게' 작업
        self._worker: Optional[threading.Thread] = None
        self._engine = None
        self._engine_factory = engine_factory
        self._last_emit = 0.0
        self.settings = dict(config.DEFAULT_SETTINGS)   # 처리 설정: voice / denoise / loud (그다음 처리부터 적용)

    # ----------------------------------------------------------- 알림
    def _emit(self, kind: str, job: Optional[Job] = None, force: bool = True):
        now = time.time()
        if not force and now - self._last_emit < 0.2:   # 진행률은 0.2초에 한 번만
            return
        self._last_emit = now
        try:
            self.on_event({"type": kind, "job": job.to_dict() if job else None, "summary": self.summary()})
        except Exception:
            log.exception("on_event failed")

    def summary(self) -> dict:
        with self._lock:
            js = list(self.jobs.values())
            return {"total": len(js), "done": sum(j.status == DONE for j in js),
                    "running": self._current is not None, "waiting": sum(j.status == WAITING for j in js),
                    "unsaved": sum(j.unsaved > 0 for j in js)}

    def list(self):
        with self._lock:
            return [j.to_dict() for j in self.jobs.values()]

    # ----------------------------------------------------------- 목록
    def add(self, paths) -> list:
        added = []
        for p in paths:
            p = Path(p).expanduser().resolve()
            with self._lock:
                if any(j.path == p for j in self.jobs.values()):
                    continue
                job = Job(id=next(_ids), path=p)
                self.jobs[job.id] = job
            try:
                pr = media.probe(p)
                job.probe, job.duration, job.size = pr, pr.duration, p.stat().st_size
                job.message = "대기"
            except NoBgmCatError as e:
                job.status, job.message, job.error_code = ERROR, e.message, e.code
                log.info("add rejected %s: %s %s", p, e.code, e.detail)
            added.append(job.to_dict())
            self._emit("added", job)
        return added

    def remove(self, job_id: int) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job_id == self._current or job_id in self._side:
                return False
            if job.saving:
                return False
            self._pending = deque(x for x in self._pending if x[0] != job_id)
            del self.jobs[job_id]
        shutil.rmtree(self._job_dir(job_id), ignore_errors=True)
        for t in (job.tmp, job.tmp_strong):
            if t:
                try:
                    os.remove(t)
                except OSError:
                    pass
        self._emit("removed", job)
        return True

    # ----------------------------------------------------------- 실행
    def start(self):
        with self._lock:
            queued = {x[0] for x in self._pending}
            for j in self.jobs.values():
                if j.status in (WAITING, CANCELLED, ERROR) and j.id not in queued and j.probe is not None:
                    j.status, j.progress, j.message = WAITING, 0.0, "대기"
                    self._pending.append((j.id, False))
            self._ensure_worker()

    def strong(self, job_id: int) -> bool:
        """판단 결과가 있으면 다른 영상 처리와 상관없이 바로(몇 초) 만든다. 없으면 순서를 기다려 처음부터 처리한다."""
        with self._lock:
            j = self.jobs.get(job_id)
            if j is None or j.status != DONE or j.output is None or j.output_strong or job_id == self._current:
                return False
            if j.can_save() and self._has_estimates(j, self.settings["voice"]):
                j.status, j.progress, j.message = RUNNING, 0.0, "더 강하게 처리하는 중"
                self._side.add(job_id)
                threading.Thread(target=self._run_side_strong, args=(j,), name="strong", daemon=True).start()
                self._emit("started", j)
                return True
            j.status, j.progress, j.message = WAITING, 0.0, "더 강하게 처리 대기"
            self._pending.append((job_id, True))
            self._emit("updated", j)
            self._ensure_worker()
            return True

    def _run_side_strong(self, job: Job):
        def prog(f, msg):
            job.progress, job.message = max(0.0, min(1.0, f)), msg
            self._emit("progress", job, force=False)
        try:
            pr = media.probe(job.path)
            cfg = dict(self.settings)
            out = self._out_path(job.path, True, cfg)
            tmp = self._tmp_path(job, True, out)
            self._get_engine().render(job.job_dir, pr, config.STRENGTH_STRONG, tmp, prog, None,
                                      cfg["loud"], cfg["voice"], cfg["denoise"])
            job.output_strong, job.tmp_strong, job.strong, job.strong_tags = str(out), str(tmp), True, _tags(cfg)
            job.status, job.progress, job.message = DONE, 1.0, "완료 · 강하게 처리함"
            log.info("strong done %s", out)
        except NoBgmCatError as e:
            job.status, job.progress, job.message = DONE, 1.0, "완료"
            log.error("strong error %s %s %s", job.path, e.code, e.detail)
            self._emit_extra("strong_error", job, {"message": e.message})
        except Exception:
            job.status, job.progress, job.message = DONE, 1.0, "완료"
            log.error("strong unexpected %s\n%s", job.path, traceback.format_exc())
            self._emit_extra("strong_error", job, {"message": "더 강하게 처리하지 못했어요. 기록 파일을 확인해 주세요."})
        finally:
            with self._lock:
                self._side.discard(job.id)
        self._emit("finished", job)

    def stop(self):
        with self._lock:
            for jid, _ in self._pending:
                j = self.jobs.get(jid)
                if j and j.status == WAITING and not j.output:
                    j.message = "대기"
            self._pending.clear()
            self._cancel.set()

    def close(self, timeout: float = 30.0):
        self.stop()
        w = self._worker
        if w and w.is_alive():
            w.join(timeout)
        shutil.rmtree(config.cache_dir(), ignore_errors=True)

    def _ensure_worker(self):
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._run, name="worker", daemon=True)
            self._worker.start()

    @staticmethod
    def _out_path(path: Path, strong: bool, cfg: dict, ext: str = None) -> Path:
        return media.output_path_for(path, strong=strong, ext=ext, loud=cfg["loud"], voice=cfg["voice"],
                                     clean=cfg["denoise"])

    @staticmethod
    def _has_estimates(job: Job, voice: bool) -> bool:
        if job.job_dir is None:
            return False
        names = ("est_bandit.f32", "est_tiger.f32") + (("est_bandit_speech.f32", "est_tiger_dialog.f32") if voice else ())
        return all((job.job_dir / n).exists() for n in names)

    def set_settings(self, new: dict) -> dict:
        """처리 설정 바꾸기 (알 수 없는 항목은 무시)."""
        with self._lock:
            for k in config.DEFAULT_SETTINGS:
                if k in new:
                    self.settings[k] = bool(new[k])
            return dict(self.settings)

    @property
    def engine_ready(self) -> bool:
        e = self._engine
        return e is not None and getattr(e, "bandit", None) is not None

    def _job_dir(self, job_id: int) -> Path:
        return config.cache_dir() / f"job{job_id}"

    @staticmethod
    def _tmp_path(job: Job, strong: bool, out: Path) -> Path:
        d = config.cache_dir() / "results"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"job{job.id}_{'strong' if strong else 'default'}{out.suffix}"

    def _get_engine(self):
        with self._lock:
            return self._get_engine_locked()

    def _get_engine_locked(self):
        if self._engine is None:
            if self._engine_factory:
                self._engine = self._engine_factory()
            else:
                from .separator import Engine
                self._engine = Engine()
        return self._engine

    def _run(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._current = None
                    self._emit("idle")
                    return
                jid, strong = self._pending.popleft()
                job = self.jobs.get(jid)
                if job is None:
                    continue
                self._current = jid
                self._cancel.clear()
                job.status, job.progress, job.error_code = RUNNING, 0.0, ""
                job.message = "준비 중이에요." if self.engine_ready else "잠시 기다려 주세요 · 처음 한 번은 처리 준비가 필요해요."
            self._emit("started", job)
            t0 = time.time()

            def prog(f, msg, job=job):
                job.progress, job.message = max(0.0, min(1.0, f)), msg
                self._emit("progress", job, force=False)

            try:
                self._process(job, strong, prog)
                job.status, job.progress, job.strong = DONE, 1.0, strong
                job.message = "완료 · 강하게 처리함" if strong else "완료"
                log.info("done %s strong=%s in %.1fs", job.path, strong, time.time() - t0)
            except Cancelled:
                job.status, job.progress, job.message = (DONE if strong else CANCELLED), (1.0 if strong else 0.0), \
                    ("완료" if strong else "중지됨")
                log.info("cancelled %s", job.path)
            except NoBgmCatError as e:
                job.status, job.message, job.error_code = ERROR, e.message, e.code
                log.error("error %s %s %s %s", job.path, e.code, e.message, e.detail)
            except Exception as e:  # 예상하지 못한 오류도 창에는 짧게, 기록에는 자세히
                job.status, job.message, job.error_code = ERROR, "처리 중 문제가 생겼어요. 기록 파일을 확인해 주세요.", "E999"
                log.error("unexpected %s\n%s", job.path, traceback.format_exc())
            with self._lock:
                self._current = None
            self._emit("finished", job)

    def _process(self, job: Job, strong: bool, prog):
        eng = self._get_engine()
        pr = media.probe(job.path)          # 처리 직전에 다시 확인 (파일이 바뀌었을 수 있음)
        jd = self._job_dir(job.id)
        job.job_dir = jd
        cfg = dict(self.settings)
        out = self._out_path(job.path, strong, cfg)
        if not strong:                       # 새로 처리: 지난 판단 결과는 지우고 처음부터
            shutil.rmtree(jd, ignore_errors=True)
        if not eng.has_estimates(jd, pr, cfg["voice"]):
            eng.estimate(jd, pr, lambda f, m: prog(0.9 * f, m), self._cancel, cfg["voice"])
            render_prog = lambda f, m: prog(0.9 + 0.1 * f, m)
        else:
            render_prog = prog
        w = config.STRENGTH_STRONG if strong else config.STRENGTH_DEFAULT
        tmp = self._tmp_path(job, strong, out)
        eng.render(jd, pr, w, tmp, render_prog, self._cancel, cfg["loud"], cfg["voice"], cfg["denoise"])
        if strong:
            job.output_strong, job.tmp_strong, job.strong_tags = str(out), str(tmp), _tags(cfg)
        else:
            for t in (job.tmp_strong,):     # 처음부터 다시 처리하면 지난 '더 강하게' 결과는 버린다
                if t:
                    try:
                        os.remove(t)
                    except OSError:
                        pass
            job.output, job.tmp, job.output_strong, job.tmp_strong = str(out), str(tmp), None, None
            job.output_tags, job.strong_tags = _tags(cfg), ""

    # ----------------------------------------------------------- 소리 저장
    def save_audio(self, job_id: int, which: str, fmt: str) -> bool:
        """소리 파일을 원본과 같은 폴더에 저장한다(1초 안팎). 결과는 audio_saved / audio_error 알림으로 온다."""
        with self._lock:
            j = self.jobs.get(job_id)
            if (j is None or job_id == self._current or job_id in self._side or fmt not in config.AUDIO_FORMATS or which not in ("default", "strong")
                    or (which == "default" and not j.output) or (which == "strong" and not j.output_strong) or not j.can_save()):
                return False
            cfg = dict(self.settings)
            missing = not self._has_estimates(j, cfg["voice"])
        if missing:   # 알림은 잠금 밖에서 보낸다
            self._emit_extra("audio_error", j, {"which": which, "format": fmt, "message":
                             "'대사만 남기기'로 소리를 저장하려면, 설정을 켠 채로 이 영상을 다시 처리해 주세요."})
            return False

        def work():
            try:
                pr = media.probe(j.path)
                out = self._out_path(j.path, which == "strong", cfg, "." + fmt)
                w = config.STRENGTH_STRONG if which == "strong" else config.STRENGTH_DEFAULT
                self._get_engine().render_audio(j.job_dir, pr, w, out, fmt, loud=cfg["loud"], voice=cfg["voice"],
                                                denoise=cfg["denoise"])
                log.info("audio saved %s", out)
                self._emit_extra("audio_saved", j, {"which": which, "format": fmt, "path": str(out)})
            except NoBgmCatError as e:
                log.error("audio error %s %s %s", j.path, e.code, e.detail)
                self._emit_extra("audio_error", j, {"which": which, "format": fmt, "message": e.message})
            except Exception:
                log.error("audio unexpected %s\n%s", j.path, traceback.format_exc())
                self._emit_extra("audio_error", j, {"which": which, "format": fmt,
                                                    "message": "소리 파일을 만들지 못했어요. 기록 파일을 확인해 주세요."})

        threading.Thread(target=work, name="audio", daemon=True).start()
        return True

    # ----------------------------------------------------------- 결과 저장 (들어본 뒤)
    def unsaved_count(self) -> int:
        with self._lock:
            return sum(j.unsaved > 0 for j in self.jobs.values())

    def save(self, job_id: int, which: str = "both", wait: bool = False) -> bool:
        """임시 폴더의 결과를 원본 옆(output 경로)으로 옮긴다. 결과는 saved / save_error 알림으로 온다."""
        with self._lock:
            j = self.jobs.get(job_id)
            if j is None or j.saving or j.status == RUNNING or which not in ("default", "strong", "both"):
                return False
            todo = [(k, getattr(j, a), getattr(j, o)) for k, a, o in (("default", "tmp", "output"), ("strong", "tmp_strong", "output_strong"))
                    if (which in (k, "both")) and getattr(j, a)]
            if not todo:
                return False
            j.saving = True
        self._emit("updated", j)

        def work():
            err = None
            for k, src, dst in todo:
                try:
                    tmp = dst + ".partial"
                    shutil.copyfile(src, tmp) if Path(src).drive.lower() != Path(dst).drive.lower() else shutil.move(src, tmp)
                    os.replace(tmp, dst)
                    try:
                        os.remove(src)
                    except OSError:
                        pass
                    with self._lock:
                        setattr(j, "tmp" if k == "default" else "tmp_strong", None)
                    log.info("saved %s", dst)
                except PermissionError as e:
                    log.error("save failed %s: %s", dst, e)
                    err = "파일을 저장하지 못했어요. 같은 이름의 파일이 다른 프로그램에서 열려 있는지 확인해 주세요."
                except OSError as e:
                    log.error("save failed %s: %s", dst, e)
                    err = "파일을 저장하지 못했어요. 폴더에 쓰기 권한이 있는지, 저장 공간이 충분한지 확인해 주세요."
                finally:
                    try:
                        if os.path.exists(dst + ".partial"):
                            os.remove(dst + ".partial")
                    except OSError:
                        pass
            with self._lock:
                j.saving = False
            if err:
                self._emit_extra("save_error", j, {"message": err})
            else:
                self._emit_extra("saved", j, {"paths": [d for _, _, d in todo]})

        if wait:
            work()
        else:
            threading.Thread(target=work, name="save", daemon=True).start()
        return True

    def save_all(self, wait: bool = False) -> int:
        with self._lock:
            ids = [j.id for j in self.jobs.values() if j.unsaved and not j.saving and j.status != RUNNING]
        return sum(self.save(i, "both", wait) for i in ids)

    def _emit_extra(self, kind: str, job: Job, extra: dict):
        try:
            self.on_event({"type": kind, "job": job.to_dict(), "summary": self.summary(), **extra})
        except Exception:
            log.exception("on_event failed")

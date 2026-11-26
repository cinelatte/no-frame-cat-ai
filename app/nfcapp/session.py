"""창 화면과 처리 엔진 사이의 상태 관리. 창(app.py)은 이 클래스만 쓴다.

    s = Session(on_event=창에_알리는_함수)
    s.add(["a.mp4", "b.mp4"])     # 목록에 올리기 (최대 4개)
    s.move(id, -1)                # 순서 바꾸기
    s.analyze()                   # 이음매 후보 찾기 (뒤에서 처리)
    s.choose(seam, idx)           # 후보 고르기
    s.set_option(seam, "align", False)
    s.preview(seam, idx)          # 미리보기 프레임
    s.render()                    # 이어 붙이기 (뒤에서 처리)
    s.stop()                      # 후보 찾기·이어 붙이기 중지
    s.save_last_frame(id) / s.save_tail(id)

목록이 바뀌면(추가·삭제·순서) 찾아 둔 후보는 버린다.
"""
import base64
import itertools
import os
import threading
import time
import traceback

import cv2

from nfc import extras, morph
from nfc import io as nio
from nfc.engine import Job
from nfc.io import Cancelled, VideoError

from . import config
from .log import get_logger

log = get_logger()
_ids = itertools.count(1)


def _video_dict(v):
    return {k: v.get(k) for k in ("id", "path", "name", "status", "message", "w", "h", "fps", "n",
                                  "duration", "size", "busy")}


class Session:
    def __init__(self, on_event=lambda e: None):
        self.on_event = on_event
        self.videos = []
        self.seams = None          # [{"cands": [...], "chosen": 0, "color": True, "align": True, "morph": True}]
        self.job = None
        self.busy = None           # None | "analyze" | "render"
        self.progress = 0.0
        self.message = ""
        self.result = None         # 마지막 결과 파일 경로
        self._cancel = threading.Event()
        self._lock = threading.RLock()
        self._preview_lock = threading.Lock()
        ff, fp = config.ffmpeg_paths()
        nio.set_tools(ff, fp)
        exe, model = config.rife_paths()
        morph.set_rife(str(exe), str(model), gpu="0")
        self.rife = morph.rife_ready()
        log.info("rife %s (%s)", self.rife, exe)

    # ------------------------------------------------------------ 상태
    def state(self):
        with self._lock:
            ready = [v for v in self.videos if v["status"] == "ready"]
            return {
                "videos": [_video_dict(v) for v in self.videos],
                "seams": self._seams_dict(),
                "busy": self.busy, "progress": round(self.progress, 4), "message": self.message,
                "result": self.result, "rife": self.rife, "max": config.MAX_VIDEOS,
                "can_analyze": self.busy is None and len(ready) == len(self.videos) and 2 <= len(ready),
                "can_render": self.busy is None and self.seams is not None,
            }

    def _seams_dict(self):
        if self.seams is None:
            return None
        out = []
        for k, s in enumerate(self.seams):
            a, b = self.videos[k], self.videos[k + 1]
            out.append({"index": k, "from": a["name"], "to": b["name"], "chosen": s["chosen"],
                        "color": s["color"], "align": s["align"], "morph": s["morph"], "cands": s["cands"]})
        return out

    def _emit(self, kind, **extra):
        e = {"type": kind, "state": self.state()}
        e.update(extra)
        try:
            self.on_event(e)
        except Exception:
            log.exception("event failed")

    def _invalidate(self):
        self.seams = None
        self.job = None
        self.result = None

    # ------------------------------------------------------------ 목록
    def add(self, paths):
        added, skipped = [], 0
        with self._lock:
            if self.busy:
                self._emit("notice", message="처리 중에는 목록을 바꿀 수 없어요.", error=True)
                return []
            for p in paths:
                if not p:
                    continue
                if len(self.videos) >= config.MAX_VIDEOS:
                    skipped += 1
                    continue
                v = {"id": next(_ids), "path": p, "name": os.path.basename(p), "status": "loading",
                     "message": "", "size": os.path.getsize(p) if os.path.exists(p) else 0, "busy": None}
                self.videos.append(v)
                added.append(v)
            if added:
                self._invalidate()
        if skipped:
            self._emit("notice", message=f"영상은 {config.MAX_VIDEOS}개까지 올릴 수 있어요. {skipped}개는 올리지 않았어요.",
                       error=True)
        for v in added:
            threading.Thread(target=self._probe, args=(v,), daemon=True, name=f"probe-{v['id']}").start()
        self._emit("list")
        return [v["id"] for v in added]

    def _probe(self, v):
        try:
            if os.path.splitext(v["path"])[1].lower() not in config.SUPPORTED_EXTENSIONS:
                raise VideoError("지원하지 않는 파일 형식이에요 (mp4, mov, m4v, mkv, webm).")
            i = nio.probe(v["path"])
            v.update(w=i["w"], h=i["h"], fps=float(i["fps"]), n=i["n"], duration=i["n"] / float(i["fps"]),
                     status="ready")
        except VideoError as e:
            v.update(status="error", message=str(e))
        except Exception:
            log.exception("probe failed %s", v["path"])
            v.update(status="error", message="영상을 읽을 수 없어요.")
        self._emit("list")

    def remove(self, vid):
        with self._lock:
            if self.busy:
                return False
            self.videos = [v for v in self.videos if v["id"] != vid]
            self._invalidate()
        self._emit("list")
        return True

    def move(self, vid, delta):
        with self._lock:
            if self.busy:
                return False
            i = next((k for k, v in enumerate(self.videos) if v["id"] == vid), None)
            j = None if i is None else i + delta
            if i is None or not 0 <= j < len(self.videos):
                return False
            self.videos[i], self.videos[j] = self.videos[j], self.videos[i]
            self._invalidate()
        self._emit("list")
        return True

    # ------------------------------------------------------------ 후보 찾기
    def analyze(self):
        with self._lock:
            if not self.state()["can_analyze"]:
                return False
            self.busy, self.progress, self.message = "analyze", 0.0, "영상 읽는 중"
            self._invalidate()
            self._cancel.clear()
            paths = [v["path"] for v in self.videos]
        threading.Thread(target=self._analyze, args=(paths,), daemon=True, name="analyze").start()
        self._emit("busy")
        return True

    def _progress(self, label, f):
        self.message, self.progress = label, f
        now = time.time()
        if now - getattr(self, "_last_push", 0) > 0.25:
            self._last_push = now
            self._emit("progress")

    def _analyze(self, paths):
        t = time.time()
        try:
            job = Job(paths)
            seams = job.analyze(progress=self._progress, cancel=self._cancel)
            with self._lock:
                self.job = job
                self.seams = [{"cands": c, "chosen": 0, "color": True, "align": True, "morph": True} for c in seams]
            log.info("analyze %.1fs %s", time.time() - t, [[(c["a"], c["b"], c["score"]) for c in s] for s in seams])
            self._finish(None)
        except Cancelled:
            self._finish("후보 찾기를 중지했어요.", error=False)
        except VideoError as e:
            self._finish(str(e))
        except Exception:
            log.error("analyze failed\n%s", traceback.format_exc())
            self._finish("후보를 찾는 중에 문제가 생겼어요. 정보 > 기록 파일을 보내 주시면 원인을 찾아볼게요.")

    def _finish(self, msg, error=True, **extra):
        with self._lock:
            kind = self.busy
            self.busy, self.progress, self.message = None, 0.0, ""
        if msg:
            self._emit("notice", message=msg, error=error)
        self._emit(f"{kind}_done", **extra)

    # ------------------------------------------------------------ 고르기·미리보기
    def choose(self, seam, idx):
        with self._lock:
            if self.seams is None or self.busy == "render":
                return False
            s = self.seams[seam]
            if not 0 <= idx < len(s["cands"]):
                return False
            s["chosen"] = idx
        self._emit("seams")
        return True

    def set_option(self, seam, key, value):
        with self._lock:
            if self.seams is None or key not in ("color", "align", "morph") or self.busy == "render":
                return False
            self.seams[seam][key] = bool(value)
        self._emit("seams")
        return True

    def preview(self, seam, idx):
        """미리보기 프레임(JPEG, base64)과 이음매 위치를 돌려준다."""
        with self._lock:
            if self.seams is None or self.job is None or self.busy:
                return None
            s = self.seams[seam]
            cand = s["cands"][idx]
            opt = {"color": s["color"], "align": s["align"], "morph": s["morph"]}
            job = self.job
        with self._preview_lock:
            try:
                frames, seam_at, info, _ = job.preview_frames(seam, cand, config.PREVIEW_SECONDS, opt,
                                                              method="opencv", size=config.PREVIEW_SIZE)
            except Exception:
                log.error("preview failed\n%s", traceback.format_exc())
                return None
        q = [cv2.IMWRITE_JPEG_QUALITY, config.PREVIEW_JPEG_QUALITY]
        data = [base64.b64encode(cv2.imencode(".jpg", f, q)[1].tobytes()).decode("ascii") for f in frames]
        return {"seam": seam, "idx": idx, "frames": data, "seam_at": seam_at, "fps": float(job.fps),
                "color": opt["color"], "align": opt["align"], "morph": opt["morph"]}

    # ------------------------------------------------------------ 이어 붙이기
    def render(self):
        with self._lock:
            if not self.state()["can_render"]:
                return False
            self.busy, self.progress, self.message = "render", 0.0, "준비 중"
            self._cancel.clear()
            choices = [s["cands"][s["chosen"]] for s in self.seams]
            options = [{"color": s["color"], "align": s["align"], "morph": s["morph"]} for s in self.seams]
            job = self.job
        threading.Thread(target=self._render, args=(job, choices, options), daemon=True, name="render").start()
        self._emit("busy")
        return True

    def _render(self, job, choices, options):
        t = time.time()
        try:
            method = "rife" if self.rife else "opencv"
            out, info = job.render(choices, options, progress=self._progress, method=method, cancel=self._cancel)
            log.info("render %.1fs %s %s", time.time() - t, out, info)
            with self._lock:
                self.result = out
            self._finish(None, path=out)
        except Cancelled:
            self._finish("이어 붙이기를 중지했어요.", error=False)
        except VideoError as e:
            self._finish(str(e))
        except Exception:
            log.error("render failed\n%s", traceback.format_exc())
            self._finish("이어 붙이는 중에 문제가 생겼어요. 정보 > 기록 파일을 보내 주시면 원인을 찾아볼게요.")

    def stop(self):
        self._cancel.set()
        return True

    # ------------------------------------------------------------ 마지막 프레임·끝부분
    def save_last_frame(self, vid):
        return self._extra(vid, "lastframe")

    def save_tail(self, vid):
        return self._extra(vid, "tail")

    def _extra(self, vid, kind):
        with self._lock:
            v = next((x for x in self.videos if x["id"] == vid), None)
            if v is None or v["status"] != "ready" or v.get("busy"):
                return False
            v["busy"] = kind
        self._emit("list")

        def work():
            try:
                path = extras.save_last_frame(v["path"]) if kind == "lastframe" else extras.save_tail(v["path"])
                v["busy"] = None
                self._emit("saved", path=path, message=f"{os.path.basename(path)} 저장했어요.")
            except Exception as e:
                log.error("%s failed\n%s", kind, traceback.format_exc())
                v["busy"] = None
                self._emit("notice", message=str(e) if isinstance(e, VideoError) else "저장하지 못했어요.",
                           error=True)
            self._emit("list")

        threading.Thread(target=work, daemon=True, name=kind).start()
        return True

    def close(self):
        self._cancel.set()

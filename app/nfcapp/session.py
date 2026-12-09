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
    s.set_trim(id, {"start": 0.5, "end": 9.0, "cuts": [[3.0, 3.5]]})   # 자르기 (초 단위)
    s.trim_frames(id)             # 자르기 창에 쓸 작은 프레임 전부

    s.set_mode("color")           # 색감만 맞추기 화면 (목록은 따로)
    s.cm_add([...]); s.cm_set_ref(id); s.cm_set_strength(id, 80)
    s.cm_analyze(); s.cm_preview(id, 0.5); s.cm_render()

목록이 바뀌면(추가·삭제·순서·자르기) 찾아 둔 후보는 버린다.
"""
import base64
import itertools
import os
import threading
import time
import traceback

import cv2

import numpy as np

from nfc import cadence, colormatch, extras, morph
from nfc import io as nio
from nfc import trim as ntrim
from nfc.engine import CUT_MORPH, MORPH_LENS, OVERLAP_MAX, Job
from nfc.io import Cancelled, VideoError

from . import config, settings
from .log import get_logger

log = get_logger()
_ids = itertools.count(1)


def _video_dict(v):
    return {k: v.get(k) for k in ("id", "path", "name", "status", "message", "w", "h", "fps", "n",
                                  "duration", "size", "busy", "trim", "kept", "cad_type", "cad_label", "n24")}


def _jpeg(f, q):
    return base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()).decode("ascii")


def _kept_sec(v):
    """자르고 남는 길이(초). 자르지 않았으면 None."""
    if not v.get("trim") or v.get("status") != "ready":
        return None
    n, fps = _n24(v), cadence.OUT_FPS
    r = ntrim.kept_frames(v["trim"], n, fps)
    return round(sum(b - a + 1 for a, b in r) / fps, 3)


def _n24(v):
    """24fps 로 되돌린 뒤의 프레임 수 (이어 붙이기는 모두 24fps 로 다룬다)."""
    return v.get("n24") or max(1, round(v["n"] * cadence.OUT_FPS / v["fps"]))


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
        self.settings = settings.load()
        self.mode = "join"         # "join" 이어 붙이기 | "color" 색감만 맞추기
        self.cm_videos = []        # 색감만 맞추기 목록 (이어 붙이기 목록과 따로)
        self.cm_ref = None         # 기준 컷 id
        self.cm_strength = {}      # id -> 0~100
        self.cm_info = None        # 분석 결과 {id: info} (분석 전에는 None)
        self.cm_results = []       # 마지막으로 저장한 파일들
        self._cm_obj = {}          # id -> ColorMatch
        self._cm_src = {}          # id -> FrameSource (미리보기용)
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
            cm_ready = [v for v in self.cm_videos if v["status"] == "ready"]
            return {
                "mode": self.mode,
                "out_dir": self.settings.get("out_dir"),
                "cm": {"videos": [_video_dict(v) for v in self.cm_videos], "ref": self.cm_ref,
                       "strength": {str(k): v for k, v in self.cm_strength.items()},
                       "info": None if self.cm_info is None else {str(k): v for k, v in self.cm_info.items()},
                       "results": self.cm_results,
                       "can_analyze": self.busy is None and len(cm_ready) == len(self.cm_videos) >= 2,
                       "can_render": self.busy is None and self.cm_info is not None},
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
                        "color": s["color"], "align": s["align"], "morph": s["morph"],
                        "morph_len": s["morph_len"], "sharp": s["sharp"], "speed": s["speed"], "blend": s["blend"],
                        "blend_rec": s.get("blend_rec"), "hardcut": s.get("hardcut", False), "cands": s["cands"]})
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
        if self.mode == "color":
            return self.cm_add(paths)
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
                v = self._new_video(p)
                self.videos.append(v)
                added.append(v)
            if added:
                self._invalidate()
        if skipped:
            self._emit("notice", message=f"영상은 {config.MAX_VIDEOS}개까지 올릴 수 있어요. {skipped}개는 올리지 않았어요.",
                       error=True)
        for v in added:
            threading.Thread(target=self._probe, args=(v, True), daemon=True, name=f"probe-{v['id']}").start()
        self._emit("list")
        return [v["id"] for v in added]

    @staticmethod
    def _new_video(p):
        return {"id": next(_ids), "path": p, "name": os.path.basename(p), "status": "loading", "message": "",
                "size": os.path.getsize(p) if os.path.exists(p) else 0, "busy": None, "trim": None, "kept": None}

    def _probe(self, v, cad=False):
        """영상 정보 읽기. cad=True(이어 붙이기 목록)면 프레임 흐름도 검사해 24fps 로 되돌리는 방법을 정한다."""
        try:
            if os.path.splitext(v["path"])[1].lower() not in config.SUPPORTED_EXTENSIONS:
                raise VideoError("지원하지 않는 파일 형식이에요 (mp4, mov, m4v, mkv, webm).")
            i = nio.probe(v["path"])
            v.update(w=i["w"], h=i["h"], fps=float(i["fps"]), n=i["n"], duration=i["n"] / float(i["fps"]))
            if cad:
                v["message"] = "프레임 흐름 검사 중…"
                self._emit("list")
                plan = cadence.analyze(v["path"], i)
                v.update(_cad=plan, cad_type=plan["type"], cad_label=plan["label"], n24=plan["n_out"], message="")
                log.info("cadence %s: %s %d -> %d (interp %s)", v["name"], plan["type"], plan["n_in"],
                         plan["n_out"], plan.get("interpolated"))
            v["status"] = "ready"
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
            trims = [v.get("trim") for v in self.videos]
            cads = [v.get("_cad") for v in self.videos]
        threading.Thread(target=self._analyze, args=(paths, trims, cads), daemon=True, name="analyze").start()
        self._emit("busy")
        return True

    def _progress(self, label, f):
        self.message, self.progress = label, f
        now = time.time()
        if now - getattr(self, "_last_push", 0) > 0.25:
            self._last_push = now
            self._emit("progress")

    def _analyze(self, paths, trims, cads=None):
        t = time.time()
        try:
            job = Job(paths, trims, cads)
            seams = job.analyze(progress=self._progress, cancel=self._cancel)
            with self._lock:
                self.job = job
                self.seams = [{"cands": c, "chosen": 0, "color": True, "align": True, "morph": True,
                               "sharp": True, "speed": True, "blend": "auto", "blend_rec": None,
                               "morph_len": self._default_len(c[0]) if c else CUT_MORPH,
                               "hardcut": bool((job.kinds[k] or {}).get("hardcut"))}
                              for k, c in enumerate(seams)]
            log.info("seam kinds %s", job.kinds)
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
            kind = self.busy or "task"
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
            s["morph_len"] = self._default_len(s["cands"][idx])
            s["blend"], s["blend_rec"] = "auto", None
        self._emit("seams")
        return True

    @staticmethod
    def _default_len(c):
        return OVERLAP_MAX if c.get("kind") == "overlap" else CUT_MORPH

    def set_option(self, seam, key, value):
        with self._lock:
            if self.seams is None or key not in ("color", "align", "morph", "morph_len", "sharp", "speed", "blend") \
                    or self.busy == "render":
                return False
            if key == "morph_len":
                if float(value) not in MORPH_LENS:
                    return False
                self.seams[seam][key] = float(value)
            elif key == "blend":
                if value not in ("auto", "morph", "dissolve"):
                    return False
                self.seams[seam][key] = value
            else:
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
            opt = self._opt(s)
            job = self.job
        pair = cand.get("kind", "cut") == "cut" and opt["morph"]
        with self._preview_lock:
            try:
                if pair:     # 보통 후보: 모핑과 디졸브를 나란히 보여 준다
                    both, seam_at, info, ranges = job.preview_pair(seam, cand, config.PREVIEW_SECONDS, opt,
                                                                   method="opencv", size=config.PREVIEW_SIZE)
                    frames, frames2 = both["morph"], both["dissolve"]
                else:
                    frames, seam_at, info, ranges = job.preview_frames(seam, cand, config.PREVIEW_SECONDS, opt,
                                                                       method="opencv", size=config.PREVIEW_SIZE)
                    frames2 = None
            except Exception:
                log.error("preview failed\n%s", traceback.format_exc())
                return None
        q = [cv2.IMWRITE_JPEG_QUALITY, config.PREVIEW_JPEG_QUALITY]
        enc = lambda fs: [base64.b64encode(cv2.imencode(".jpg", f, q)[1].tobytes()).decode("ascii") for f in fs]
        data, data2 = enc(frames), (enc(frames2) if frames2 else None)
        rec = info.get("blend_rec")
        if pair:
            with self._lock:
                if self.seams is not None and self.seams[seam]["chosen"] == idx:
                    self.seams[seam]["blend_rec"] = rec
            self._emit("seams")
        audio = None
        try:
            raw = job.preview_audio(seam, ranges)
            audio = base64.b64encode(raw).decode("ascii") if raw else None
        except Exception:
            log.error("preview audio failed\n%s", traceback.format_exc())
        return {"seam": seam, "idx": idx, "frames": data, "frames2": data2, "seam_at": seam_at, "fps": float(job.fps),
                "color": opt["color"], "align": opt["align"], "morph": opt["morph"], "audio": audio,
                "rec": rec, "dissolve_frames": info.get("dissolve_frames"), "sharp": info.get("sharp"),
                "ramp": info.get("ramp")}

    @staticmethod
    def _opt(s):
        return {"color": s["color"], "align": s["align"], "morph": s["morph"], "morph_len": s["morph_len"],
                "sharp": s["sharp"], "speed": s["speed"], "blend": s["blend"]}

    # ------------------------------------------------------------ 이어 붙이기
    # ------------------------------------------------------------ 저장 폴더
    def set_out_dir(self, path):
        """이어 붙이기 결과를 저장할 폴더를 정하고 기억한다."""
        if not path or not os.path.isdir(path):
            return False
        with self._lock:
            self.settings["out_dir"] = os.path.abspath(path)
            settings.save(self.settings)
        self._emit("list")
        return True

    def _out_path(self, job):
        """저장할 파일 경로. 폴더를 고르지 않았으면 첫 영상과 같은 폴더."""
        d = self.settings.get("out_dir")
        if not d:
            return None
        stem = os.path.splitext(os.path.basename(job.paths[0]))[0]
        return nio.unique_path(os.path.join(d, f"{stem}_NoFrameCat.mp4"))

    def render(self):
        """저장 폴더가 없어졌으면 "need_dir" 을 돌려준다 (창에서 폴더를 다시 고르게 함)."""
        with self._lock:
            if not self.state()["can_render"]:
                return False
            d = self.settings.get("out_dir")
            if d and not os.path.isdir(d):
                self._emit("notice", message=f"저장 폴더를 찾을 수 없어요 ({d}). 저장할 폴더를 다시 골라 주세요.",
                           error=True)
                return "need_dir"
            self.busy, self.progress, self.message = "render", 0.0, "준비 중"
            self._cancel.clear()
            choices = [s["cands"][s["chosen"]] for s in self.seams]
            options = [self._opt(s) for s in self.seams]
            job = self.job
        threading.Thread(target=self._render, args=(job, choices, options), daemon=True, name="render").start()
        self._emit("busy")
        return True

    def _render(self, job, choices, options):
        t = time.time()
        try:
            method = "rife" if self.rife else "opencv"
            out, info = job.render(choices, options, out_path=self._out_path(job), progress=self._progress,
                                   method=method, cancel=self._cancel)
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

    # ------------------------------------------------------------ 자르기
    def set_trim(self, vid, trim):
        """자르기 정보(초 단위)를 정한다. None 이면 자르기를 없앤다."""
        with self._lock:
            if self.busy:
                return False
            v = next((x for x in self.videos if x["id"] == vid), None)
            if v is None or v["status"] != "ready":
                return False
            t = ntrim.normalize(trim)
            n24, f24 = _n24(v), cadence.OUT_FPS
            if t is not None and t["end"] is not None and t["end"] >= n24 / f24 - 0.5 / f24:
                t["end"] = None
                t = ntrim.normalize(t)
            if t is not None:
                kept = ntrim.kept_frames(t, n24, f24)
                if sum(b - a + 1 for a, b in kept) < max(2, round(f24 * 0.5)):
                    self._emit("notice", message="남는 부분이 너무 짧아요. 0.5초 이상 남겨 주세요.", error=True)
                    return False
            v["trim"] = t
            v["kept"] = _kept_sec(v)
            self._invalidate()
        self._emit("list")
        return True

    def trim_frames(self, vid):
        """자르기 창에서 쓸 작은 프레임 전부 (영상 자체의 초당 프레임 수 기준)."""
        v = next((x for x in self.videos if x["id"] == vid), None)
        if v is None or v["status"] != "ready":
            return None
        w = config.TRIM_WIDTH
        h = max(2, int(round(v["h"] * w / v["w"] / 2)) * 2)
        size = w * h * 3
        try:
            p = nio.run([nio.FFMPEG, "-v", "error", "-i", v["path"],
                         "-vf", f"scale={w}:{h}:flags=area,format=bgr24", "-fps_mode", "passthrough",
                         "-f", "rawvideo", "-"], capture_output=True)
            raw = p.stdout
            k = len(raw) // size
            # 이어 붙이기와 같은 24fps 시간축으로 (사이 프레임은 가까운 원래 프레임으로 보여 줌)
            plan = v.get("_cad")
            idx = [min(a if f < 0.5 else b, k - 1) for a, b, f in plan["map"]] if plan else list(range(k))
            jp = {}
            frames = []
            for i in idx:
                if i not in jp:
                    jp[i] = _jpeg(np.frombuffer(raw[i * size:(i + 1) * size], np.uint8).reshape(h, w, 3),
                                  config.TRIM_JPEG_QUALITY)
                frames.append(jp[i])
        except Exception:
            log.error("trim frames failed\n%s", traceback.format_exc())
            return None
        return {"id": vid, "name": v["name"], "fps": cadence.OUT_FPS, "n": len(frames), "w": w, "h": h,
                "frames": frames, "trim": v.get("trim")}

    # ------------------------------------------------------------ 화면 전환
    def set_mode(self, mode):
        with self._lock:
            if self.busy or mode not in ("join", "color"):
                return False
            self.mode = mode
        self._emit("mode")
        return True

    # ------------------------------------------------------------ 색감만 맞추기
    def _cm_invalidate(self):
        self.cm_info = None
        self.cm_results = []
        self._cm_obj = {}
        for s in self._cm_src.values():
            s.close()
        self._cm_src = {}

    def cm_add(self, paths):
        added, skipped = [], 0
        with self._lock:
            if self.busy:
                self._emit("notice", message="처리 중에는 목록을 바꿀 수 없어요.", error=True)
                return []
            for p in paths:
                if not p:
                    continue
                if len(self.cm_videos) >= config.MAX_VIDEOS:
                    skipped += 1
                    continue
                v = self._new_video(p)
                self.cm_videos.append(v)
                self.cm_strength[v["id"]] = 100
                added.append(v)
            if added:
                if self.cm_ref is None:
                    self.cm_ref = self.cm_videos[0]["id"]
                self._cm_invalidate()
        if skipped:
            self._emit("notice", message=f"컷은 {config.MAX_VIDEOS}개까지 올릴 수 있어요. {skipped}개는 올리지 않았어요.",
                       error=True)
        for v in added:
            threading.Thread(target=self._probe, args=(v,), daemon=True, name=f"probe-{v['id']}").start()
        self._emit("list")
        return [v["id"] for v in added]

    def cm_remove(self, vid):
        with self._lock:
            if self.busy:
                return False
            self.cm_videos = [v for v in self.cm_videos if v["id"] != vid]
            self.cm_strength.pop(vid, None)
            if self.cm_ref == vid:
                self.cm_ref = self.cm_videos[0]["id"] if self.cm_videos else None
            self._cm_invalidate()
        self._emit("list")
        return True

    def cm_set_ref(self, vid):
        with self._lock:
            if self.busy or not any(v["id"] == vid for v in self.cm_videos) or self.cm_ref == vid:
                return False
            self.cm_ref = vid
            self._cm_invalidate()
        self._emit("list")
        return True

    def cm_set_strength(self, vid, value):
        with self._lock:
            if self.busy == "cm_render" or vid not in self.cm_strength:
                return False
            self.cm_strength[vid] = int(min(max(round(value), 0), 100))
        self._emit("cm")
        return True

    def cm_analyze(self):
        with self._lock:
            if not self.state()["cm"]["can_analyze"]:
                return False
            self.busy, self.progress, self.message = "cm_analyze", 0.0, "컷 읽는 중"
            self._cm_invalidate()
            self._cancel.clear()
            ref = next(v for v in self.cm_videos if v["id"] == self.cm_ref)
            tgts = [v for v in self.cm_videos if v["id"] != self.cm_ref]
        threading.Thread(target=self._cm_analyze, args=(ref, tgts), daemon=True, name="cm_analyze").start()
        self._emit("busy")
        return True

    def _cm_analyze(self, ref, tgts):
        t = time.time()
        try:
            srcs = {ref["id"]: nio.FrameSource(ref["path"])}
            self._progress("기준 컷 장면 뽑는 중", 0.05)
            ref_frames = colormatch.sample(srcs[ref["id"]])
            objs, infos = {}, {}
            for i, v in enumerate(tgts):
                if self._cancel.is_set():
                    raise Cancelled()
                lo = 0.1 + 0.9 * i / len(tgts)
                self._progress(f"{v['name']} 색감 분석 중", lo)
                srcs[v["id"]] = nio.FrameSource(v["path"])
                objs[v["id"]] = colormatch.ColorMatch(ref_frames, colormatch.sample(srcs[v["id"]]), self._cancel)
                infos[v["id"]] = objs[v["id"]].info
            with self._lock:
                self._cm_src, self._cm_obj, self.cm_info = srcs, objs, infos
            log.info("cm analyze %.1fs %s", time.time() - t, infos)
            self._finish(None)
        except Cancelled:
            self._finish("색감 분석을 중지했어요.", error=False)
        except VideoError as e:
            self._finish(str(e))
        except Exception:
            log.error("cm analyze failed\n%s", traceback.format_exc())
            self._finish("색감을 분석하는 중에 문제가 생겼어요. 정보 > 기록 파일을 보내 주시면 원인을 찾아볼게요.")

    def cm_preview(self, vid, pos=0.5, strength=None):
        """맞출 컷의 pos(0~1) 위치 장면: 맞추기 전, 맞춘 뒤, 같은 위치의 기준 컷 장면 (JPEG base64)."""
        with self._lock:
            if self.cm_info is None or vid not in self._cm_obj or self.busy:
                return None
            cm, src, ref = self._cm_obj[vid], self._cm_src[vid], self._cm_src[self.cm_ref]
            s = self.cm_strength.get(vid, 100) if strength is None else strength
        pos = min(max(float(pos), 0.0), 1.0)
        with self._preview_lock:
            try:
                w = config.PREVIEW_SIZE[0]
                f = src.get(round(pos * src.last))
                r = ref.get(round(pos * ref.last))
                sz = lambda x: cv2.resize(x, (w, max(2, round(x.shape[0] * w / x.shape[1]))),
                                          interpolation=cv2.INTER_AREA)
                f, r = sz(f), sz(r)
                q = config.PREVIEW_JPEG_QUALITY
                return {"id": vid, "pos": pos, "strength": s, "before": _jpeg(f, q),
                        "after": _jpeg(cm.apply(f, s / 100.0), q), "ref": _jpeg(r, q)}
            except Exception:
                log.error("cm preview failed\n%s", traceback.format_exc())
                return None

    def cm_render(self):
        with self._lock:
            if not self.state()["cm"]["can_render"]:
                return False
            self.busy, self.progress, self.message = "cm_render", 0.0, "준비 중"
            self._cancel.clear()
            work = [(v, self._cm_obj[v["id"]], self.cm_strength.get(v["id"], 100))
                    for v in self.cm_videos if v["id"] in self._cm_obj]
        threading.Thread(target=self._cm_render, args=(work,), daemon=True, name="cm_render").start()
        self._emit("busy")
        return True

    def _cm_render(self, work):
        t = time.time()
        done = []
        try:
            for i, (v, cm, s) in enumerate(work):
                lo, hi = i / len(work), (i + 1) / len(work)
                self._progress(f"{v['name']} 저장 중", lo)
                cb = lambda f, lo=lo, hi=hi, name=v["name"]: self._progress(f"{name} 저장 중", lo + (hi - lo) * f)
                done.append(colormatch.render(v["path"], cm, s / 100.0, progress=cb, cancel=self._cancel))
            log.info("cm render %.1fs %s", time.time() - t, done)
            with self._lock:
                self.cm_results = done
            self._finish(None, paths=done)
        except Cancelled:
            with self._lock:
                self.cm_results = done
            self._finish("저장을 중지했어요." + (f" {len(done)}개는 저장했어요." if done else ""), error=False)
        except VideoError as e:
            self._finish(str(e))
        except Exception:
            log.error("cm render failed\n%s", traceback.format_exc())
            self._finish("저장하는 중에 문제가 생겼어요. 정보 > 기록 파일을 보내 주시면 원인을 찾아볼게요.")

    def close(self):
        self._cancel.set()

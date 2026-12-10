"""NO BGM CAT 창 프로그램. 바로가기 아이콘이 이 파일을 실행한다.

화면은 ui/index.html (홈페이지와 같은 HTML·CSS), 창은 운영체제 내장 웹 표시 엔진
(Windows: Edge WebView2, Mac: WKWebView)으로 띄운다.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config
from .jobs import JobQueue
from .log import get_logger

log = get_logger()
UI_DIR = Path(__file__).resolve().parent.parent / "ui"
ICON = Path(__file__).resolve().parent.parent / "assets" / "icon" / "NoBgmCat.ico"
APP_USER_MODEL_ID = "Cinelatte.NoBgmCat"

NOTICES = [
    {"name": "BandIt v2 (분리 모델)", "by": "Karn N. Watcharasupat, Chih-Wei Wu, Iroro Orife", "license": "코드 Apache 2.0 · 가중치 CC BY-SA 4.0"},
    {"name": "TIGER-DnR (분리 모델)", "by": "Mohan Xu, Kai Li, Guo Chen, Xiaolin Hu", "license": "코드 MIT · 가중치 Apache 2.0"},
    {"name": "FFmpeg (gyan.dev 빌드)", "by": "FFmpeg developers", "license": "GPL v3"},
    {"name": "PyTorch", "by": "PyTorch contributors", "license": "BSD"},
    {"name": "pywebview", "by": "Roman Sirokov and contributors", "license": "BSD"},
    {"name": "DeepFilterNet3 (잡음 제거)", "by": "Hendrik Schröter", "license": "MIT / Apache 2.0"},
    {"name": "Pretendard (글꼴)", "by": "Kil Hyung-jin (길형진)", "license": "SIL Open Font License 1.1"},
]


def reveal_in_folder(path: str) -> bool:
    """파일이 있는 폴더를 열고 그 파일을 선택한다."""
    p = Path(path)
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(p)] if p.exists() else ["explorer", str(p.parent)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(p)] if p.exists() else ["open", str(p.parent)])
        else:
            subprocess.Popen(["xdg-open", str(p.parent)])
        return True
    except OSError:
        log.exception("reveal failed %s", path)
        return False


class Api:
    """화면(JavaScript)에서 window.pywebview.api.이름() 으로 부르는 기능들."""

    def __init__(self, queue: JobQueue, on_event=lambda e: None):
        self._q = queue
        self._window = None
        self._on_event = on_event
        self._ed = None
        self._ls = None
        self.force_close = False

    def _editor(self):
        if self._ed is None:
            from .editor import Editor      # numpy 를 불러오므로 편집 탭을 처음 쓸 때만
            self._ed = Editor(on_event=self._on_event)
        return self._ed

    def _set_window(self, w):
        self._window = w

    def state(self):
        return {"jobs": self._q.list(), "summary": self._q.summary(), "settings": dict(self._q.settings)}

    def set_settings(self, new):
        """'처리 설정' (voice / denoise / loud). 그다음 처리(시작·더 강하게·소리 저장)부터 적용."""
        return self._q.set_settings(new or {})

    def pick_files(self):
        import webview
        try:
            paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                    file_types=config.FILE_DIALOG_TYPES)
        except Exception:
            log.exception("file dialog failed")   # 오류가 실행 기록에 남도록
            raise
        return self._q.add(list(paths)) if paths else []

    def add_paths(self, paths):
        try:
            return self._q.add([p for p in paths if p])
        except Exception:
            log.exception("add_paths failed")
            raise

    def start(self):
        self._q.start()
        return True

    def stop(self):
        self._q.stop()
        return True

    def remove(self, job_id):
        return self._q.remove(int(job_id))

    def strong(self, job_id):
        return self._q.strong(int(job_id))

    def save_audio(self, job_id, which, fmt):
        return self._q.save_audio(int(job_id), which, fmt)

    def open_result(self, job_id, which="default"):
        j = next((x for x in self._q.list() if x["id"] == int(job_id)), None)
        if not j:
            return False
        path = j["output_strong"] if which == "strong" and j["output_strong"] else j["output"]
        if path and not os.path.exists(path):      # 아직 저장 전이면 원본 폴더를 연다
            path = j["path"]
        return reveal_in_folder(path) if path else False

    # ------------------------------------------------ 결과 저장 (들어본 뒤)
    def save(self, job_id, which="both"):
        return self._q.save(int(job_id), which)

    def save_all(self):
        return self._q.save_all()

    def close_app(self, save_first=False):
        """저장하지 않은 결과가 있을 때 닫기 확인 창에서 고른 대로 닫는다."""
        if save_first:
            self._q.stop()
            self._q.save_all(wait=True)
        self.force_close = True
        if self._window is not None:
            threading.Thread(target=self._window.destroy, daemon=True).start()
        return True

    # ------------------------------------------------ 듣기
    def _listener(self):
        if self._ls is None:
            from .editor import Listener      # numpy 를 불러오므로 처음 쓸 때만
            self._ls = Listener()
        return self._ls

    def listen_open(self, job_id):
        job = self._q.jobs.get(int(job_id))
        if job is None:
            return None
        paths = {"orig": str(job.path), "default": job.play_path("default") if job.output else None,
                 "strong": job.play_path("strong") if job.output_strong else None}
        try:
            return self._listener().open(job.id, paths)
        except Exception as e:
            log.exception("listen open failed")
            return {"error": getattr(e, "message", "소리를 불러오지 못했어요.")}

    def listen_audio(self, job_id, which, start, n):
        return self._listener().audio(int(job_id), which, start, n)

    def reveal(self, path):
        return reveal_in_folder(path)

    # ------------------------------------------------ 편집 탭
    def ed_pick(self):
        import webview
        try:
            paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                    file_types=config.EDIT_DIALOG_TYPES)
        except Exception:
            log.exception("edit file dialog failed")
            raise
        return self._editor().add(list(paths)) if paths else 0

    def ed_add(self, paths):
        return self._editor().add([p for p in (paths or []) if p])

    def ed_peaks(self, sid, s0, s1, bucket):
        return self._editor().peaks(sid, s0, s1, bucket)

    def ed_audio(self, clips, xf, start, n):
        return self._editor().audio(clips, xf, start, n)

    def ed_save(self, clips, xf, fmt):
        return self._editor().save(clips, xf, fmt)

    def ed_set_fills(self, fills):
        return self._editor().set_fills(fills)

    def ed_save_video(self):
        return self._editor().save_video()

    def ed_clear(self):
        return self._editor().clear() if self._ed is not None else True

    def open_logs(self):
        d = config.logs_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = d / "NoBgmCat.log"
        return reveal_in_folder(str(f if f.exists() else d))

    def info(self):
        from . import device as devmod     # PyTorch 를 불러오므로 필요할 때만
        d = devmod.describe()
        gpu = d.get("gpu") and f'{d["gpu"]} ({d["gpu_memory_gb"]}GB)' or ("Apple 칩" if d.get("mps") else "찾지 못함")
        return {"rows": [["버전", config.APP_VERSION], ["그래픽카드", gpu], ["프로그램 폴더", str(config.app_dir())],
                         ["결과 저장", "들어본 뒤 '저장'을 누르면 원본과 같은 폴더에 · 원본이름_NoBgmCat (+ _strong _voice _clean _loud)"],
                         ["처리 설정", "대사만 남기기 _voice · 녹음 잡음 제거 _clean · 원래 음량으로 키우기 _loud (최대 +12dB)"],
                         ["편집 저장", "소리: 첫 조각 파일과 같은 폴더 · 원본이름_edit (MP3 320kbps · WAV) / 영상: 원본이름_fill (화면 그대로)"]],
                "notices": NOTICES}


def main():
    import webview
    from webview.dom import DOMEventHandler

    window_holder = {}

    def push(event):
        w = window_holder.get("w")
        if w is not None:
            try:
                w.evaluate_js("window.nbc && window.nbc.onEvent(%s)" % json.dumps(event, ensure_ascii=False))
            except Exception:
                log.exception("push failed")

    import shutil
    shutil.rmtree(config.cache_dir(), ignore_errors=True)   # 지난번에 비정상 종료됐을 때 남은 판단 결과 정리
    queue = JobQueue(on_event=push)
    api = Api(queue, on_event=push)
    window = webview.create_window(config.APP_NAME, url=str(UI_DIR / "index.html"), js_api=api,
                                   width=1040, height=680, min_size=(980, 620), background_color="#FFFFFF",
                                   text_select=False, zoomable=False)
    window_holder["w"] = window
    api._set_window(window)

    def on_closing():
        if api.force_close:
            threading.Thread(target=queue.close, daemon=True).start()
            return True
        n = queue.unsaved_count()
        if n:     # 화면에서 '취소 / 저장하지 않고 닫기 / 모두 저장하고 닫기' 를 고르게 한다
            # closing 은 창(UI) 스레드에서 불리므로 여기서 evaluate_js 를 부르면 멈춘다 → 다른 스레드에서 보낸다
            ev = {"type": "confirm_close", "count": n, "running": queue.summary()["running"]}
            threading.Thread(target=push, args=(ev,), daemon=True).start()
            return False
        if queue.summary()["running"]:
            ok = window.create_confirmation_dialog(config.APP_NAME, "처리 중인 영상이 있어요. 중지하고 닫을까요?")
            if not ok:
                return False
        threading.Thread(target=queue.close, daemon=True).start()
        return True

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:   # 지금 보고 있는 탭(영상 목록 / 편집)에 따라 화면이 넣을 곳을 정한다
            push({"type": "dropped", "paths": paths})

    def bind(w):
        w.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)

    window.events.closing += on_closing
    if sys.platform == "win32":
        # 작업 표시줄에서 python 아이콘이 아니라 NO BGM CAT 아이콘으로 보이게 한다
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            log.exception("AppUserModelID failed")
    log.info("start %s", config.APP_VERSION)

    def warm_up():
        """창이 뜬 뒤 PyTorch 를 뒤에서 불러 둔다 (창을 먼저 띄우려고 시작할 때는 불러오지 않음)."""
        try:
            t0 = time.time()
            from . import device as devmod
            log.info("torch ready in %.1fs %s", time.time() - t0, devmod.describe())
        except Exception:
            log.exception("warm up failed")

    def on_shown():
        threading.Thread(target=warm_up, name="warmup", daemon=True).start()

    window.events.shown += on_shown
    webview.start(bind, window, gui="edgechromium" if sys.platform == "win32" else None, debug=False,
                  icon=str(ICON) if ICON.exists() else None)
    queue.close(timeout=10)


if __name__ == "__main__":
    main()

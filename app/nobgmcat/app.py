"""NO BGM CAT 창 프로그램. 바로가기 아이콘이 이 파일을 실행한다.

화면은 ui/index.html (홈페이지와 같은 HTML·CSS), 창은 운영체제 내장 웹 표시 엔진
(Windows: Edge WebView2, Mac: WKWebView)으로 띄운다.
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from . import config, device as devmod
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

    def __init__(self, queue: JobQueue):
        self._q = queue
        self._window = None

    def _set_window(self, w):
        self._window = w

    def state(self):
        return {"jobs": self._q.list(), "summary": self._q.summary(), "loud": self._q.loud}

    def set_loud(self, on):
        """'원래 음량으로 키우기' 선택 칸. 그다음 처리(시작·더 강하게·소리 저장)부터 적용."""
        self._q.loud = bool(on)
        return self._q.loud

    def pick_files(self):
        import webview
        exts = ";".join("*" + e for e in config.SUPPORTED_EXTENSIONS)
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                file_types=(f"영상 파일 ({exts})", "모든 파일 (*.*)"))
        return self._q.add(list(paths)) if paths else []

    def add_paths(self, paths):
        return self._q.add([p for p in paths if p])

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
        return reveal_in_folder(path) if path else False

    def reveal(self, path):
        return reveal_in_folder(path)

    def open_logs(self):
        d = config.logs_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = d / "NoBgmCat.log"
        return reveal_in_folder(str(f if f.exists() else d))

    def info(self):
        d = devmod.describe()
        gpu = d.get("gpu") and f'{d["gpu"]} ({d["gpu_memory_gb"]}GB)' or ("Apple 칩" if d.get("mps") else "찾지 못함")
        return {"rows": [["버전", config.APP_VERSION], ["그래픽카드", gpu], ["프로그램 폴더", str(config.app_dir())],
                         ["결과 저장", "원본과 같은 폴더 · 원본이름_NoBgmCat / _NoBgmCat_strong"],
                         ["원래 음량으로 키우기", "켜면 원본 음량까지 키움 (최대 +12dB) · 이름 뒤에 _loud"]],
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
    api = Api(queue)
    window = webview.create_window(config.APP_NAME, url=str(UI_DIR / "index.html"), js_api=api,
                                   width=1040, height=680, min_size=(980, 620), background_color="#FFFFFF",
                                   text_select=False, zoomable=False)
    window_holder["w"] = window
    api._set_window(window)

    def on_closing():
        if queue.summary()["running"]:
            ok = window.create_confirmation_dialog(config.APP_NAME, "처리 중인 영상이 있어요. 중지하고 닫을까요?")
            if not ok:
                return False
        threading.Thread(target=queue.close, daemon=True).start()
        return True

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            queue.add(paths)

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
    log.info("start %s %s", config.APP_VERSION, devmod.describe())
    webview.start(bind, window, gui="edgechromium" if sys.platform == "win32" else None, debug=False,
                  icon=str(ICON) if ICON.exists() else None)
    queue.close(timeout=10)


if __name__ == "__main__":
    main()

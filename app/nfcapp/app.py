"""NO FRAME CAT 창 프로그램. 바로가기 아이콘이 이 파일을 실행한다.

화면은 ui/index.html (NO BGM CAT 과 같은 HTML·CSS 구조), 창은 운영체제 내장 웹 표시 엔진
(Windows: Edge WebView2, Mac: WKWebView)으로 띄운다.
"""
import os
import json
import subprocess
import sys
import threading
from pathlib import Path

from . import config
from .log import get_logger
from .session import Session

log = get_logger()
UI_DIR = Path(__file__).resolve().parent.parent / "ui"
ICON = Path(__file__).resolve().parent.parent / "assets" / "icon" / "NoFrameCat.ico"
APP_USER_MODEL_ID = "Cinelatte.NoFrameCat"

NOTICES = [
    {"name": "RIFE v4.6 (보간 모델)", "by": "Zhewei Huang, Tianyuan Zhang, Wen Heng, Boxin Shi, Shuchang Zhou", "license": "MIT"},
    {"name": "rife-ncnn-vulkan", "by": "nihui", "license": "MIT"},
    {"name": "FFmpeg", "by": "FFmpeg developers", "license": "GPL v3"},
    {"name": "OpenCV", "by": "OpenCV team", "license": "Apache 2.0"},
    {"name": "NumPy", "by": "NumPy developers", "license": "BSD"},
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

    def __init__(self, session: Session):
        self._s = session
        self._window = None

    def _set_window(self, w):
        self._window = w

    def state(self):
        return self._s.state()

    def pick_files(self):
        import webview
        exts = ";".join("*" + e for e in config.SUPPORTED_EXTENSIONS)
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                file_types=(f"영상 파일 ({exts})", "모든 파일 (*.*)"))
        return self._s.add(list(paths)) if paths else []

    def pick_out_dir(self):
        """저장 폴더 고르기. 기억해 둔 폴더(없으면 첫 영상 폴더)에서 창을 연다."""
        import webview
        st = self._s.state()
        start = st.get("out_dir")
        if not start or not os.path.isdir(start):
            start = os.path.dirname(st["videos"][0]["path"]) if st["videos"] else ""
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
        if not res:
            return False
        path = res[0] if isinstance(res, (list, tuple)) else res
        return self._s.set_out_dir(path)

    def set_out_dir(self, path):
        return self._s.set_out_dir(str(path))

    def add_paths(self, paths):
        return self._s.add([p for p in paths if p])

    def remove(self, vid):
        return self._s.remove(int(vid))

    def move(self, vid, delta):
        return self._s.move(int(vid), int(delta))

    def analyze(self):
        return self._s.analyze()

    def choose(self, seam, idx):
        return self._s.choose(int(seam), int(idx))

    def set_option(self, seam, key, value):
        key = str(key)
        if key == "morph_len":
            value = float(value)
        elif key == "blend":
            value = str(value)
        else:
            value = bool(value)
        return self._s.set_option(int(seam), key, value)

    def preview(self, seam, idx):
        return self._s.preview(int(seam), int(idx))

    def render(self):
        return self._s.render()

    def stop(self):
        return self._s.stop()

    def save_last_frame(self, vid):
        return self._s.save_last_frame(int(vid))

    def save_tail(self, vid):
        return self._s.save_tail(int(vid))

    def set_trim(self, vid, trim):
        return self._s.set_trim(int(vid), trim)

    def trim_frames(self, vid):
        return self._s.trim_frames(int(vid))

    def set_mode(self, mode):
        return self._s.set_mode(str(mode))

    def cm_remove(self, vid):
        return self._s.cm_remove(int(vid))

    def cm_set_ref(self, vid):
        return self._s.cm_set_ref(int(vid))

    def cm_set_strength(self, vid, value):
        return self._s.cm_set_strength(int(vid), float(value))

    def cm_analyze(self):
        return self._s.cm_analyze()

    def cm_preview(self, vid, pos, strength=None):
        return self._s.cm_preview(int(vid), float(pos), None if strength is None else float(strength))

    def cm_render(self):
        return self._s.cm_render()

    def reveal(self, path):
        return reveal_in_folder(path)

    def open_logs(self):
        d = config.logs_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = d / "NoFrameCat.log"
        return reveal_in_folder(str(f if f.exists() else d))

    def info(self):
        return {"rows": [["버전", config.APP_VERSION],
                         ["보간", "RIFE v4.6" if self._s.rife else "대체 방식 (RIFE 를 찾지 못함)"],
                         ["프로그램 폴더", str(config.app_dir())],
                         ["색감 맞춤", "3D 색 지도 (이음매에서 만들어 뒤 영상 전체에 적용)"],
                         ["결과 저장", "고른 저장 폴더 (고르지 않으면 첫 번째 영상과 같은 폴더) · 첫영상이름_NoFrameCat"],
                         ["초당 프레임", "24fps 로 저장 (30fps 로 바뀐 영상은 복사 프레임을 빼거나 간격을 고르게 맞춰 되돌림)"],
                         ["속도 맞춤", "이음매 앞뒤 움직임 속도 차이가 크면 0.5~1초에 걸쳐 서서히 맞춤"],
                         ["질감 맞춤", "선명도를 이음매에서 앞 영상에 맞추고 2초에 걸쳐 원래대로 · 모핑/디졸브(4~6프레임) 추천"],
                         ["이음매 종류", "멈춘 구간 겹치기(보간 최대 1초) · 하드컷은 그대로 잇기 + 색감만 맞춤"],
                         ["자르기", "1프레임 단위 · 앞·끝과 중간 여러 구간 (원본은 그대로)"],
                         ["색감만 맞추기", "원본과 같은 폴더 · 원본이름_ColorMatch (기준 컷은 저장하지 않음)"],
                         ["마지막 프레임", "원본과 같은 폴더 · 원본이름_lastframe.png"],
                         ["끝부분", "원본과 같은 폴더 · 원본이름_tail.mp4 (마지막 2초)"]],
                "notices": NOTICES}


def main():
    import webview
    from webview.dom import DOMEventHandler

    holder = {}

    def push(event):
        w = holder.get("w")
        if w is not None:
            try:
                w.evaluate_js("window.nfc && window.nfc.onEvent(%s)" % json.dumps(event, ensure_ascii=False))
            except Exception:
                log.exception("push failed")

    session = Session(on_event=push)
    api = Api(session)
    window = webview.create_window(config.APP_NAME, url=str(UI_DIR / "index.html"), js_api=api,
                                   width=1040, height=680, min_size=(980, 620), background_color="#FFFFFF",
                                   text_select=False, zoomable=False)
    holder["w"] = window
    api._set_window(window)

    def on_closing():
        if session.state()["busy"]:
            ok = window.create_confirmation_dialog(config.APP_NAME, "처리 중이에요. 중지하고 닫을까요?")
            if not ok:
                return False
        threading.Thread(target=session.close, daemon=True).start()
        return True

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            session.add(paths)

    def bind(w):
        w.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)

    window.events.closing += on_closing
    if sys.platform == "win32":
        # 작업 표시줄에서 python 아이콘이 아니라 NO FRAME CAT 아이콘으로 보이게 한다
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            log.exception("AppUserModelID failed")
    log.info("start %s rife=%s", config.APP_VERSION, session.rife)
    webview.start(bind, window, gui="edgechromium" if sys.platform == "win32" else None, debug=False,
                  icon=str(ICON) if ICON.exists() else None)
    session.close()


if __name__ == "__main__":
    main()

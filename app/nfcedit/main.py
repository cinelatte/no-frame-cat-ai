"""NO FRAME CAT 편집 프로그램 창.

화면은 ui2/index.html. 창이 뜬 뒤 재생 엔진(libmpv)을 준비해 '원본' 칸에 끼워 넣는다.
재생 엔진이 없거나 실패해도 편집은 된다 (재생 화면만 비어 있음).
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
UI = APP / "ui2" / "index.html"
UI_CL = APP / "ui2" / "checklist.html"     # 컷 체크리스트 창
ICON = APP / "assets" / "icon" / "NoFrameCat.ico"
VIDEO_TYPES = "영상 소리 이미지 (*.mp4;*.mov;*.mkv;*.webm;*.m4v;*.avi;*.wav;*.mp3;*.m4a;*.aac;*.flac;*.png;*.jpg;*.jpeg;*.webp;*.bmp)"


def data_dir():
    env = os.environ.get("NFC_DATA")
    if env:
        return env
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "NoFrameCat", "editor")


def main():
    import webview
    from webview.dom import DOMEventHandler

    from . import mpvload
    from .api import Api
    from .player import MpvViewer, WinHost

    holder = {}

    def push(e):
        js = "window.nfc && window.nfc.onEvent(%s)" % json.dumps(e, ensure_ascii=False)
        for w in (holder.get("w"), holder.get("cl")):          # 편집 창과 컷 체크리스트 창 모두
            if w is not None:
                try:
                    w.evaluate_js(js)
                except Exception:       # noqa: BLE001
                    pass

    class ChecklistWin:
        """컷 체크리스트 창: 보통 창(편집 창 위에 늘 떠 있지 않음). 닫기(✕)는 숨기기 — 고친 칸은 그대로 남는다.
        위치·크기를 기억해 다음에도 같은 자리에 연다."""
        def __init__(self):
            self.open, self.quitting = False, False

        def is_open(self):
            return self.open

        def _geom(self):
            w = holder.get("cl")
            try:
                g = {"x": int(w.x), "y": int(w.y), "w": int(w.width), "h": int(w.height)}
                if g["w"] > 200 and g["h"] > 150:
                    api._settings["cl_geom"] = g
                    api._save_settings()
            except Exception:       # noqa: BLE001
                pass

        def show(self):
            w = holder.get("cl")
            if w is None:
                g = api._settings.get("cl_geom") or {}
                kw = {"x": g["x"], "y": g["y"]} if "x" in g and "y" in g else {}
                w = webview.create_window("컷 체크리스트 — NO FRAME CAT", url=str(UI_CL), js_api=api,
                                          width=g.get("w", 1100), height=g.get("h", 560), min_size=(640, 340),
                                          background_color="#141518", text_select=False, zoomable=False, **kw)
                holder["cl"] = w

                def closing():
                    if self.quitting:
                        return True
                    self._geom()
                    self.open = False
                    try:
                        w.hide()
                    except Exception:   # noqa: BLE001
                        pass
                    api._cl_closed()
                    return False                     # 닫지 않고 숨긴다
                w.events.closing += closing
            else:
                try:
                    w.show()
                    w.restore()
                except Exception:       # noqa: BLE001
                    pass
            self.open = True

        def hide(self):
            w = holder.get("cl")
            if w is not None:
                self._geom()
                try:
                    w.hide()
                except Exception:       # noqa: BLE001
                    pass
            self.open = False

        def destroy(self):
            self.quitting = True
            w = holder.get("cl")
            if w is not None:
                self._geom()
                try:
                    w.destroy()
                except Exception:       # noqa: BLE001
                    pass

    class Dialogs:
        def open_files(self, start, multiple=True):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "", allow_multiple=multiple,
                                               file_types=(VIDEO_TYPES, "모든 파일 (*.*)"))
            return list(r) if r else None

        def open_project(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "",
                                               file_types=("NO FRAME CAT 프로젝트 (*.nfcp)",))
            return r[0] if r else None

        def pick_folder(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
            return (r[0] if isinstance(r, (list, tuple)) else r) if r else None

        def save_file(self, start, name, kind):
            types = {"mp4": "MP4 영상 (*.mp4)", "wav": "WAV 소리 (*.wav)", "mp3": "MP3 소리 (*.mp3)",
                     "mov": "MOV 영상 (*.mov)", "mkv": "MKV 영상 (*.mkv)", "webm": "WebM 영상 (*.webm)", "m4v": "M4V 영상 (*.m4v)"}
            r = holder["w"].create_file_dialog(webview.FileDialog.SAVE, directory=start or "",
                                               save_filename=f"{name}.{kind}", file_types=(types.get(kind, "모든 파일 (*.*)"),))
            if not r:
                return None
            return r if isinstance(r, str) else r[0]

        def save_project(self, start, name):
            r = holder["w"].create_file_dialog(webview.FileDialog.SAVE, directory=start or "",
                                               save_filename=f"{name}.nfcp",
                                               file_types=("NO FRAME CAT 프로젝트 (*.nfcp)",))
            if not r:
                return None
            return r if isinstance(r, str) else r[0]

    data = data_dir()
    api = Api(data, notify=push, dialogs=Dialogs())
    import inspect
    extra = {"maximized": True} if "maximized" in inspect.signature(webview.create_window).parameters else {}
    window = webview.create_window("NO FRAME CAT", url=str(UI), js_api=api, width=1440, height=900,
                                   min_size=(1100, 700), background_color="#141518", text_select=False, zoomable=False,
                                   **extra)
    holder["w"] = window
    clwin = ChecklistWin()
    api._clwin = clwin

    def on_closing():
        if api._ed.history.dirty:
            ok = window.create_confirmation_dialog(
                "NO FRAME CAT", "저장하지 않은 편집이 있습니다. 그래도 닫을까요?\n"
                                "(자동 저장본을 남겨 두어, 다음에 열 때 이어서 할 수 있습니다)")
            if not ok:
                return False
        clwin.destroy()
        api._close()
        return True

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            r = api.import_media(paths)
            push({"type": "refresh"})
            if r.get("added"):
                push({"type": "status", "text": f"영상 {r['added']}개를 불러왔습니다"})

    def start_player():
        try:
            window.events.shown.wait(15)
        except Exception:       # noqa: BLE001
            pass
        if not extra:                       # 옛 pywebview: 뜬 뒤 최대화
            try:
                window.maximize()
            except Exception:   # noqa: BLE001
                pass
        log = api._log
        try:
            folder = os.path.join(data, "libmpv")
            log.info("재생 엔진 준비 시작")
            mpvload.ensure(folder, say=lambda t: push({"type": "status", "text": t}))
            mpv = mpvload.load(folder, say=lambda t: push({"type": "status", "text": t}))
            host = WinHost(window)
            viewer = MpvViewer(mpv, host, "view", api._on_view_event, os.path.join(data, "cache"),
                               api._ed.timeline.frame, log=log)
            api._cmp_maker = lambda: MpvViewer(mpv, host, "cmp", lambda e: None, os.path.join(data, "cache"),
                                               api._ed.timeline.frame, log=log)
            api._attach_viewer(viewer)
            api._set_engine("준비됨", viewer.p.mpv_version)
            push({"type": "layout"})
        except Exception as e:      # noqa: BLE001
            log.exception("재생 엔진 준비 실패")
            api._set_engine("오류", str(e))
            push({"type": "error", "text": f"재생 화면을 준비하지 못했습니다 (편집은 할 수 있습니다): {e}"})

    def bind(w):
        w.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)
        threading.Thread(target=start_player, daemon=True).start()

    window.events.closing += on_closing
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Cinelatte.NoFrameCat.Editor")
        except Exception:       # noqa: BLE001
            pass
    webview.start(bind, window, gui="edgechromium" if sys.platform == "win32" else None, debug=False,
                  icon=str(ICON) if ICON.exists() else None)


if __name__ == "__main__":
    main()

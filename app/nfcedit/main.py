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

from . import BUILD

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
        ws = [holder.get("w")]
        if clwin.ready:                                          # 컷 체크리스트 창: 다 뜬 뒤에만, 닫히는 중이면 보내지 않음
            ws.append(holder.get("cl"))
        for w in ws:
            if w is not None:
                try:
                    w.evaluate_js(js)
                except Exception:       # noqa: BLE001
                    pass

    def later(fn, *a):
        """창 이벤트(닫기·옮기기…) 안에서는 창을 건드리거나 알림을 보내지 않는다 — 화면 줄기를 붙잡아 두 창이 멈춘다.
        따로 줄기를 띄워 이벤트가 끝난 뒤에 한다."""
        threading.Thread(target=fn, args=a, daemon=True).start()

    class ChecklistWin:
        """컷 체크리스트 창: 보통 창(편집 창 위에 늘 떠 있지 않음). ✕는 창을 아주 닫는다 — 버튼이나 분석 끝에 새로 띄운다.
        고친 칸은 Api가 기억해 두었다가 다시 열 때 채운다. 위치·크기는 옮기거나 바꿀 때마다 기억한다.
        '－'로 내려 둔 창은 버튼을 누르면 다시 앞으로."""
        def __init__(self):
            self.alive, self.ready, self.mini, self.quitting = False, False, False, False

        def is_open(self):
            return self.alive

        def _moved(self, x, y):
            if self.mini or x <= -30000 or y <= -30000:          # 내려 둔 창의 자리(-32000)는 기억하지 않음
                return
            g = dict(api._settings.get("cl_geom") or {})
            g.update(x=int(x), y=int(y))
            api._settings["cl_geom"] = g

        def _resized(self, w, h):
            if self.mini or w < 200 or h < 150:
                return
            g = dict(api._settings.get("cl_geom") or {})
            g.update(w=int(w), h=int(h))
            api._settings["cl_geom"] = g

        def show(self):
            w = holder.get("cl")
            if w is not None and self.alive:
                if self.mini:                                    # 내려 둔 창 → 다시 앞으로
                    try:
                        w.restore()
                    except Exception:   # noqa: BLE001
                        pass
                    self.mini = False
                try:                                             # 편집 창에 가려져 있으면 앞으로
                    w.on_top = True
                    w.on_top = False
                except Exception:       # noqa: BLE001
                    pass
                return False                                     # 이미 떠 있던 창
            g = api._settings.get("cl_geom") or {}
            kw = {"x": g["x"], "y": g["y"]} if "x" in g and "y" in g else {}
            w = webview.create_window("컷 체크리스트 — NO FRAME CAT", url=str(UI_CL), js_api=api,
                                      width=g.get("w", 1100), height=g.get("h", 560), min_size=(640, 340),
                                      background_color="#141518", text_select=False, zoomable=False, **kw)
            holder["cl"] = w
            self.alive, self.ready, self.mini = True, False, False

            def loaded():
                if holder.get("cl") is w and self.alive:
                    self.ready = True

            def closing():                                       # 아무 일도 하지 않고 바로 닫히게 (알림은 닫힌 뒤에)
                self.ready = False
                return True

            def closed():
                if holder.get("cl") is w:
                    holder["cl"] = None
                    self.alive, self.ready, self.mini = False, False, False
                    if not self.quitting:
                        later(self._after_close)

            def minimized():
                self.mini = True

            def restored():
                self.mini = False

            ev = w.events
            ev.loaded += loaded
            ev.closing += closing
            ev.closed += closed
            for name, fn in (("moved", self._moved), ("resized", self._resized),        # 옛 pywebview에 없으면 건너뜀
                             ("minimized", minimized), ("restored", restored), ("maximized", restored)):
                e = getattr(ev, name, None)
                if e is not None:
                    e += fn
            return True                                          # 새로 띄움

        def _after_close(self):
            try:
                api._save_settings()
            except Exception:           # noqa: BLE001
                pass
            api._cl_closed()

        def hide(self):                                          # 버튼으로 끄기 = 창 닫기
            w = holder.get("cl")
            if w is not None and self.alive:
                try:
                    w.destroy()
                except Exception:       # noqa: BLE001
                    pass

        def destroy(self):                                       # 프로그램을 끌 때
            self.quitting = True
            w = holder.get("cl")
            if w is not None and self.alive:
                try:
                    api._save_settings()
                except Exception:       # noqa: BLE001
                    pass
                later(w.destroy)

    clwin = ChecklistWin()

    class Dialogs:
        def open_files(self, start, multiple=True):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "", allow_multiple=multiple,
                                               file_types=(VIDEO_TYPES, "모든 파일 (*.*)"))
            return list(r) if r else None

        def open_image(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "",
                                               file_types=("이미지 (*.png;*.jpg;*.jpeg;*.webp;*.bmp)", "모든 파일 (*.*)"))
            return r[0] if r else None

        def open_ref(self, start, kind, many=False):
            """연결 컷의 첨부 (image | video | audio | any). 여러 개를 한꺼번에 고를 수 있다."""
            t = {"image": "이미지 (*.png;*.jpg;*.jpeg;*.webp)", "video": "영상 (*.mp4;*.mov)", "audio": "소리 (*.mp3;*.wav;*.m4a)",
                 "any": "첨부 파일 (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.mp3;*.wav;*.m4a)"}[kind]
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "", allow_multiple=many, file_types=(t, "모든 파일 (*.*)"))
            return list(r) if r else None

        def open_project(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "",
                                               file_types=("NO FRAME CAT 프로젝트 (*.nfcp)",))
            return r[0] if r else None

        def open_pack(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.OPEN, directory=start or "", file_types=("NFC 사전 팩 (*.nfcdict)",))
            return r[0] if r else None

        def pick_folder(self, start):
            r = holder["w"].create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
            return (r[0] if isinstance(r, (list, tuple)) else r) if r else None

        def save_file(self, start, name, kind):
            types = {"mp4": "MP4 영상 (*.mp4)", "wav": "WAV 소리 (*.wav)", "mp3": "MP3 소리 (*.mp3)",
                     "mov": "MOV 영상 (*.mov)", "mkv": "MKV 영상 (*.mkv)", "webm": "WebM 영상 (*.webm)", "m4v": "M4V 영상 (*.m4v)",
                     "txt": "글 파일 (*.txt)", "nfcdict": "NFC 사전 팩 (*.nfcdict)"}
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
    window = webview.create_window(f"NO FRAME CAT 중간본 {BUILD}", url=str(UI), js_api=api, width=1440, height=900,
                                   min_size=(1100, 700), background_color="#141518", text_select=False, zoomable=False,
                                   **extra)
    holder["w"] = window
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
        if paths and api._order.o:                                  # 연결 컷 생성 창이 열려 있으면 레퍼런스로 (중간본 60-2)
            push({"type": "odfiles", "paths": paths})
        elif paths:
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

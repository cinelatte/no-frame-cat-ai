"""재생 화면.

창(pywebview) 위에 패널을 올려 mpv 화면으로 쓴다 (재생 시험에서 확인한 방식).
타임라인은 nfcore.resolve가 만든 조각 목록을 mpv 재생 목록(EDL)으로 바꿔 튼다.
편집하면 목록을 다시 넣고 보던 위치로 돌아간다.

개발 환경(창 없음)에서는 NullViewer가 시계로 위치만 흉내 낸다.
"""
from __future__ import annotations

import math
import os
import subprocess
import threading
import time

from nfcore import gfx
from nfcore.time import TPS

_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}


class WinHost:
    """pywebview 창(WinForms) 위에 검은 패널을 올리고 위치를 맞춘다."""

    def __init__(self, window):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Windows.Forms as WF
        from System import Action
        from System.Drawing import Color, Point, Size
        self.WF, self.Action, self.Color, self.Point, self.Size = WF, Action, Color, Point, Size
        self.form = window.native
        self.panels, self.dpr = {}, 1.0
        self.last = {}               # 패널마다 마지막으로 맞춘 자리 (재생 엔진이 창을 다시 띄우면 그대로 다시 맞춘다)

    def ui(self, fn):
        out, err = [None], [None]

        def run():
            try:
                out[0] = fn()
            except Exception as e:      # noqa: BLE001
                err[0] = e
        self.form.Invoke(self.Action(run))
        if err[0]:
            raise err[0]
        return out[0]

    def make(self, name):
        def mk():
            p = self.WF.Panel()
            p.BackColor = self.Color.Black
            p.TabStop = False
            p.Visible = False
            self.form.Controls.Add(p)
            p.BringToFront()
            return p
        p = self.ui(mk)
        self.panels[name] = p
        return str(self.ui(lambda: p.Handle.ToInt64()))

    def place(self, name, rect):
        p = self.panels.get(name)
        if p is None:
            return
        self.last[name] = dict(rect)
        d = self.dpr

        def mv():
            wv = getattr(self.form, "webview", None)
            off = wv.Location if wv is not None else self.Point(0, 0)
            show = rect.get("show") is True and rect["w"] > 2 and rect["h"] > 2    # 분명히 '보이기'일 때만 (빈 값은 숨김)
            p.Size = self.Size(max(1, round(rect["w"] * d)), max(1, round(rect["h"] * d)))
            if show:
                p.Location = self.Point(off.X + round(rect["x"] * d), off.Y + round(rect["y"] * d))
                p.Visible = True
                p.BringToFront()
            else:
                # 숨길 때는 화면 밖으로도 옮긴다: 재생 엔진이 영상을 넣으며 창을 다시 띄워도
                # 질문 창·메뉴 같은 화면 위의 것을 가리지 않게 (크기는 그대로 → 다시 보일 때 바로 그려짐)
                p.Visible = False
                p.Location = self.Point(-32000, -32000)
        self.ui(mv)

    def reapply(self, name):
        """마지막으로 맞춘 자리를 다시 적용 (재생 엔진이 영상을 넣은 뒤)."""
        r = self.last.get(name)
        if r is not None:
            self.place(name, r)


class _Base:
    def __init__(self, notify, frame):
        self.notify = notify
        self.frame = frame          # 한 프레임의 틱 수
        self.end = 0

    def snap(self, t):
        return max(0, min(self.end, (t + self.frame // 2) // self.frame * self.frame))


class MpvViewer(_Base):
    def __init__(self, mpv, host, name, notify, cache_dir, frame, log=None):
        super().__init__(notify, frame)
        import logging
        self.log = log or logging.getLogger("nfcedit")
        self.host, self.name, self.cache_dir = host, name, cache_dir
        wid = host.make(name) if host else None
        opts = dict(keep_open="yes", pause=True, idle="yes", hwdec="auto-safe", hr_seek="yes",
                    hr_seek_framedrop=False, input_default_bindings=False, input_vo_keyboard=False,
                    osc=False, osd_level=0, volume=80)
        if wid:
            opts["wid"] = wid
        else:
            opts.update(vo="null", ao="null")
        self.p = mpv.MPV(log_handler=lambda lv, comp, msg: self.log.warning("mpv %s %s: %s", lv, comp, msg.strip()),
                         loglevel="warn", **opts)
        self.log.info("재생 엔진 만듦 wid=%s", wid)
        self.lock = threading.RLock()
        self._n = 0
        self._last_push = 0.0
        self._loaded = False
        self.p.observe_property("time-pos", self._on_pos)
        self.p.observe_property("pause", lambda _n, v: self.notify({"type": "play", "playing": not v}))
        self.p.observe_property("eof-reached", self._on_eof)
        if host:
            # 재생 엔진이 영상 출력을 새로 준비하면(첫 영상, 화면 크기 바뀜) 숨김·보임을 다시 적용한다
            self.p.observe_property("vo-configured", self._on_vo)
        self.canvas = (1920, 1080)
        # 재생 화면은 따로 그려지는 창이라 웹 화면이 마우스를 받지 못한다 → 재생 엔진에서 받아 넘긴다
        try:
            self.p.register_key_binding("MBTN_LEFT", lambda *a: self._on_mouse("left", *a))
            self.p.register_key_binding("MBTN_RIGHT", lambda *a: self._on_mouse("right", *a))
        except Exception as e:     # noqa: BLE001
            self.log.warning("재생 화면 마우스를 받지 못합니다: %s", e)

    def _on_vo(self, _name, on):
        if not on:
            return
        try:
            self.host.reapply(self.name)
            r = self.host.last.get(self.name) or {}
            self.log.info("재생 화면 다시 맞춤 (%s, 보임 %s)", self.name, bool(r.get("show")))
        except Exception:      # noqa: BLE001
            self.log.exception("재생 화면 다시 맞추기 실패")

    def _on_mouse(self, button, state="", *_):
        """재생 화면 클릭 → 캔버스 좌표로 바꿔 화면에 알린다 (이미지 고르기용)."""
        if not str(state).startswith(("d", "p")):        # 눌림 (d: 누름, p: 누르고 뗌)
            return
        self.log.info("재생 화면 마우스 %s %s", button, state)
        try:
            mp = self.p.mouse_pos or {}
            d = self.p.osd_dimensions or {}
            ow, oh = d.get("w") or 0, d.get("h") or 0
            ml, mr, mt = d.get("ml") or 0, d.get("mr") or 0, d.get("mt") or 0
            vw = ow - ml - mr
            if not (ow and oh and vw > 0):
                return
            k = vw / self.canvas[0]
            x, y = mp.get("x", 0), mp.get("y", 0)
            self.notify({"type": "canvas_click", "button": button, "x": (x - ml) / k, "y": (y - mt) / k,
                         "fx": x / ow, "fy": y / oh})
        except Exception as e:     # noqa: BLE001
            self.log.warning("재생 화면 클릭 처리 실패: %s", e)

    def _on_pos(self, _name, v):
        if v is None:
            return
        now = time.perf_counter()
        if now - self._last_push > 0.04 or self.p.pause:
            self._last_push = now
            self.notify({"type": "pos", "t": self.snap(round(v * TPS))})

    def _on_eof(self, _name, v):
        if v:
            self.p.pause = True

    def load(self, end, video, audio=None, keep=None):
        """재생 목록을 다시 넣는다. video: 영상 EDL 글, audio: 섞은 소리 EDL 글(없으면 영상 속 소리).
        keep: 돌아갈 위치(틱). 재생 중이었으면 계속 재생한다."""
        with self.lock:
            self.end = end
            if not video:
                self.p.command("stop")
                self._loaded = False
                return
            os.makedirs(self.cache_dir, exist_ok=True)
            self._n += 1
            vpath = os.path.join(self.cache_dir, f"timeline_{self.name}_{self._n % 4}.edl")
            with open(vpath, "w", encoding="utf-8", newline="\n") as f:
                f.write(video)
            # 처음 장면이 잠깐 보였다가 넘어가지 않게, 돌아갈 자리에서 바로 열기 (정확한 자리로)
            opts = {"start": f"{self._target(keep or 0):.6f}", "hr_seek": "yes"}
            if audio:
                apath = os.path.join(self.cache_dir, f"audio_{self.name}_{self._n % 4}.edl")
                with open(apath, "w", encoding="utf-8", newline="\n") as f:
                    f.write(audio)
                opts["audio_files"] = apath
            playing = self._loaded and not self.p.pause
            self.p.pause = True
            t0 = time.perf_counter()
            with self.p.prepare_and_wait_for_event("file_loaded", timeout=10):
                self.p.loadfile(vpath, **opts)
            self._loaded = True
            if audio:
                ext = [t for t in (self.p.track_list or []) if t.get("type") == "audio" and t.get("external")]
                if ext:
                    self.p.aid = ext[0]["id"]
                else:
                    # 영상 속 소리는 소리 없는 클립을 건너뛰어 자리가 어긋나므로 틀지 않는다 (차라리 무음)
                    self.p.aid = "no"
                    self.log.error("소리 목록을 열지 못해 소리를 껐습니다 (영상 속 소리는 자리가 어긋나 쓰지 않음)")
            self.log.info("재생 목록 넣음 %.2f초 걸림, 영상 %sx%s, 디코딩 %s, 섞은 소리 %s", time.perf_counter() - t0,
                          self.p.width, self.p.height, self.p.hwdec_current, "예" if audio else "아니오")
            self._audio = audio
            if self.host:
                try:
                    self.host.reapply(self.name)       # 영상을 넣은 뒤에도 숨김·보임을 다시 (질문 창이 열려 있으면 숨긴 채로)
                except Exception:      # noqa: BLE001
                    self.log.exception("재생 화면 다시 맞추기 실패")
            self.notify({"type": "pos", "t": self.snap(keep or 0)})
            if playing:
                self.p.pause = False

    def set_audio(self, audio):
        """영상은 그대로 두고 소리만 바꾼다 (화면을 다시 불러오지 않음). audio: 섞은 소리 EDL 글, 없으면 영상 속 소리."""
        with self.lock:
            if not self._loaded:
                return False
            old = [t["id"] for t in (self.p.track_list or []) if t.get("type") == "audio" and t.get("external")]
            if audio:
                self._n += 1
                apath = os.path.join(self.cache_dir, f"audio_{self.name}_{self._n % 4}.edl")
                with open(apath, "w", encoding="utf-8", newline="\n") as f:
                    f.write(audio)
                try:
                    self.p.command("audio-add", apath, "select")
                except Exception:      # noqa: BLE001  열지 못하면 어긋난 영상 속 소리 대신 무음
                    self.log.error("소리 목록을 열지 못해 소리를 껐습니다")
                    self.p.aid = "no"
                    old = []
            else:
                inner = [t["id"] for t in (self.p.track_list or []) if t.get("type") == "audio" and not t.get("external")]
                if inner:
                    self.p.aid = inner[0]
            for tid in old:
                try:
                    self.p.command("audio-remove", tid)
                except Exception:      # noqa: BLE001  이미 없는 트랙
                    pass
            self._audio = audio
            self.log.info("소리만 바꿈: 섞은 소리 %s", "예" if audio else "아니오")
            return True

    def set_mute(self, on):
        try:
            self.p.mute = bool(on)
        except Exception:      # noqa: BLE001
            pass

    def set_zoom(self, zoom, pan_x=0.0, pan_y=0.0):
        """가운데 화면 확대: zoom은 맞춤 대비 log2 배율, pan은 화면 크기 대비 이동."""
        self._view = (float(zoom), float(pan_x), float(pan_y))
        self._zoomed = None
        self._zoom_tick()

    def set_punch(self, items):
        """확대한 조각을 아직 못 만든 구간 [(시작, 끝, 시간 → (배율, 기준점 x, y))]: 재생 화면 자체를 확대해 보인다."""
        self._zoom_items = list(items)
        self._zoom_tick()
        if items and not getattr(self, "_zoom_thread", None):
            self._zoom_thread = threading.Thread(target=self._zoom_loop, daemon=True, name="punch")
            self._zoom_thread.start()

    def _zoom_loop(self):
        while getattr(self, "_zoom_items", None) and not getattr(self, "_closed", False):
            time.sleep(0.02)
            self._zoom_tick()
        self._zoom_thread = None
        self._zoom_tick()

    def _zoom_tick(self):
        """화면 보기 배율(맞춤·50%·100%…)에 그 순간의 확대를 더해 넣는다. 같은 값이면 건드리지 않는다."""
        try:
            Z, px, py = getattr(self, "_view", (0.0, 0.0, 0.0))
            items = getattr(self, "_zoom_items", None) or ()
            v = self.p.time_pos if items and self._loaded else None
            if v is not None:
                t = self.snap(round(v * TPS))
                f = next((f for a, b, f in items if a <= t < b), None)
                if f:
                    z, x, y = f(t)
                    Z += math.log2(z)
                    px = .5 - .5 / z - x * (1 - 1 / z) + px / z
                    py = .5 - .5 / z - y * (1 - 1 / z) + py / z
            new = (round(Z, 5), round(px, 5), round(py, 5))
            with self.lock:                    # 파일을 바꿔 넣어도 그대로 남는 설정이라 언제든 넣어 둔다
                if new == getattr(self, "_zoomed", None):
                    return
                self._zoomed = new
                self.p["video-zoom"], self.p["video-pan-x"], self.p["video-pan-y"] = new
        except Exception as e:      # noqa: BLE001  바로 보기가 안 되면 만들어질 때까지 확대 전 화면
            self.log.warning("바로 확대해 보이기 실패: %s", e)

    def _target(self, t):
        return max(0.0, (self.snap(t) - self.frame / 4) / TPS)   # 목표 프레임 시작보다 조금 앞 (재생 시험 결과)

    def seek(self, t):
        if not self._loaded:
            return
        t = self.snap(t)
        self.p.command_async("seek", f"{self._target(t):.6f}", "absolute+exact")
        self.notify({"type": "pos", "t": t})

    def step(self, n, at):
        if not self._loaded:
            return
        if n == 1 and self.p.pause:
            self.p.frame_step()
        else:
            self.p.pause = True
            self.seek(at + n * self.frame)

    def play(self, on=None):
        if not self._loaded:
            return False
        if on is None:
            on = bool(self.p.pause)
        if on and self.end and (self.p.time_pos or 0) * TPS >= self.end - self.frame:
            self.seek(0)
        self.p.pause = not on
        return on

    # ── 아직 합성 전인 이미지와 그래픽을 재생 화면 위에 바로 얹기 ──────────
    ov_n = 0                         # 지금 얹혀 있는 그림 수
    gfx = None                       # GfxDesk: 그래픽의 그때그때 그림 (api가 넣어 준다)

    def set_overlays(self, canvas, items):
        """items: [(시작 틱, 끝 틱, [아래→위])]. 하나하나는 이미지 {"path","x","y","w","h"(캔버스 픽셀), "ani","at","dur"(효과가 있으면)}
        또는 그래픽 {"gfx": 열쇠, "at": 클립 시작, "f": 한 장의 틱, "vw": 그림의 기준 너비}.
        합성본이 준비되면 그 구간은 빠진다. 재생 위치를 따라 mpv의 화면 덧그림(overlay-add)으로 켜고 끈다."""
        self._ov_items = [(a, b, imgs) for a, b, imgs in items]
        self._ov_canvas = canvas
        self.canvas = tuple(canvas)
        self._ov_pic = {}
        if items and not getattr(self, "_ov_thread", None):
            self._ov_stop = threading.Event()
            self._ov_thread = threading.Thread(target=self._ov_loop, daemon=True, name="overlay")
            self._ov_thread.start()

    def _ov_base(self, path, w, h):
        """이미지를 그 크기의 BGRA(알파 곱한 것)로. 쓰는 동안 들고 있는다."""
        import cv2
        import numpy as np
        key = (path, w, h)
        pic = self._ov_pic.get(key)
        if pic is None:
            a = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
            if a is None:
                from .media import tools
                r = subprocess.run([tools()[0], "-v", "error", "-i", path, "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "-"], capture_output=True, **_NOWIN)
                a = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_UNCHANGED)
            pic = self._ov_bgra(a, w, h)
            if len(self._ov_pic) > 12:
                self._ov_pic.clear()
            self._ov_pic[key] = pic
        return pic

    @staticmethod
    def _ov_bgra(a, w, h):
        import cv2
        import numpy as np
        if a is None:
            raise RuntimeError("그림을 읽지 못했습니다")
        if a.dtype == np.uint16:
            a = (a >> 8).astype(np.uint8)
        if a.ndim == 2:
            a = cv2.cvtColor(a, cv2.COLOR_GRAY2BGRA)
        elif a.shape[2] == 3:
            a = cv2.cvtColor(a, cv2.COLOR_BGR2BGRA)
        if a[:, :, 3].min() < 255:                                  # 줄이고 늘리기 전에 알파를 곱해야 가장자리가 지저분해지지 않는다
            al = cv2.merge([a[:, :, 3]] * 3 + [np.full(a.shape[:2], 255, np.uint8)])
            a = cv2.multiply(a, al, scale=1 / 255)
        if a.shape[1] != w or a.shape[0] != h:
            a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA if w < a.shape[1] else cv2.INTER_LINEAR)
        return a

    def _ov_want(self, im, t, k):
        """이 순간에 얹을 그림 하나: (이름, 그림을 만드는 함수, 화면 픽셀 x, y). 보일 것이 없으면 None."""
        if "gfx" in im:
            got = self.gfx.frame(im["gfx"], (t - im["at"]) // im["f"]) if self.gfx else None
            if not got:
                self._ov_miss += 1
                return None
            name, png, b = got
            q = k * self._ov_canvas[0] / im["vw"]
            w, h = max(1, round(b["w"] * q)), max(1, round(b["h"] * q))

            def draw():
                import cv2
                import numpy as np
                return self._ov_bgra(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED), w, h)
            return (name, w, h), draw, b["x"] * q, b["y"] * q
        w, h = max(1, round(im["w"] * k)), max(1, round(im["h"] * k))
        if not im.get("ani"):
            return (im["path"], w, h), lambda: self._ov_base(im["path"], w, h), im["x"] * k, im["y"] * k
        s = gfx.move(im["ani"], im["dur"], t - im["at"])
        if s["a"] <= 0 or s["k"] <= 0:
            return None
        x, y = (im["x"] + s["dx"]) * k, (im["y"] + s["dy"]) * k
        fx, fy = round(x - math.floor(x), 2), round(y - math.floor(y), 2)

        def moved():
            import cv2
            import numpy as np
            a = self._ov_base(im["path"], w, h)
            for side, p in s["rv"]:
                n = int((w if side in "lr" else h) * p + .5)
                a = a.copy()
                a[{"l": np.s_[:, n:], "r": np.s_[:, :w - n], "u": np.s_[n:], "d": np.s_[:h - n]}[side]] = 0
            z = s["k"]
            a = cv2.warpAffine(a, np.float32([[z, 0, fx + w / 2 * (1 - z)], [0, z, fy + h / 2 * (1 - z)]]), (w + 1, h + 1), flags=cv2.INTER_LINEAR)
            return a if s["a"] >= .999 else cv2.convertScaleAbs(a, alpha=s["a"])
        return (im["path"], w, h, fx, fy, round(s["a"], 3), round(s["k"], 4), tuple(s["rv"])), moved, math.floor(x), math.floor(y)

    def _ov_loop(self):
        import numpy as np
        shown, kept = {}, {}                        # overlay id → (이름, 자리) · 그림
        self._ov_miss = self._ov_done = 0
        busy = .03
        while not self._ov_stop.wait(busy):
            try:
                items = getattr(self, "_ov_items", [])
                busy = .012 if items and not self.p.pause else .04
                want = []
                if items and self._loaded:
                    t = self.p.time_pos
                    d = self.p.osd_dimensions or {}
                    ow, oh, ml, mt = d.get("w") or 0, d.get("h") or 0, d.get("ml") or 0, d.get("mt") or 0
                    vw = ow - ml - (d.get("mr") or 0)
                    if t is None and shown:                          # 자리를 옮기는 순간에는 위치를 모른다: 걷었다가 다시 얹으면 깜박인다
                        continue
                    if t is not None and ow and oh and vw > 0:
                        t, k = self.snap(round(t * TPS)), vw / self._ov_canvas[0]
                        here = next((imgs for a, b, imgs in items if a <= t < b), ())
                        want = [(w[0], w[1], round(ml + w[2]), round(mt + w[3])) for w in (self._ov_want(im, t, k) for im in here[:60]) if w]
                for i, (name, draw, x, y) in enumerate(want):
                    if shown.get(i) == (name, x, y):
                        continue
                    a = draw()
                    h, w = a.shape[:2]
                    cx, cy = max(0, -x), max(0, -y)                  # 창 밖으로 나간 부분은 잘라 낸다
                    cw, ch = min(w - cx, ow - x - cx), min(h - cy, oh - y - cy)
                    if cw <= 0 or ch <= 0:
                        if i in shown:
                            self.p.command("overlay-remove", i)
                        shown[i] = (name, x, y)
                        continue
                    a = np.ascontiguousarray(a[cy:cy + ch, cx:cx + cw])
                    self.p.command("overlay-add", i, x + cx, y + cy, f"&{a.ctypes.data}", 0, "bgra", cw, ch, cw * 4)
                    kept[i], shown[i] = a, (name, x, y)
                    self._ov_done += 1
                for i in [i for i in shown if i >= len(want)]:
                    self.p.command("overlay-remove", i)
                    del shown[i]
                    kept.pop(i, None)
                self.ov_n = len(shown)
                if not items and not shown:
                    self._ov_thread = None
                    return
            except Exception as e:      # noqa: BLE001  덧그림이 안 되면 합성본을 기다리면 된다
                self.log.warning("재생 화면에 바로 얹기 실패: %s", e, exc_info=not getattr(self, "_ov_told", False))
                self._ov_told = True
                self._ov_stop.wait(1.0)

    def ov_report(self):
        """마지막으로 물은 뒤로 바로 얹은 장 수와, 아직 그리지 못해 빠진 수."""
        r = getattr(self, "_ov_done", 0), getattr(self, "_ov_miss", 0)
        self._ov_done = self._ov_miss = 0
        return r

    def close(self):
        self._closed = True
        if getattr(self, "_ov_stop", None):
            self._ov_stop.set()
        try:
            self.p.terminate()
        except Exception:       # noqa: BLE001
            pass


class NullViewer(_Base):
    """창 없이 시험할 때: 시계로 재생 위치만 흉내 낸다."""

    def __init__(self, notify, frame):
        super().__init__(notify, frame)
        self.t, self.playing = 0, False
        self._stop = threading.Event()

    def load(self, end, video, audio=None, keep=None):
        self.end = end
        self.t = self.snap(keep or 0)

    def set_audio(self, audio):
        return True

    def set_mute(self, on):
        self.muted = bool(on)

    def set_zoom(self, zoom, pan_x=0.0, pan_y=0.0):
        self.zoom = (zoom, pan_x, pan_y)

    def set_overlays(self, canvas, items):
        self.overlays = items

    def seek(self, t):
        self.t = self.snap(t)
        self.notify({"type": "pos", "t": self.t})

    def step(self, n, at):
        self.playing = False
        self.seek(at + n * self.frame)

    def play(self, on=None):
        on = (not self.playing) if on is None else on
        if on and not self.playing and self.end:
            if self.t >= self.end - self.frame:
                self.t = 0
            self.playing = True
            threading.Thread(target=self._run, daemon=True).start()
        elif not on:
            self.playing = False
        self.notify({"type": "play", "playing": self.playing})
        return self.playing

    def _run(self):
        last = time.perf_counter()
        while self.playing:
            time.sleep(0.04)
            if not self.playing:                     # 멈춘 뒤에 한 칸 더 가지 않게
                break
            now = time.perf_counter()
            self.t += round((now - last) * TPS)
            last = now
            if self.t >= self.end:
                self.t, self.playing = self.end, False
                self.notify({"type": "play", "playing": False})
            self.notify({"type": "pos", "t": self.snap(self.t)})

    def close(self):
        self.playing = False

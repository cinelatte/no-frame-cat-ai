"""NO FRAME CAT 재생 시험.

창(pywebview) 안에 재생 엔진(libmpv) 화면을 끼워 넣고, 편집 프로그램에 필요한 재생 기능이
사용자 PC에서 되는지 확인한다. 결과는 '재생시험_결과.txt'로 남는다.

  Windows : 재생시험 시작.bat 으로 실행 (설치된 NO FRAME CAT의 Python을 빌려 쓴다)
  시험용  : python run.py --lab 영상1 영상2 …   (창 없이 자동 시험만, 개발 환경 확인용)
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import sys
import tempfile
import threading
import time
import traceback
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(HERE, "lib")
MPV_DIR = os.path.join(HERE, "libmpv")
for p in (HERE, LIB):
    if p not in sys.path:
        sys.path.insert(0, p)

# 편집 프로그램에 넣을 판과 같은 LGPL 판 libmpv (zhongfly/mpv-winbuild 2026-11-19)
MPV_URL = ("https://github.com/zhongfly/mpv-winbuild/releases/download/2026-11-19-b7339522cd/"
           "mpv-dev-lgpl-x86_64-20261119-git-b7339522cd.7z")
MPV_SHA256 = "c48d6d4c689669de054a8c1be9b795d951aa14e45cb0330b1c9146e541ced5e8"
MPV_SIZE_MB = 28

RESULT = os.path.join(ROOT, "재생시험_결과.txt")
NFC_HOME = os.environ.get("NFC_HOME", "")
CLIP = 20.0          # 재생 목록 시험은 각 영상의 앞 20초 안에서 조각을 고른다


def frame_t(k, dt):
    """k번째 프레임을 보이게 할 이동 목표. mpv는 목표 시각 '이후'의 첫 프레임을 보여 주므로 조금 앞을 가리킨다."""
    return max(0.0, (k - 0.25) * dt)


def ffmpeg():
    exe = os.path.join(NFC_HOME, "tools", "ffmpeg.exe") if NFC_HOME else ""
    return exe if exe and os.path.exists(exe) else "ffmpeg"
IS_WIN = os.name == "nt"


# ── libmpv 준비 ───────────────────────────────────────────

def ensure_libmpv(say):
    dll = os.path.join(MPV_DIR, "libmpv-2.dll")
    if not IS_WIN:
        return
    if os.path.exists(dll):
        _remove_later(os.path.join(MPV_DIR, "download.7z"))     # 지난번에 못 지운 것
        return
    os.makedirs(MPV_DIR, exist_ok=True)
    arc = os.path.join(MPV_DIR, "download.7z")
    say(f"재생 엔진 내려받는 중 (약 {MPV_SIZE_MB}MB, 처음 한 번만)…")
    h = hashlib.sha256()
    with urllib.request.urlopen(MPV_URL, timeout=60) as r, open(arc, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            h.update(b)
            got += len(b)
            if total:
                say(f"재생 엔진 내려받는 중… {got * 100 // total}%")
    if h.hexdigest() != MPV_SHA256:
        os.remove(arc)
        raise RuntimeError("내려받은 재생 엔진 파일이 예상과 다릅니다 (지문 불일치). 결과 파일을 보내 주세요.\n"
                           f"받은 파일 지문: {h.hexdigest()}")
    say("재생 엔진 압축 푸는 중…")
    try:
        import py7zr
        with py7zr.SevenZipFile(arc) as z:
            names = [n for n in z.getnames() if n.lower().endswith("libmpv-2.dll")]
            z.extract(MPV_DIR, targets=names)
        for base, _, files in os.walk(MPV_DIR):          # 폴더 안에 들어 있으면 위로 꺼낸다
            if "libmpv-2.dll" in files and base != MPV_DIR:
                os.replace(os.path.join(base, "libmpv-2.dll"), dll)
    except Exception as e:
        import subprocess
        subprocess.run(["tar", "-xf", arc, "-C", MPV_DIR, "libmpv-2.dll"], capture_output=True)
        if not os.path.exists(dll):
            raise RuntimeError(f"재생 엔진 압축을 풀지 못했습니다: {e}")
    _remove_later(arc)


def _remove_later(path):
    """내려받은 압축 파일 지우기. 백신 검사 등으로 잠겨 있으면 잠시 기다리고, 그래도 안 되면 다음 실행 때 지운다."""
    for _ in range(10):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.5)


def load_mpv():
    if IS_WIN:
        os.environ["PATH"] = MPV_DIR + os.pathsep + os.environ.get("PATH", "")
        os.add_dll_directory(MPV_DIR)
    import mpv
    return mpv


# ── 창 안에 재생 화면 끼워 넣기 (Windows) ─────────────────

class WinHost:
    """pywebview 창(WinForms) 위에 검은 패널을 올리고, 그 패널을 mpv 화면으로 쓴다."""

    def __init__(self, window):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Windows.Forms as WF
        from System import Action
        from System.Drawing import Color, Point, Size
        self.WF, self.Action, self.Color, self.Point, self.Size = WF, Action, Color, Point, Size
        self.form = window.native
        self.panels = {}
        self.dpr = 1.0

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
        """rect: 화면(CSS px) 기준 {x, y, w, h, show}. 창의 실제 픽셀로 바꿔 옮긴다."""
        p = self.panels.get(name)
        if p is None:
            return
        d = self.dpr

        def mv():
            off = self.form.webview.Location if getattr(self.form, "webview", None) else self.Point(0, 0)
            p.Location = self.Point(off.X + round(rect["x"] * d), off.Y + round(rect["y"] * d))
            p.Size = self.Size(max(1, round(rect["w"] * d)), max(1, round(rect["h"] * d)))
            p.Visible = bool(rect.get("show", True))
            if p.Visible:
                p.BringToFront()
        self.ui(mv)


class NullHost:
    """창 없이 시험할 때 (개발 환경)."""
    dpr = 1.0

    def make(self, name):
        return None

    def place(self, name, rect):
        pass


# ── 시험 ──────────────────────────────────────────────────

class Tester:
    def __init__(self, lab=False):
        self.lab = lab
        self.files = []
        self.log_lines = []
        self.status = "준비 중"
        self.busy = False
        self.ask = None
        self._answer = {}
        self._answered = threading.Event()
        self.res = {"시험 시각": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "PC": {"OS": platform.platform(), "Python": sys.version.split()[0]}, "항목": {}}
        self.host = NullHost()
        self.players = {}
        self.rects = {}
        self.window = None
        self.mpv = None
        self.got_key = threading.Event()
        self.finished = False

    # 화면 ↔ 시험
    def say(self, text):
        self.status = text
        self.log(text)

    def log(self, text):
        line = time.strftime("%H:%M:%S ") + text
        self.log_lines.append(line)
        try:
            print(line, flush=True)
        except Exception:       # noqa: BLE001  창 프로그램(pythonw)은 콘솔이 없거나 글자표가 달라 실패할 수 있다
            pass

    def question(self, qid, text, options=("예", "아니오"), timeout=180):
        if self.lab:
            return "시험 환경(생략)"
        self._answered.clear()
        self.ask = {"id": qid, "text": text, "options": list(options)}
        ok = self._answered.wait(timeout)
        self.ask = None
        return self._answer.get(qid) if ok else "응답 없음"

    def answer(self, qid, value):
        self._answer[qid] = value
        self._answered.set()

    def item(self, name, **kv):
        self.res["항목"].setdefault(name, {}).update(kv)

    # 재생기
    def player(self, name, mute=False):
        if name in self.players:
            return self.players[name]
        wid = self.host.make(name)
        opts = dict(keep_open="yes", pause=True, idle="yes", hwdec="auto-safe", hr_seek="yes",
                    hr_seek_framedrop=False, input_default_bindings=False, input_vo_keyboard=False,
                    osc=False, osd_level=0, mute=mute, volume=70)
        if wid:
            opts["wid"] = wid
        else:
            opts["vo"] = "null"
            opts["ao"] = "null"
        p = self.mpv.MPV(**opts)
        self.players[name] = p
        if name in self.rects:
            self.host.place(name, self.rects[name])
        return p

    def layout(self, rects, dpr):
        self.host.dpr = dpr or 1.0
        self.rects = rects
        for name, r in rects.items():
            self.host.place(name, r)

    def open(self, p, path, timeout=15):
        with p.prepare_and_wait_for_event("file_loaded", timeout=timeout):
            p.loadfile(path)
        p.wait_for_property("duration", lambda v: v, timeout=timeout)
        return p.duration

    def seek_exact(self, p, t, timeout=10):
        with p.prepare_and_wait_for_event("playback_restart", timeout=timeout):
            p.command("seek", f"{t:.6f}", "absolute+exact")

    def fps_of(self, p):
        return p.container_fps or p.estimated_vf_fps or 24.0

    # 시험 순서
    def run_all(self, only=None):
        self.busy = True
        try:
            self.say("재생 엔진 준비 중…")
            ensure_libmpv(self.say)
            self.mpv = load_mpv()
            a = self.player("left")
            self.res["PC"]["mpv"] = a.mpv_version
            self.res["PC"]["화면 배율"] = self.host.dpr
            try:
                import psutil
                self.res["PC"]["CPU"] = f"{psutil.cpu_count(False)}코어 {psutil.cpu_count()}스레드"
                self.res["PC"]["메모리GB"] = round(psutil.virtual_memory().total / 2**30, 1)
            except Exception:       # noqa: BLE001
                pass
            for name, fn in (("1 끼워 넣기", self.t_embed), ("2 한 프레임 이동", self.t_step),
                             ("3 정확한 위치로 이동", self.t_seek), ("4 이어 붙인 재생 목록", self.t_edl),
                             ("5 두 화면 동시 재생", self.t_dual), ("6 창 크기 바꾸기", self.t_resize),
                             ("7 키보드", self.t_keys)):
                if only and name[0] not in only:
                    continue
                self.say(f"시험 {name}")
                t0 = time.perf_counter()
                try:
                    fn()
                except Exception as e:      # noqa: BLE001  하나가 실패해도 다음 시험은 한다
                    self.item(name, 오류=f"{type(e).__name__}: {e}", 자세히=traceback.format_exc()[-1500:])
                    self.log(f"  오류: {e}")
                self.item(name, 걸린시간초=round(time.perf_counter() - t0, 1))
            self.say("시험이 끝났습니다. 결과를 저장했습니다.")
        except Exception as e:      # noqa: BLE001
            self.res["치명적 오류"] = f"{type(e).__name__}: {e}"
            self.res["자세히"] = traceback.format_exc()[-2000:]
            self.say(f"시험을 계속할 수 없습니다: {e}")
        finally:
            self.save()
            self.busy = False
            self.finished = True

    def t_embed(self):
        p = self.player("left")
        dur = self.open(p, self.files[0])
        self.seek_exact(p, 0)
        info = {"파일": os.path.basename(self.files[0]), "길이초": round(dur, 2),
                "크기": f"{p.width}x{p.height}", "초당프레임": self.fps_of(p),
                "그래픽 출력": p.current_vo, "하드웨어 디코딩": p.hwdec_current}
        self.item("1 끼워 넣기", **info)
        self.item("1 끼워 넣기", 사용자확인=self.question(
            "embed", "왼쪽 '원본' 칸 안에 영상의 첫 장면이 정확히 들어가 보이나요? (칸 밖으로 넘치거나 다른 창으로 뜨지 않고)"))

    def t_step(self):
        p = self.player("left")
        fps = self.fps_of(p)
        dt = 1 / fps
        self.seek_exact(p, 0)
        fwd, back, ms = [], [], []
        for i in range(60):
            t0 = p.time_pos or 0.0
            s = time.perf_counter()
            with p.prepare_and_wait_for_property("time-pos", lambda v, t0=t0: v is not None and abs(v - t0) > dt / 4,
                                                 timeout=3):
                p.frame_step()
            ms.append((time.perf_counter() - s) * 1000)
            fwd.append(round(((p.time_pos or 0) - t0) / dt))
        bms = []
        for i in range(20):
            t0 = p.time_pos or 0.0
            s = time.perf_counter()
            with p.prepare_and_wait_for_property("time-pos", lambda v, t0=t0: v is not None and abs(v - t0) > dt / 4,
                                                 timeout=5):
                p.frame_back_step()
            bms.append((time.perf_counter() - s) * 1000)
            back.append(round(((p.time_pos or 0) - t0) / dt))
        self.item("2 한 프레임 이동",
                  앞으로_정확=f"{fwd.count(1)}/{len(fwd)}", 앞으로_ms_평균=round(sum(ms) / len(ms), 1),
                  앞으로_ms_최대=round(max(ms), 1), 앞으로_어긋난값=sorted(set(x for x in fwd if x != 1)),
                  뒤로_정확=f"{back.count(-1)}/{len(back)}", 뒤로_ms_평균=round(sum(bms) / len(bms), 1),
                  뒤로_ms_최대=round(max(bms), 1), 뒤로_어긋난값=sorted(set(x for x in back if x != -1)))

    def t_seek(self):
        p = self.player("left")
        fps = self.fps_of(p)
        dt = 1 / fps
        n = int(p.duration * fps) - 2
        rng = random.Random(3)
        errs, ms = [], []
        for k in [rng.randrange(0, n) for _ in range(25)]:
            s = time.perf_counter()
            self.seek_exact(p, frame_t(k, dt))
            ms.append((time.perf_counter() - s) * 1000)
            errs.append(round((p.time_pos - k * dt) / dt))
        self.item("3 정확한 위치로 이동", 정확=f"{errs.count(0)}/{len(errs)}",
                  어긋난프레임=sorted(set(e for e in errs if e)), ms_평균=round(sum(ms) / len(ms), 1),
                  ms_최대=round(max(ms), 1))

    def t_edl(self):
        name = "4 이어 붙인 재생 목록"
        self.item(name, 원본=self.edl_run(self.files))
        self.item(name, 사용자확인_원본=self.question(
            "edl", "방금 재생에서 조각이 바뀌는 곳(약 1.5초마다)에 화면 멈춤이나 소리 끊김이 보였나요?",
            options=("없었다", "조금 있었다", "많이 있었다")))
        for label, height, crf in (("키프레임 촘촘한 사본(원본 크기)", None, 18), ("가벼운 사본(720)", 720, 20)):
            self.say(f"시험 {name} — {label} 만드는 중…")
            try:
                proxies = [self.make_proxy(f, height, crf) for f in self.files]
            except Exception as e:      # noqa: BLE001
                self.item(name, **{label: f"사본을 만들지 못함: {e}"})
                continue
            self.say(f"시험 {name} — {label}로 재생")
            self.item(name, **{label: self.edl_run(proxies)})
        self.item(name, 사용자확인_사본=self.question(
            "edl2", "사본으로 재생한 두 번(방금 두 번)은 어땠나요?",
            options=("둘 다 매끄러웠다", "720 사본만 매끄러웠다", "둘 다 끊겼다")))

    def make_proxy(self, path, height, crf):
        import subprocess
        out = os.path.join(tempfile.gettempdir(), "nfc_playtest",
                           hashlib.md5(f"{path}|{os.path.getsize(path)}".encode()).hexdigest()[:10] + f"_{height or 'full'}.mp4")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if os.path.exists(out):
            return out
        vf = ["-vf", f"scale=-2:{height}"] if height else []
        cmd = [ffmpeg(), "-y", "-v", "error", "-t", f"{CLIP}", "-i", path, *vf, "-c:v", "libx264",
               "-preset", "veryfast", "-crf", str(crf), "-g", "6", "-keyint_min", "6", "-sc_threshold", "0",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", out]
        kw = {"creationflags": 0x08000000} if IS_WIN else {}       # 검은 창 띄우지 않기
        s = time.perf_counter()
        r = subprocess.run(cmd, capture_output=True, text=True, **kw)
        if r.returncode or not os.path.exists(out):
            raise RuntimeError((r.stderr or "ffmpeg 오류")[-300:])
        self.log(f"  사본 {os.path.basename(path)} → {height or '원본 크기'}: {time.perf_counter() - s:.1f}초")
        return out

    def edl_run(self, files):
        p = self.player("left")
        durs, rates = [], []
        for f in files:
            durs.append(min(self.open(p, f), CLIP))
            rates.append(self.fps_of(p))
        segs = []
        for i in range(8):                       # 편집 프로그램처럼 조각 경계를 프레임에 맞춘다
            j = i % len(files)
            fr = rates[j]
            room = max(0.0, durs[j] - 2.0)
            start = round(((i * 1.37) % room if room else 0.0) * fr) / fr
            segs.append((files[j], start, round(1.5 * fr) / fr))
        total = sum(x[2] for x in segs)
        lines = ["# mpv EDL v0"]
        for f, a, d in segs:
            lines.append(f"%{len(f.encode('utf-8'))}%{f},{a:.6f},{d:.6f}")
        edl = os.path.join(tempfile.gettempdir(), "nfc_playtest.edl")
        with open(edl, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        dur = self.open(p, edl)
        self.seek_exact(p, 0)
        time.sleep(0.3)
        drop0 = (p.frame_drop_count or 0, p.decoder_frame_drop_count or 0)
        stalls, last, last_t, t_start = [], None, time.perf_counter(), time.perf_counter()
        p.pause = False
        while time.perf_counter() - t_start < total + 6:
            tp = p.time_pos
            now = time.perf_counter()
            if tp is not None and tp != last:
                if last is not None and now - last_t > 0.12:
                    stalls.append([round(last, 2), round((now - last_t) * 1000)])
                last, last_t = tp, now
            if p.eof_reached or (tp is not None and tp >= total - 0.04):
                break
            time.sleep(0.005)
        p.pause = True
        took = time.perf_counter() - t_start
        fps = self.fps_of(p)
        errs = []
        for k in (5, 40, 100, 150, 250):
            if k / fps < total - 0.1:
                self.seek_exact(p, frame_t(k, 1 / fps))
                errs.append(round((p.time_pos - k / fps) * fps))
        return {"크기": f"{p.width}x{p.height}", "목록길이초": round(dur, 3), "재생에걸린초": round(took, 2),
                "멈춤수": len(stalls), "가장긴멈춤ms": max((x[1] for x in stalls), default=0),
                "멈춤[위치초,ms]": stalls[:12], "버린프레임": (p.frame_drop_count or 0) - drop0[0],
                "디코더가버린프레임": (p.decoder_frame_drop_count or 0) - drop0[1],
                "목록안_정확한이동": f"{errs.count(0)}/{len(errs)}"}

    def _play_pair(self, path, secs=8.0):
        a, b = self.player("left"), self.player("right", mute=True)
        for p in (a, b):
            self.open(p, path)
            self.seek_exact(p, 0)
        time.sleep(0.3)
        props = ("frame_drop_count", "decoder_frame_drop_count", "vo_delayed_frame_count")
        d0 = [{k: getattr(p, k, 0) or 0 for k in props} for p in (a, b)]
        try:
            import psutil
            psutil.cpu_percent(None)
        except Exception:       # noqa: BLE001
            psutil = None
        stalls = {"왼쪽": [], "오른쪽": []}
        last = {"왼쪽": [None, 0.0], "오른쪽": [None, 0.0]}
        a.pause = b.pause = False
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            now = time.perf_counter()
            for side, p in (("왼쪽", a), ("오른쪽", b)):
                tp = p.time_pos
                if tp is not None and tp != last[side][0]:
                    if last[side][0] is not None and now - last[side][1] > 0.12:
                        stalls[side].append([round(last[side][0], 2), round((now - last[side][1]) * 1000)])
                    last[side] = [tp, now]
            time.sleep(0.005)
        a.pause = b.pause = True
        out = {"파일": os.path.basename(path), "크기": f"{a.width}x{a.height}",
               "화면주사율": a.display_fps}
        if psutil:
            out["CPU사용률%"] = psutil.cpu_percent(None)
        for side, p, d in (("왼쪽", a, d0[0]), ("오른쪽", b, d0[1])):
            out[side] = {"버린프레임": (p.frame_drop_count or 0) - d["frame_drop_count"],
                         "디코더가버린프레임": (p.decoder_frame_drop_count or 0) - d["decoder_frame_drop_count"],
                         "늦게그린프레임": (getattr(p, "vo_delayed_frame_count", 0) or 0) - d["vo_delayed_frame_count"],
                         "멈춤수": len(stalls[side]), "멈춤[위치초,ms]": stalls[side][:10],
                         "하드웨어 디코딩": p.hwdec_current}
        return out

    def t_dual(self):
        name = "5 두 화면 동시 재생"
        if not self.lab:
            self.ask_ui("compare_on")
            time.sleep(0.8)
        self.item(name, 기본=self._play_pair(self.files[0]))
        self.item(name, 사용자확인_기본=self.question(
            "dual1", f"두 칸에서 '{os.path.basename(self.files[0])}' 영상이 함께 부드럽게 재생됐나요?",
            options=("부드러웠다", "왼쪽이 끊겼다", "오른쪽이 끊겼다", "둘 다 끊겼다")))
        big = [f for f in self.files if self._height(f) >= 2000]
        if big:
            self.item(name, 큰영상=self._play_pair(big[0]))
            self.item(name, 사용자확인_큰영상=self.question(
                "dual2", f"이번에는 4K 영상('{os.path.basename(big[0])}')이었습니다. 부드럽게 재생됐나요?",
                options=("부드러웠다", "왼쪽이 끊겼다", "오른쪽이 끊겼다", "둘 다 끊겼다")))

    def _height(self, path):
        p = self.player("left")
        self.open(p, path)
        return p.height or 0

    def t_resize(self):
        self.item("6 창 크기 바꾸기", 사용자확인=self.question(
            "resize", "창을 최대화했다가 되돌리고, 창 가장자리를 끌어 크기를 바꿔 보세요. "
                      "영상이 두 칸을 계속 정확히 따라왔나요?", options=("따라왔다", "어긋났다")))

    def t_keys(self):
        if self.lab:
            self.item("7 키보드", 결과="시험 환경(생략)")
            return
        self.got_key.clear()
        self.ask = {"id": "keys", "text": "왼쪽 영상 화면을 마우스로 한 번 누른 다음, 키보드의 → 키를 눌러 주세요. "
                                         "(20초 안에 자동으로 확인합니다)", "options": []}
        ok = self.got_key.wait(20)
        self.ask = None
        self.item("7 키보드", 영상을_누른뒤_키가_화면에_전달됨="예" if ok else "아니오 (20초 동안 키를 받지 못함)")

    def ask_ui(self, cmd):
        self.ask = {"id": "_cmd", "cmd": cmd, "text": "", "options": []}
        time.sleep(0.5)
        self.ask = None

    def save(self):
        it = self.res["항목"]
        lines = ["NO FRAME CAT 재생 시험 결과", "=" * 30, ""]
        for k, v in it.items():
            lines.append(f"[{k}]")
            for kk, vv in v.items():
                if kk != "자세히":
                    lines.append(f"  {kk}: {vv}")
            lines.append("")
        if "치명적 오류" in self.res:
            lines += ["[치명적 오류]", "  " + self.res["치명적 오류"], ""]
        lines += ["── 아래는 분석용 자료입니다 ──", json.dumps(self.res, ensure_ascii=False, indent=1),
                  "", "── 진행 기록 ──", *self.log_lines]
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        self.log(f"결과 저장: {RESULT}")


# ── 창 ────────────────────────────────────────────────────

class Api:
    def __init__(self, t: Tester):
        self.t = t

    def state(self):
        t = self.t
        return {"status": t.status, "busy": t.busy, "ask": t.ask, "log": t.log_lines[-14:],
                "files": [os.path.basename(f) for f in t.files], "done": t.finished}

    def pick(self):
        import webview
        r = self.t.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                             file_types=("영상 (*.mp4;*.mov;*.mkv;*.webm)", "모든 파일 (*.*)"))
        if r:
            self.t.files = list(r)[:4]
        return self.state()

    def start(self, only=None):
        if self.t.files and not self.t.busy:
            self.t.finished = False
            threading.Thread(target=self.t.run_all, args=(only,), daemon=True).start()
        return True

    def layout(self, rects, dpr):
        try:
            self.t.layout(rects, dpr)
        except Exception as e:      # noqa: BLE001
            self.t.log(f"배치 오류: {e}")
        return True

    def answer(self, qid, value):
        self.t.answer(qid, value)
        return True

    def key(self, name):
        if name == "ArrowRight":
            self.t.got_key.set()
        return True

    def reveal(self):
        if IS_WIN and os.path.exists(RESULT):
            os.startfile(ROOT)
        return True


def main_window():
    import webview
    t = Tester()
    api = Api(t)
    win = webview.create_window("NO FRAME CAT 재생 시험", os.path.join(HERE, "ui.html"), js_api=api,
                                width=1280, height=820, min_size=(900, 640), background_color="#16171a")
    t.window = win

    def ready():
        try:
            try:
                win.events.shown.wait(15)
            except Exception:       # noqa: BLE001
                time.sleep(1.5)
            t.host = WinHost(win)
            t.say("영상을 1~4개 골라 주세요. 4K 영상이 있으면 하나 넣어 주시면 좋습니다.")
        except Exception as e:      # noqa: BLE001
            t.res["치명적 오류"] = f"창에 재생 화면을 넣을 준비를 못 했습니다: {e}"
            t.say(t.res["치명적 오류"])
            t.save()
            t.finished = True
    webview.start(ready, gui="edgechromium")


def main_lab(files):
    t = Tester(lab=True)
    t.files = files
    t.mpv = load_mpv()
    t.run_all()
    print(json.dumps(t.res, ensure_ascii=False, indent=1))


def crash_report():
    """창이 뜨기도 전에 실패하면(부품 없음 등) 결과 파일에 남기고 알림 창을 띄운다."""
    text = "NO FRAME CAT 재생 시험을 시작하지 못했습니다.\n\n" + traceback.format_exc()
    with open(RESULT, "w", encoding="utf-8") as f:
        f.write(text)
    if IS_WIN:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, "재생 시험을 시작하지 못했습니다.\n프로그램 폴더의 재생시험_결과.txt 파일을 "
                                         "Claude 대화에 올려 주세요.", "NO FRAME CAT 재생 시험", 0x10)


if __name__ == "__main__":
    try:
        if "--lab" in sys.argv:
            main_lab(sys.argv[sys.argv.index("--lab") + 1:])
        else:
            main_window()
    except Exception:       # noqa: BLE001
        crash_report()
        raise

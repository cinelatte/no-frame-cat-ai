"""영상 읽기/쓰기 도우미 (ffmpeg 파이프 사용).

FrameSource : 영상 한 개에서 프레임을 번호로 꺼내 쓰는 읽기 도구.
              첫 영상과 규격(가로·세로·초당 프레임 수)이 다르면 첫 영상 규격으로 바꿔서 읽는다.
Writer      : 프레임을 받아 H.264 영상으로 저장한다.
"""
import json
import os
import subprocess
from collections import OrderedDict
from fractions import Fraction

import numpy as np

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0   # 윈도우에서 검은 창이 뜨지 않게


def _flags():
    """편집기 안에서는 뒤 작업이면 낮은 우선순위로 (엔진만 따로 쓸 때는 창만 숨김)."""
    try:
        from nfcore.proc import flags
        return flags()
    except ImportError:
        return _NO_WINDOW


def run(cmd, **kw):
    return subprocess.run(cmd, creationflags=_flags(), **kw)


def set_tools(ffmpeg, ffprobe):
    """ffmpeg / ffprobe 실행 파일 위치를 정한다 (설치 폴더에 함께 넣을 때)."""
    global FFMPEG, FFPROBE
    FFMPEG, FFPROBE = ffmpeg, ffprobe


# 색 변환(YUV <-> BGR)을 정밀하게: 기본 설정은 변환 때 미세한 잡음을 넣어 화질이 떨어진다
SWS_IN = "bicubic+accurate_rnd+full_chroma_int+full_chroma_inp"
SWS_OUT = "bicubic+accurate_rnd+full_chroma_int"


class VideoError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 오류."""


class Cancelled(Exception):
    """사용자가 중지했다."""


_PROBES = {}


def probe(path, count=True):
    """영상 정보를 돌려준다 (같은 파일은 한 번만 검사: 파일 크기·수정 시각이 같으면 기억해 둔 값).

    w, h, fps(Fraction), n(프레임 수), duration, vbitrate(영상 비트레이트, 모르면 None),
    audio(소리 정보 또는 None), color(색 정보 태그)
    """
    if not os.path.isfile(path):
        raise VideoError(f"파일을 찾을 수 없습니다: {path}")
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns, bool(count))
    if key not in _PROBES:
        _PROBES[key] = _probe(path, count)
    return dict(_PROBES[key])


def _fast_count(v, duration):
    """영상을 풀지 않고 아는 프레임 수 (mp4·mov 머리말). 길이와 맞지 않으면(잘라 낸 자리를 숨긴 파일 등) None → 풀어서 센다."""
    try:
        n, avg = int(v.get("nb_frames") or 0), Fraction(v.get("avg_frame_rate") or "0/1")
        d = float(v.get("duration") or 0)
    except (ValueError, ZeroDivisionError):
        return None
    if n <= 0 or avg <= 0 or d <= 0 or abs(d * float(avg) - n) > 1.01 or abs(float(v.get("start_time") or 0)) > .2:
        return None
    return n


def _probe(path, count):
    """count: 프레임 수까지 정확히. 머리말로 알 수 있으면 풀지 않는다 (2분 영상을 세느라 18초 걸리던 것 — 중간본 45)."""
    d = _probe1(path, False)
    if count and d.pop("fast") is None:
        d = _probe1(path, True)
    d.pop("fast", None)
    return d


def _probe1(path, count):
    cmd = [FFPROBE, "-v", "error", "-show_entries",
           "stream=index,codec_type,width,height,pix_fmt,r_frame_rate,avg_frame_rate,start_time,nb_frames,"
           "nb_read_frames,duration,bit_rate,sample_rate,channels,color_primaries,color_transfer,"
           "color_space,color_range:format=duration,bit_rate", "-of", "json"]
    if count:
        cmd += ["-count_frames"]
    out = run(cmd + [path], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise VideoError(f"영상을 읽을 수 없습니다: {os.path.basename(path)}")
    data = json.loads(out.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None:
        raise VideoError(f"영상이 들어 있지 않은 파일입니다: {os.path.basename(path)}")
    fps = Fraction(v.get("r_frame_rate") or v.get("avg_frame_rate") or "30/1")
    if fps <= 0:
        fps = Fraction(30)
    n = int(v.get("nb_read_frames") or v.get("nb_frames") or 0)
    vdur = float(v.get("duration") or 0)
    duration = float(data.get("format", {}).get("duration") or 0)
    if n <= 0:
        n = int(round(duration * fps))
    vb = v.get("bit_rate") or data.get("format", {}).get("bit_rate")
    color = {k: v.get(k) for k in ("color_primaries", "color_transfer", "color_space", "color_range")
             if v.get(k) and v.get(k) != "unknown"}
    audio = None
    if a is not None:
        audio = {"sample_rate": int(a.get("sample_rate") or 48000), "channels": int(a.get("channels") or 2)}
    try:
        avg = Fraction(v.get("avg_frame_rate") or "0/1")
    except (ValueError, ZeroDivisionError):
        avg = Fraction(0)
    cfr = avg > 0 and abs(float(avg - fps)) < 1e-3                 # 프레임 간격이 고른 영상 (빨리 찾아가기 가능)
    return {"path": path, "w": int(v["width"]), "h": int(v["height"]), "fps": fps, "n": n,
            "duration": duration, "vbitrate": int(vb) if vb else None, "audio": audio, "color": color,
            "cfr": cfr, "start": float(v.get("start_time") or 0), "vdur": vdur or duration, "pix": v.get("pix_fmt") or "",
            "fast": n if count else _fast_count(v, duration)}


def frame_times(path):
    """프레임마다의 시각(초, 첫 프레임이 0) — 영상을 풀지 않고 (간격이 들쭉날쭉한 영상을 시간에 맞추려고)."""
    out = run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", path],
              capture_output=True, text=True, encoding="utf-8").stdout
    t = []
    for x in out.splitlines():
        a = x.split(",")
        if a[0] not in ("", "N/A") and "D" not in (a[1] if len(a) > 1 else ""):
            t.append(float(a[0]))
    t.sort()
    return [x - t[0] for x in t]


class FrameSource:
    """영상 한 개의 프레임을 번호로 꺼낸다.

    spec=(W, H, fps) 를 주면 그 규격으로 바꿔서 읽는다 (첫 영상 규격에 맞출 때).
    최근에 읽은 프레임 몇 장을 기억해 두어, 같은 프레임을 다시 달라고 하면 바로 돌려준다.
    """

    def __init__(self, path, spec=None, cache=48):
        self.info = probe(path)
        self.path = path
        i = self.info
        W, H, fps = spec if spec else (i["w"], i["h"], i["fps"])
        fps = fps or i["fps"]                     # spec 의 fps 가 None 이면 원래 초당 프레임 수 그대로
        self.W, self.H, self.fps = W, H, Fraction(fps)
        self.converted = (i["w"], i["h"], i["fps"]) != (W, H, self.fps)
        if self.converted and abs(i["w"] / i["h"] - W / H) > 0.01:
            raise VideoError(f"화면 비율이 첫 번째 영상과 달라서 이어 붙일 수 없습니다: "
                             f"{os.path.basename(path)} ({i['w']}x{i['h']}, 첫 영상 {W}x{H})")
        f = []
        if (i["w"], i["h"]) != (W, H):
            f.append(f"scale={W}:{H}:flags=lanczos+accurate_rnd+full_chroma_int+full_chroma_inp")
        if i["fps"] != self.fps:
            f.append(f"fps={self.fps.numerator}/{self.fps.denominator}")
        self._base = f
        self.n = self._count() if i["fps"] != self.fps else i["n"]
        self.last = self.n - 1
        self._cap = cache
        self._cache = OrderedDict()
        self._proc, self._next = None, None
        self._size = W * H * 3

    def _count(self):
        vf = ",".join(self._base + ["scale=8:8"])
        out = run([FFMPEG, "-v", "error", "-i", self.path, "-vf", vf, "-f", "rawvideo",
                   "-pix_fmt", "gray", "-"], capture_output=True).stdout
        return len(out) // 64

    SEEK_MIN = 12     # 이 번호보다 뒤를 처음 읽을 때는 처음부터 풀지 않고 그 근처로 바로 찾아간다

    def _open(self, start):
        self.close()
        i = self.info
        ts = None
        if start >= self.SEEK_MIN and not i.get("cfr") and i["fps"] == self.fps:       # 간격이 들쭉날쭉: 장마다의 시각으로 찾아간다
            if not hasattr(self, "_ts"):
                self._ts = frame_times(self.path)
            ts = self._ts if len(self._ts) == i["n"] else None
        if start >= self.SEEK_MIN and (i.get("cfr") or ts) and i["fps"] == self.fps:
            # 시간으로 찾아가기: 바로 앞 키프레임부터 풀고, 원래 시각(copyts)이 start번 프레임 시각 이상인 것부터 받는다
            thr = i.get("start", 0.0) + ((ts[start - 1] + ts[start]) / 2 if ts else (start - 0.5) / float(self.fps))
            vf = ",".join(self._base + [f"select=gte(t\\,{thr:.6f})", f"scale=flags={SWS_IN}{in_matrix(i.get('color'))}", "format=bgr24"])
            pre = ["-ss", f"{max(0.0, thr - 1.5):.6f}", "-copyts"]
        else:
            vf = ",".join(self._base + [f"select=gte(n\\,{start})", f"scale=flags={SWS_IN}{in_matrix(i.get('color'))}",
                                        "format=bgr24"])
            pre = []
        self._proc = subprocess.Popen(
            [FFMPEG, "-v", "error"] + pre + ["-i", self.path, "-vf", vf, "-fps_mode", "passthrough",
             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_flags())
        self._next = start

    def get(self, n):
        n = int(min(max(n, 0), self.last))
        if n in self._cache:
            self._cache.move_to_end(n)
            return self._cache[n]
        if self._proc is None or n < self._next or n > self._next + 90:
            self._open(n)
        while self._next <= n:
            buf = bytearray(self._size)
            view, got = memoryview(buf), 0
            while got < self._size:
                k = self._proc.stdout.readinto(view[got:])
                if not k:
                    break
                got += k
            if got < self._size:      # 영상이 생각보다 일찍 끝남
                self.last = self._next - 1
                self.close()
                return self.get(n)
            f = np.frombuffer(buf, np.uint8).reshape(self.H, self.W, 3)
            self._cache[self._next] = f
            if len(self._cache) > self._cap:
                self._cache.popitem(last=False)
            self._next += 1
        return self._cache[n]

    def close(self):
        if self._proc is not None:
            try:
                self._proc.stdout.close()
                self._proc.kill()
                self._proc.wait()
            except Exception:
                pass
        self._proc, self._next = None, None


def read_frames(path, start, count, size=None):
    """start번 프레임부터 count장을 BGR uint8 배열(N,H,W,3)로 읽는다 (시험·검수용)."""
    if size is None:
        i = probe(path, count=False)
        w, h = i["w"], i["h"]
    else:
        w, h = size
    vf = f"select='between(n,{start},{start + count - 1})'"
    if size:
        vf += f",scale={w}:{h}:flags=area"
    raw = run([FFMPEG, "-v", "error", "-i", path, "-vf", vf, "-fps_mode", "vfr",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


# 색 행렬 (중간본 34): 원본을 읽을 때는 원본 태그의 행렬(bt709 등)로 풀리는데, 만든 조각을 쓸 때 기본값(bt601)으로 다시 싸면
# 원본 그대로 지나가는 구간과 처리한 조각의 밝기·색이 달라져 조각 경계에서 툭 바뀐다(얼굴 L +1.8). 원본 태그와 같은 행렬로 싸고 태그도 붙인다.
_MATRIX = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020", "bt2020c": "bt2020"}


def out_matrix(color):
    """BGR → YUV 로 쌀 때 scale 필터에 붙일 행렬·범위 (원본 태그를 모르면 빈 글자 = 예전처럼 기본값)."""
    m = _MATRIX.get((color or {}).get("color_space") or "")
    if not m:
        return ""
    rng = "pc" if (color or {}).get("color_range") == "pc" else "tv"
    return f":out_color_matrix={m}:out_range={rng}"


def in_matrix(color):
    """YUV → BGR 로 풀 때의 행렬·범위 (쌀 때와 똑같이 — ffmpeg 판마다 태그를 따르는지 달라도 같은 값이 나오게)."""
    m = _MATRIX.get((color or {}).get("color_space") or "")
    if not m:
        return ""
    rng = "pc" if (color or {}).get("color_range") == "pc" else "tv"
    return f":in_color_matrix={m}:in_range={rng}"


def color_tags(color):
    """원본의 색 정보 태그를 그대로 붙이는 인코딩 인자 (값이 있는 것만)."""
    tag = {"color_primaries": "-color_primaries", "color_transfer": "-color_trc",
           "color_space": "-colorspace", "color_range": "-color_range"}
    out = []
    for k, v in (color or {}).items():
        if v and k in tag:
            out += [tag[k], v]
    return out


def quality_args(ref_bitrate, color=None):
    """원본보다 약간 높은 화질로 저장하는 인코딩 설정.

    CRF 16 으로 화질을 지키되, 비트레이트가 원본의 2배를 넘지 않게 묶는다.
    """
    args = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"]
    if ref_bitrate:
        args += ["-maxrate", str(int(ref_bitrate * 2)), "-bufsize", str(int(ref_bitrate * 4))]
    return args + color_tags(color)


class Writer:
    """BGR 프레임을 받아 H.264 영상으로 저장한다 (소리는 나중에 합친다)."""

    def __init__(self, path, w, h, fps, ref_bitrate=None, color=None):
        fps = Fraction(fps)
        self.p = subprocess.Popen(
            [FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-s", f"{w}x{h}", "-r", f"{fps.numerator}/{fps.denominator}", "-i", "-",
             "-vf", f"scale=flags={SWS_OUT}:sws_dither=none{out_matrix(color)},format=yuv420p"]
            + quality_args(ref_bitrate, color) + [path],
            stdin=subprocess.PIPE, creationflags=_flags())
        self.count = 0

    def write(self, frame):
        self.p.stdin.write(np.ascontiguousarray(frame, np.uint8).tobytes())
        self.count += 1

    def close(self):
        self.p.stdin.close()
        if self.p.wait() != 0:
            raise VideoError("영상을 저장하지 못했습니다.")

    def close_quietly(self):
        try:
            self.p.stdin.close()
        except Exception:
            pass
        self.p.kill()
        self.p.wait()


def unique_path(path):
    """같은 이름의 파일이 있으면 '이름 (2).확장자', '이름 (3).확장자' 처럼 번호를 붙인다."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(f"{base} ({k}){ext}"):
        k += 1
    return f"{base} ({k}){ext}"


def output_path(src, suffix, ext):
    """원본과 같은 폴더에 '원본이름_suffix.ext' 로 저장할 경로 (겹치면 번호를 붙인다)."""
    folder = os.path.dirname(os.path.abspath(src))
    stem = os.path.splitext(os.path.basename(src))[0]
    return unique_path(os.path.join(folder, f"{stem}_{suffix}{ext}"))

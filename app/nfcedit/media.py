"""영상 파일 정보 읽기와 작은 그림(썸네일). ffprobe/ffmpeg만 쓰고 무거운 라이브러리는 부르지 않는다."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import sys
from fractions import Fraction

from nfcore.model import Media, new_id
from nfcore.time import TPS

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
EXTS = (".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".wav", ".mp3", ".m4a", ".aac", ".flac") + IMAGE_EXTS
from nfcore.proc import KW as _NOWIN    # 창 없이, 뒤 작업이면 낮은 우선순위로


def tools():
    home = os.environ.get("NFC_HOME")              # 설치된 NO FRAME CAT의 도구 폴더
    if home:
        ext = ".exe" if sys.platform == "win32" else ""
        ff, fp = os.path.join(home, "tools", "ffmpeg" + ext), os.path.join(home, "tools", "ffprobe" + ext)
        if os.path.exists(ff) and os.path.exists(fp):
            return ff, fp
    try:
        from nfcapp import config
        return config.ffmpeg_paths()
    except Exception:       # noqa: BLE001
        return "ffmpeg", "ffprobe"


def signature(path):
    """파일 지문: 크기 + 수정 시각 + 앞부분 64KB. 같은 파일인지, 바뀌었는지 알아본다."""
    st = os.stat(path)
    h = hashlib.sha1(f"{st.st_size}|{int(st.st_mtime)}".encode())
    with open(path, "rb") as f:
        h.update(f.read(65536))
    return h.hexdigest()[:16]


def _rate(s):
    try:
        f = Fraction(s)
        return (f.numerator, f.denominator) if f > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def probe(path, fps):
    """파일 하나 → Media. fps: 타임라인의 초당 프레임 수. 길이는 타임라인 프레임에 맞춰 내림한다."""
    _, ffprobe = tools()
    if path.lower().endswith(IMAGE_EXTS):
        from nfcore.ops import IMAGE_DUR
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace", **_NOWIN)
        v = (json.loads(r.stdout or "{}").get("streams") or [None])[0] if not r.returncode else None
        if not v or not v.get("width"):
            raise ValueError(f"이미지를 읽지 못했습니다: {os.path.basename(path)}")
        return Media(id=new_id("m"), path=os.path.abspath(path), kind="image", dur=IMAGE_DUR,
                     size=(int(v["width"]), int(v["height"])), audio=False, sig=signature(path))
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate,duration",
                        "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace", **_NOWIN)
    if r.returncode:
        raise ValueError(f"영상 정보를 읽지 못했습니다: {os.path.basename(path)}")
    d = json.loads(r.stdout or "{}")
    streams = d.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = any(s.get("codec_type") == "audio" for s in streams)
    secs = float((d.get("format") or {}).get("duration") or (v or {}).get("duration") or 0)
    if secs <= 0:
        raise ValueError(f"길이를 알 수 없는 파일입니다: {os.path.basename(path)}")
    unit = TPS * fps[1] // fps[0]
    frames = int(secs * fps[0] / fps[1] + 1e-6)
    if v:
        src_fps = _rate(v.get("avg_frame_rate") or "") or _rate(v.get("r_frame_rate") or "")
        return Media(id=new_id("m"), path=os.path.abspath(path), kind="video", dur=frames * unit, fps=src_fps,
                     size=(int(v.get("width") or 0), int(v.get("height") or 0)), audio=a, sig=signature(path))
    if a:
        return Media(id=new_id("m"), path=os.path.abspath(path), kind="audio", dur=frames * unit,
                     audio=True, sig=signature(path))
    raise ValueError(f"영상이나 소리가 없는 파일입니다: {os.path.basename(path)}")


def thumbnail(path, cache_dir, sig, at=1.0, width=192):
    """작은 그림을 data URI로. 같은 파일이면 캐시에서 꺼낸다. 실패하면 빈 글자."""
    out = os.path.join(cache_dir, f"{sig}_{width}.jpg")
    if not os.path.exists(out):
        os.makedirs(cache_dir, exist_ok=True)
        ffmpeg, _ = tools()
        r = subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{at}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={width}:-2", "-q:v", "5", out], capture_output=True, **_NOWIN)
        if r.returncode or not os.path.exists(out):
            r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", path, "-frames:v", "1",
                                "-vf", f"scale={width}:-2", "-q:v", "5", out], capture_output=True, **_NOWIN)
            if not os.path.exists(out):
                return ""
    with open(out, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def frame_jpeg(path, at, width=1280, zoom=None):
    """영상 한 장을 data URI로 (편집용 정지 화면). zoom: (배율, 기준점 x, y) 펀치 인."""
    crop = "crop=iw/{0}:ih/{0}:(iw-ow)*{1}:(ih-oh)*{2},".format(*zoom) if zoom else ""
    ffmpeg, _ = tools()
    r = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, at - .01):.4f}", "-i", path, "-frames:v", "1",      # 조금 앞에서 찾아야 바로 그 프레임이 나온다
                        "-vf", f"{crop}scale='min({width},iw)':-2", "-q:v", "3", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                       capture_output=True, **_NOWIN)
    if r.returncode or not r.stdout:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()


def image_preview(path, cache_dir, sig, size=1600):
    """이미지 미리보기 PNG를 data URI로 (투명한 곳 그대로)."""
    out = os.path.join(cache_dir, f"{sig}_img{size}.png")
    if not os.path.exists(out):
        os.makedirs(cache_dir, exist_ok=True)
        ffmpeg, _ = tools()
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", path, "-frames:v", "1", "-vf",
                        f"format=rgba,scale='min({size},iw)':'min({size},ih)':force_original_aspect_ratio=decrease", out],
                       capture_output=True, **_NOWIN)
        if not os.path.exists(out):
            return ""
    with open(out, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


_BLACK_LOCK = threading.Lock()
_BLACK_CHECKED = {}


def _black_ok(path):
    """예전 판에서 만들다 깨진 검은 화면 파일이 남아 있을 수 있어, 실행마다 한 번 길이를 확인한다 (깨졌으면 지움)."""
    st = os.stat(path)
    k = (path, st.st_mtime_ns, st.st_size)
    if k not in _BLACK_CHECKED:
        _, ffprobe = tools()
        r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, **_NOWIN)
        rows = [x.split(",") for x in r.stdout.split()]
        ok = r.returncode == 0 and {t for t, *_ in rows} >= {"video", "audio"} and all(
            float(d) > 590 for _, d in rows if d not in ("", "N/A"))
        _BLACK_CHECKED[k] = ok
        if not ok:
            try:
                os.remove(path)
            except OSError:
                pass
    return _BLACK_CHECKED[k]


def black_clip(cache_dir, fps, wait=True):
    """빈자리에 틀 검은 화면 (10분짜리, 무음 소리 포함). 화면에서 늘려 보이므로 작게 만들어 금방 끝난다.
    한 번에 하나만 만들고, 다 만든 뒤에만 보이게 한다. wait=False면 다른 곳에서 만드는 중일 때 기다리지 않고 None."""
    size = (128, 72)
    out = os.path.join(cache_dir, f"black2_{fps[0]}_{fps[1]}.mp4")
    if os.path.exists(out) and _black_ok(out):
        return out
    if not _BLACK_LOCK.acquire(blocking=wait):
        return None
    try:
        if os.path.exists(out) and _black_ok(out):
            return out
        os.makedirs(cache_dir, exist_ok=True)
        part = out + ".part.mp4"
        ffmpeg, _ = tools()
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c=black:s={size[0]}x{size[1]}:r={fps[0]}/{fps[1]}:d=600",
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "600", "-shortest",
                        "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-g", str(2 * fps[0] // fps[1]),
                        "-c:a", "aac", "-b:a", "32k", part], capture_output=True, **_NOWIN)
        os.replace(part, out)      # 다 만든 뒤에만 보이게 (만드는 중인 파일을 재생기가 열지 않게)
        return out
    finally:
        _BLACK_LOCK.release()


def _beside(src, suffix, ext):
    """원본과 같은 폴더에 '원본이름_suffix.ext' (겹치면 번호)."""
    folder = os.path.dirname(os.path.abspath(src))
    stem = os.path.splitext(os.path.basename(src))[0]
    out, n = os.path.join(folder, f"{stem}_{suffix}{ext}"), 2
    while os.path.exists(out):
        out = os.path.join(folder, f"{stem}_{suffix}_{n}{ext}")
        n += 1
    return out


def save_frame(path, at, is_end=False):
    """at초의 프레임을 원본 크기 PNG로. 영상 맨 끝이면 실제 마지막 프레임을 쓴다."""
    ffmpeg, _ = tools()
    out = _beside(path, "lastframe", ".png")
    if is_end:
        cmd = [ffmpeg, "-v", "error", "-y", "-sseof", "-3", "-i", path, "-update", "1", "-q:v", "1", out]
    else:
        cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{max(0.0, at):.6f}", "-i", path, "-frames:v", "1", out]
    r = subprocess.run(cmd, capture_output=True, **_NOWIN)
    if r.returncode or not os.path.exists(out):
        raise ValueError("마지막 프레임을 저장하지 못했습니다")
    return out


def save_tail(path, start, seconds):
    """start초부터 seconds초를 영상으로 (화질을 거의 그대로, 소리 포함)."""
    ffmpeg, _ = tools()
    out = _beside(path, "tail", ".mp4")
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.6f}", "-i", path, "-t", f"{seconds:.6f}",
           "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium", "-crf", "14",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, **_NOWIN)
    if r.returncode or not os.path.exists(out):
        raise ValueError("끝부분 영상을 저장하지 못했습니다")
    return out


def conform_info(plan):
    """프레임 정리 계획 → 미디어에 남길 요약 (타임라인 길이 n과 사용자에게 보일 설명)."""
    t = plan.get("type", "")
    fin = plan.get("fps_in") or 0
    info = {"n": len(plan.get("map") or ()), "type": t, "fps_in": round(float(fin), 3)}
    if t == "dup":
        info["dropped"] = int(plan.get("dropped") or (plan.get("n_in", 0) - info["n"]))
    elif t == "uneven":
        info["made"] = int(plan.get("interpolated") or 0)
    return info


def conform_text(c, short=False):
    """프레임 정리 설명. c: Media.conform. 정리하지 않으면 빈 글."""
    t = (c or {}).get("type", "")
    f = c.get("fps_in") if c else 0
    fs = f"{f:g}fps" if f else "24fps가 아닌"
    if c and c.get("skipped"):              # 편집 화면이 24fps가 아니라 정리하지 않은 경우
        if t != "dup":
            return ""
        return f"실제 24fps 영상 · 복사 프레임 {c.get('dropped', 0)}장 있음" if short else \
            (f"{fs} 파일이지만 실제로는 24fps로 만든 영상입니다 (복사 프레임 {c.get('dropped', 0)}장). "
             "편집 화면이 24fps가 아니어서 복사 프레임 때문에 끊겨 보일 수 있습니다.")
    if t == "dup":
        if short:
            return f"실제 24fps 영상 · 복사 프레임 {c.get('dropped', 0)}장 뺌"
        return (f"{fs} 파일이지만 실제로는 24fps로 만든 영상입니다. 끼어 있는 복사 프레임 {c.get('dropped', 0)}장만 빼서 "
                "원래 24장을 그대로 씁니다 (새로 만드는 프레임 없음).")
    if t == "drop":
        if short:
            return f"{fs} 영상 · 다섯 장 중 한 장을 빼서 24fps"
        return (f"변환 흔적이 없는 {fs} 영상입니다. 다섯 장 중 한 장을, 뺀 뒤 움직임이 가장 고르게 남는 자리에서 빼서 "
                "24fps로 맞춥니다 (새로 만드는 프레임 없음).")
    if t == "uneven":
        if short:
            return f"{fs} 영상(간격 불규칙) · 24fps로 고르게"
        return (f"프레임 간격이 고르지 않은 {fs} 영상입니다. 24fps 시간 위치에 맞추면서, 실제 프레임이 없는 자리 "
                f"{c.get('made', 0)}장은 앞뒤 프레임 사이로 채웁니다.")
    if t == "vfr":
        return "프레임 간격이 일정하지 않은 영상 · 시각에 맞춰 24fps로" if short else \
            (f"프레임 간격이 일정하지 않은 영상입니다 (평균 {fs}). 24fps 시간마다 그 시각에 가장 가까운 실제 프레임을 골라 "
             "소리와 어긋나지 않게 맞춥니다 (새로 만드는 프레임 없음).")
    if t == "other":
        return f"{fs} 영상 · 24fps 시간에 가장 가까운 프레임을 씀" if short else \
            f"{fs} 영상입니다. 24fps 시간 위치에 가장 가까운 실제 프레임을 골라 씁니다 (새로 만드는 프레임 없음)."
    return ""

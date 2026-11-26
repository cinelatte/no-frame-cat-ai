"""마지막 프레임 저장(_lastframe.png), 끝부분 영상 저장(_tail.mp4)."""
import cv2

from . import io as _io
from .io import VideoError, output_path, quality_args, run

TAIL_SEC = 2.0


def _last_frame(path, info):
    """영상 끝 몇 초만 풀어서 마지막으로 나오는 프레임을 돌려준다 (처음부터 풀지 않아 빠르다)."""
    import numpy as np
    w, h = info["w"], info["h"]
    size = w * h * 3
    for back in (3, 10, None):              # 끝에서 3초 -> 10초 -> 처음부터
        cmd = [_io.FFMPEG, "-v", "error"] + (["-sseof", f"-{back}"] if back else []) + \
              ["-i", path, "-vf", f"scale=flags={_io.SWS_IN},format=bgr24", "-f", "rawvideo", "-"]
        raw = run(cmd, capture_output=True).stdout
        if len(raw) >= size:
            k = len(raw) // size
            return np.frombuffer(raw[(k - 1) * size:k * size], np.uint8).reshape(h, w, 3)
    raise VideoError("마지막 프레임을 읽지 못했습니다.")


def save_last_frame(path):
    """영상의 실제 맨 마지막 프레임을 원본 해상도 PNG 로 저장한다. 저장한 경로를 돌려준다."""
    frame = _last_frame(path, _io.probe(path, count=False))
    out = output_path(path, "lastframe", ".png")
    ok, buf = cv2.imencode(".png", frame)
    if not ok:
        raise VideoError("마지막 프레임을 저장하지 못했습니다.")
    with open(out, "wb") as fh:           # 한글 경로에서도 저장되도록 직접 쓴다
        fh.write(buf.tobytes())
    return out


def save_tail(path, seconds=TAIL_SEC):
    """영상의 마지막 seconds 초를 영상 파일로 저장한다 (소리 포함). 저장한 경로를 돌려준다."""
    info = _io.probe(path)
    fps = info["fps"]
    count = min(info["n"], max(1, round(float(fps) * seconds)))
    start = info["n"] - count
    out = output_path(path, "tail", ".mp4")
    cmd = [_io.FFMPEG, "-v", "error", "-y", "-i", path,
           "-vf", f"select=gte(n\\,{start}),setpts=PTS-STARTPTS",
           "-r", f"{fps.numerator}/{fps.denominator}", "-frames:v", str(count)]
    cmd += quality_args(info["vbitrate"], info["color"])
    if info["audio"]:
        t0 = start / float(fps)
        cmd += ["-af", f"atrim=start={t0:.6f},asetpts=PTS-STARTPTS", "-c:a", "aac", "-b:a", "256k"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", out]
    r = run(cmd, capture_output=True)
    if r.returncode != 0:
        raise VideoError("끝부분 영상을 저장하지 못했습니다.")
    return out

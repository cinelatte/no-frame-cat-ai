"""영상 읽기/쓰기 도우미 (ffmpeg 파이프 사용)."""
import json
import subprocess

import numpy as np


def probe(path):
    """영상의 가로, 세로, 프레임 수, 초당 프레임 수를 돌려준다."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=width,height,r_frame_rate,nb_read_frames",
         "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return {"w": int(s["width"]), "h": int(s["height"]),
            "n": int(s["nb_read_frames"]), "fps": float(num) / float(den)}


def read_frames(path, start, count, size=None):
    """start번 프레임부터 count장을 BGR uint8 배열(N,H,W,3)로 읽는다.

    size=(w,h)를 주면 그 크기로 줄여서 읽는다.
    """
    info = probe(path) if size is None else None
    w, h = size if size else (info["w"], info["h"])
    vf = f"select='between(n,{start},{start + count - 1})'"
    if size:
        vf += f",scale={w}:{h}:flags=area"
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", vf, "-fps_mode", "vfr",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


class Writer:
    """BGR 프레임을 받아 H.264 영상으로 저장한다 (소리는 나중에 합친다)."""

    def __init__(self, path, w, h, fps, crf=14):
        self.p = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
             "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264",
             "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", path],
            stdin=subprocess.PIPE)

    def write(self, frame):
        self.p.stdin.write(np.ascontiguousarray(frame, np.uint8).tobytes())

    def close(self):
        self.p.stdin.close()
        self.p.wait()

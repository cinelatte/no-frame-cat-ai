"""소리 손질 결과 파일 만들기 (편집기 쪽. PyTorch 없이 돈다).

결과는 언제나 WAV 48kHz 스테레오 24비트이고, 시간 0이 원본 파일의 시간 0과 같다
(영상 속 소리가 조금 늦게 시작하면 그만큼 앞에 무음을 둔다) → 섞을 때 원본과 똑같이 -ss 로 자른다.
  1) 배경음악 없애기(spec["bgm"]가 있으면): NO BGM CAT 일꾼이 sep-*.wav 를 만든다. 판단 결과(est-*)는 소재마다 남겨 두어
     '더 강하게'·'대사만 남기기'로 바꿔도 처음부터 다시 판단하지 않는다.
  2) 시간 맞추기 + 구간 채우기(spec["fills"]) → snd-*.wav (+ 파형)
"""
from __future__ import annotations

import json
import os
import subprocess
import wave

import numpy as np

from nfcore.proc import KW as NOWIN
from nfcore.resolve import cache_key
from nfcore.time import TPS

from . import fill as fillmod

SR = 48000
WAVE_RATE = 100


def sep_key(sig, bgm):
    return cache_key("sep", sig, bool(bgm.get("strong")), bool(bgm.get("voice")), bool(bgm.get("denoise")),
                     bool(bgm.get("loud")))


def result_key(sig, spec):
    bgm = spec.get("bgm")
    return cache_key("snd", sig, sep_key(sig, bgm) if bgm else "", [list(map(int, r)) for r in spec.get("fills", [])])


def folder(root):
    return os.path.join(root, "sound")


def result_path(root, sig, spec):
    return os.path.join(folder(root), result_key(sig, spec) + ".wav")


def wave_file(path):
    return path[:-4] + ".wave"


def _offset(fp, path):
    """소리 줄기가 파일 시작보다 늦게 시작하는 길이(초)."""
    r = subprocess.run([fp, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=start_time:format=start_time",
                        "-of", "json", path], capture_output=True, **NOWIN)
    try:
        d = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
        s = float((d.get("streams") or [{}])[0].get("start_time") or 0)
        f = float((d.get("format") or {}).get("start_time") or 0)
        return max(0.0, s - f) if abs(s - f) < 5 else 0.0
    except (ValueError, TypeError, IndexError):
        return 0.0


def decode(ff, path):
    r = subprocess.run([ff, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(SR),
                        "-f", "f32le", "-"], capture_output=True, **NOWIN)
    if r.returncode:
        raise RuntimeError("소리를 풀지 못했습니다: " + r.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(r.stdout[: len(r.stdout) // 8 * 8], np.float32).reshape(-1, 2)


def write_wav24(path, x):
    v = (np.clip(x, -1.0, 1.0) * 8388607.0).round().astype("<i4")
    b = v.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :3]
    part = path + ".part"
    with wave.open(part, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(SR)
        w.writeframes(b.tobytes())
    os.replace(part, path)


def peaks(x):
    """파형 칸 (1초 100칸, 0~255) — prep.make_wave 와 같은 꼴."""
    per = SR // WAVE_RATE
    n = len(x) // per
    if n == 0:
        return b""
    m = np.abs(x[: n * per]).max(axis=1).reshape(n, per).max(axis=1)
    return bytes(np.minimum(255, (np.clip(m, 0, 1) ** 0.6 * 255).astype(int)).astype(np.uint8))


def make(root, media, spec, tools, worker=None, progress=lambda f, m: None, cancelled=lambda: False):
    """→ 결과 WAV 경로. worker: runner.Worker (배경음악 없애기를 할 때만 필요)."""
    ff, fp = tools
    out = result_path(root, media.sig, spec)
    if os.path.exists(out) and os.path.exists(wave_file(out)):
        return out
    os.makedirs(folder(root), exist_ok=True)
    base, bgm = media.path, spec.get("bgm")
    if bgm:
        sep = os.path.join(folder(root), sep_key(media.sig, bgm) + ".wav")
        if not os.path.exists(sep):
            job = {"src": media.path, "out": sep + ".part.wav",
                   "jobdir": os.path.join(folder(root), cache_key("est", media.sig)),
                   "strength": 0.75 if bgm.get("strong") else 0.50,
                   "voice": bool(bgm.get("voice")), "denoise": bool(bgm.get("denoise")), "loud": bool(bgm.get("loud"))}
            if not worker.run(job, lambda f, m: progress(0.92 * f, m), cancelled):
                return None
            os.replace(job["out"], sep)
        base = sep
    progress(0.93, "소리를 맞추는 중입니다")
    x = decode(ff, base)
    off = int(round(_offset(fp, media.path) * SR))
    if off:
        x = np.concatenate([np.zeros((off, 2), np.float32), x])
    fl = [(a / TPS * SR, b / TPS * SR, "bg") for a, b in spec.get("fills", [])]
    if fl:
        progress(0.95, "구간을 채우는 중입니다")
        x = fillmod.apply(x, fillmod.plan(x, SR, fl))
    if cancelled():
        return None
    write_wav24(out, x)
    with open(wave_file(out) + ".part", "wb") as f:
        f.write(peaks(x))
    os.replace(wave_file(out) + ".part", wave_file(out))
    progress(1.0, "끝났습니다")
    return out

"""재생 준비물: 가벼운 사본, 섞은 소리 조각, 소리 파형. 전부 캐시 폴더에 두고 파일 이름(열쇠)으로 다시 쓴다.

- 가벼운 사본: 1080까지 (1080 이하는 원래 크기, 4K는 1080), 키프레임 6프레임마다. 소리는 그대로 둔다.
- 섞은 소리: 타임라인을 10초 조각으로 나눠 섞는다. 편집하면 바뀐 조각만 다시 섞는다.
- 파형: 1초에 100칸, 칸마다 가장 큰 소리 (0~255).
- 캐시 위치: 빠르고(NVMe > SSD) 여유 있는 드라이브를 처음에 한 번 고른다. 한도 20GB, 넘으면 오래된 것부터 지운다.
"""
from __future__ import annotations

import array
import base64
import json
import os
import shutil
import string
import subprocess
import sys

from nfcore.resolve import cache_key
from nfcore.time import TPS

from .media import tools

NOWIN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
CHUNK = 10 * TPS
PROXY_H = 1080
PROXY_VER = 1
LIMIT = 20 * 2**30
WAVE_RATE = 100                 # 파형 칸 / 초
FOLDERS = ("proxy", "mix", "wave", "thumb")


# ── 캐시 위치 ─────────────────────────────────────────────

def _drive_kinds():
    """Windows 드라이브별 종류 {'E': 'NVMe', 'C': 'SSD', ...}. 알 수 없으면 빈 dict."""
    if os.name != "nt":
        return {}
    ps = ("Get-Partition | Where-Object DriveLetter | ForEach-Object { $d = $_ | Get-Disk; "
          "$m = ($d | Get-PhysicalDisk).MediaType; '{0} {1} {2}' -f $_.DriveLetter, $d.BusType, $m }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                           timeout=20, **NOWIN)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            bus, media = parts[1], (parts[2] if len(parts) > 2 else "")
            out[parts[0].upper()] = "NVMe" if bus == "NVMe" else "USB" if bus == "USB" else media or bus
    return out


def choose_root(default):
    """캐시를 둘 곳. 여유 30GB 이상인 내장 드라이브 중 NVMe > SSD > 나머지, 같으면 여유가 큰 쪽."""
    if os.name != "nt":
        return default
    kinds = _drive_kinds()
    best = None
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if not os.path.exists(root):
            continue
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root) != 3:        # 3 = 내장(고정) 드라이브
            continue
        kind = kinds.get(letter, "")
        if kind == "USB":
            continue
        try:
            free = shutil.disk_usage(root).free
        except OSError:
            continue
        if free < 30 * 2**30:
            continue
        score = (3 if kind == "NVMe" else 2 if kind == "SSD" else 0 if kind == "HDD" else 1, free)
        if best is None or score > best[0]:
            best = (score, letter)
    if not best:
        return default
    if best[1] == os.path.splitdrive(default)[0].rstrip(":").upper():
        return default
    return f"{best[1]}:\\NoFrameCat_cache"


def cleanup(root, limit=LIMIT):
    """한도를 넘으면 오래 안 쓴 파일부터 지운다. 지운 바이트 수."""
    files = []
    for sub in FOLDERS:
        d = os.path.join(root, sub)
        if os.path.isdir(d):
            for e in os.scandir(d):
                if e.is_file():
                    st = e.stat()
                    files.append((max(st.st_atime, st.st_mtime), st.st_size, e.path))
    total = sum(f[1] for f in files)
    freed = 0
    for _, size, path in sorted(files):
        if total - freed <= limit:
            break
        try:
            os.remove(path)
            freed += size
        except OSError:
            pass
    return freed


def usage(root):
    n = 0
    for sub in FOLDERS:
        d = os.path.join(root, sub)
        if os.path.isdir(d):
            n += sum(e.stat().st_size for e in os.scandir(d) if e.is_file())
    return n


# ── 가벼운 사본 ───────────────────────────────────────────

def proxy_path(root, media):
    return os.path.join(root, "proxy", cache_key("proxy", media.sig, PROXY_H, PROXY_VER) + ".mp4")


def needs_proxy(media):
    return media.kind == "video"


def make_proxy(root, media, ctx=None):
    out = proxy_path(root, media)
    if os.path.exists(out):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    part = out + ".part.mp4"
    ffmpeg, _ = tools()
    cmd = [ffmpeg, "-v", "error", "-y", "-i", media.path, "-map", "0:v:0", "-map", "0:a:0?",
           "-vf", f"scale=-2:'min({PROXY_H},ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-g", "6", "-keyint_min", "6", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", part]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NOWIN)
    try:
        while p.poll() is None:
            if ctx:
                try:
                    ctx.check()
                except Exception:
                    p.kill()
                    raise
            try:
                p.wait(0.3)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if p.poll() is None:
            p.kill()
    err = p.stderr.read().decode("utf-8", "replace") if p.stderr else ""
    if p.returncode or not os.path.exists(part):
        try:
            os.remove(part)
        except OSError:
            pass
        raise RuntimeError(f"가벼운 사본을 만들지 못했습니다: {os.path.basename(media.path)} {err[-200:]}")
    os.replace(part, out)
    return out


# ── 소리 섞기 ─────────────────────────────────────────────

def chunks(end):
    """타임라인을 10초 조각으로: [(번호, 시작, 길이)]"""
    out, i = [], 0
    while i * CHUNK < end:
        out.append((i, i * CHUNK, min(CHUNK, end - i * CHUNK)))
        i += 1
    return out


def chunk_segs(layout, t0, length):
    return [s for s in layout if s.start < t0 + length and t0 < s.start + s.dur]


def chunk_key(segs, t0, length, sigs):
    return cache_key("mix", t0, length, [(sigs.get(s.media, s.media), s.start, s.dur, s.src_in, s.fx) for s in segs])


def chunk_path(root, key):
    return os.path.join(root, "mix", key + ".wav")


def _mute_filters(seg, src_from, src_len):
    out = []
    for kind, p in seg.fx:
        if kind != "mute":
            continue
        for a, b in json.loads(p).get("ranges", []):
            a, b = max(a, src_from), min(b, src_from + src_len)
            if a < b:
                out.append(f"volume=0:enable='between(t,{(a - src_from) / TPS:.4f},{(b - src_from) / TPS:.4f})'")
    return out


def mix_chunk(root, segs, t0, length, media_by_id, key):
    """조각 하나를 섞어 WAV로. 이미 있으면 그대로."""
    out = chunk_path(root, key)
    if os.path.exists(out):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    ffmpeg, _ = tools()
    secs = length / TPS
    cmd, chains, n = [ffmpeg, "-v", "error", "-y"], [], 0
    for s in segs:
        m = media_by_id.get(s.media)
        if not m or not m.audio or not os.path.exists(m.path):
            continue
        a, b = max(s.start, t0), min(s.start + s.dur, t0 + length)
        src = s.src_in + (a - s.start)
        cmd += ["-ss", f"{src / TPS:.6f}", "-t", f"{(b - a) / TPS:.6f}", "-i", m.path]
        f = ["aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"] + _mute_filters(s, src, b - a)
        f.append(f"adelay=delays={(a - t0) / TPS * 1000:.3f}:all=1")
        chains.append(f"[{n}:a:0]" + ",".join(f) + f"[a{n}]")
        n += 1
    part = out + ".part.wav"
    if n == 0:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{secs:.6f}"]
    else:
        mix = "".join(f"[a{i}]" for i in range(n))
        mix += (f"amix=inputs={n}:normalize=0:dropout_transition=0," if n > 1 else "anull,")
        chains.append(mix + f"apad,atrim=0:{secs:.6f}[out]")
        cmd += ["-filter_complex", ";".join(chains), "-map", "[out]"]
    cmd += ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-f", "wav", part]
    r = subprocess.run(cmd, capture_output=True, **NOWIN)
    if r.returncode or not os.path.exists(part):
        try:
            os.remove(part)
        except OSError:
            pass
        raise RuntimeError("소리를 섞지 못했습니다: " + r.stderr.decode("utf-8", "replace")[-300:])
    os.replace(part, out)
    return out


def audio_edl(paths_lengths):
    def q(p):
        return f"%{len(p.encode('utf-8'))}%{p}"
    return "# mpv EDL v0\n" + "".join(f"{q(p)},0,{n / TPS:.6f}\n" for p, n in paths_lengths)


# ── 파형 ─────────────────────────────────────────────────

def wave_path(root, media):
    return os.path.join(root, "wave", cache_key("wave", media.sig, WAVE_RATE) + ".bin")


def make_wave(root, media):
    """파형 칸들(bytes). 1초 100칸, 칸마다 가장 큰 소리를 0~255로."""
    out = wave_path(root, media)
    if os.path.exists(out):
        with open(out, "rb") as f:
            return f.read()
    ffmpeg, _ = tools()
    rate, per = 8000, 8000 // WAVE_RATE
    r = subprocess.run([ffmpeg, "-v", "error", "-i", media.path, "-map", "0:a:0", "-ac", "1", "-ar", str(rate),
                        "-f", "s16le", "-"], capture_output=True, **NOWIN)
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    if sys.byteorder != "little":
        a.byteswap()
    peaks = bytearray()
    for i in range(0, len(a), per):
        part = a[i:i + per]
        v = max(max(part), -min(part)) if part else 0
        peaks.append(min(255, int((v / 32768) ** 0.6 * 255)))         # 작은 소리도 보이게 살짝 키움
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".part", "wb") as f:
        f.write(peaks)
    os.replace(out + ".part", out)
    return bytes(peaks)


def wave_b64(data):
    return base64.b64encode(data).decode()

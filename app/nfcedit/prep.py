"""재생 준비물: 가벼운 사본, 섞은 소리 조각, 소리 파형. 전부 캐시 폴더에 두고 파일 이름(열쇠)으로 다시 쓴다.

- 가벼운 사본: 1080까지 (1080 이하는 원래 크기, 4K는 1080), 키프레임 6프레임마다. 소리는 그대로 둔다.
- 섞은 소리: 타임라인을 10초 조각으로 나눠 섞는다. 편집하면 바뀐 조각만 다시 섞는다.
- 파형: 1초에 100칸, 칸마다 가장 큰 소리 (0~255).
- 전환: 전환이 덮는 구간만 결과 화면 크기로 만들어 둔다. 여분 프레임이 모자라면 끝 장면을 잠깐 멈춘 채로 섞는다.
- 이미지: 화면을 꽉 채우고 가운데를 기준으로 자른 10초짜리 정지 화면을 만들어, 클립 길이만큼 이어 튼다.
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
FOLDERS = ("proxy", "mix", "wave", "thumb", "render")
STILL_LEN = 10 * TPS            # 이미지 정지 화면 한 조각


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
    ffmpeg, _ = tools()
    cmd = [ffmpeg, "-v", "error", "-y", "-i", media.path, "-map", "0:v:0", "-map", "0:a:0?",
           "-vf", f"scale=-2:'min({PROXY_H},ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-g", "6", "-keyint_min", "6", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"]
    return _run(cmd, out, ctx, f"가벼운 사본을 만들지 못했습니다: {os.path.basename(media.path)}")


def _run(cmd, out, ctx, fail):
    """ffmpeg를 돌려 out을 만든다 (중간 파일에 쓰고 다 되면 이름 바꾸기). ctx로 멈출 수 있다."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    part = out + ".part.mp4"
    cmd = cmd + [part]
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
        raise RuntimeError(f"{fail} {err[-300:]}")
    os.replace(part, out)
    return out


# ── 화면 크기·이미지·전환 ─────────────────────────────────

def view_size(size):
    """준비물을 만들 화면 크기 (1080까지)."""
    w, h = size
    if h > PROXY_H:
        w, h = round(w * PROXY_H / h / 2) * 2, PROXY_H
    return int(w), int(h)


def _fill(w, h):
    """화면을 꽉 채우고 넘치는 부분은 가운데를 기준으로 자른다."""
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1"


def _rate(fps):
    return f"{fps[0]}/{fps[1]}"


def render_path(root, key):
    return os.path.join(root, "render", key + ".mp4")


def still_key(media, size, fps):
    return cache_key("still", media.sig, list(view_size(size)), list(fps), STILL_LEN)


def make_still(root, media, size, fps, ctx=None):
    """이미지 → 10초짜리 정지 화면 (투명한 곳은 검게). 소리 자리는 조용한 소리로 채운다.
    크기 맞추기는 한 장만 먼저 해 두고, 그 한 장을 이어 붙인다 (빠름)."""
    out = render_path(root, still_key(media, size, fps))
    if os.path.exists(out):
        return out
    w, h = view_size(size)
    sec = STILL_LEN / TPS
    ffmpeg, _ = tools()
    frame = out + ".frame.png"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", media.path, "-filter_complex",
                        f"color=c=black:s={w}x{h}[bg];[0:v]format=rgba,{_fill(w, h)}[fg];"
                        f"[bg][fg]overlay=shortest=1:format=auto,format=rgb24[v]", "-map", "[v]", "-frames:v", "1", frame],
                       capture_output=True, **NOWIN)
    if r.returncode or not os.path.exists(frame):
        raise RuntimeError(f"이미지를 읽지 못했습니다: {os.path.basename(media.path)} "
                           f"{r.stderr.decode('utf-8', 'replace')[-200:]}")
    cmd = [ffmpeg, "-v", "error", "-y", "-loop", "1", "-framerate", _rate(fps), "-t", f"{sec}", "-i", frame,
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a",
           "-t", f"{sec}", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", "-crf", "16",
           "-g", "6", "-keyint_min", "6", "-pix_fmt", "yuv420p", "-r", _rate(fps), "-c:a", "aac", "-b:a", "32k",
           "-movflags", "+faststart"]
    try:
        return _run(cmd, out, ctx, f"이미지를 준비하지 못했습니다: {os.path.basename(media.path)}")
    finally:
        try:
            os.remove(frame)
        except OSError:
            pass


def seam_spec(s, left, right, by, fps, size):
    """전환 하나를 만들 재료. 프레임 수로 계산한다.
    디졸브: 앞 장면이 경계 뒤로, 뒤 장면이 경계 앞으로 이어져야 하므로 여분이 없으면 끝 장면을 멈춘다.
    페이드: 앞 장면이 경계에서 가장 어두워지고(밝아지고) 뒤 장면이 거기서 살아난다 (여분이 필요 없음)."""
    f = TPS * fps[1] // fps[0]
    P, Q = s.pre // f, s.post // f
    dis = s.kind == "tr_dissolve"

    def side(c, at, need):
        m = by[c.media]
        if m.kind == "image":
            return {"path": m.path, "image": True, "at": 0.0, "hold": 0, "avail": need, "need": need}
        hold = 0
        if at < 0:
            hold, at = -at // f, 0
        avail = max(0, (m.dur - at) // f)
        if avail == 0:                          # 소재 끝: 마지막 프레임을 멈춰 쓴다
            at, avail = max(0, m.dur - f), 1
        return {"path": m.path, "image": False, "at": at / TPS, "hold": hold,
                "avail": min(avail, need - hold), "need": need}
    if dis:
        A = side(left, left.src_in + left.dur - s.pre, P + Q)
        B = side(right, right.src_in - s.pre, P + Q)
    else:
        A = side(left, left.src_in + left.dur - s.pre, P) if left and P else None
        B = side(right, right.src_in, Q) if right and Q else None
    return {"kind": s.kind, "fps": list(fps), "size": list(view_size(size)), "P": P, "Q": Q, "A": A, "B": B}


def render_seam(root, key, spec, ctx=None):
    """전환 구간을 만든다. 결과 길이는 정확히 P+Q 프레임."""
    out = render_path(root, key)
    if os.path.exists(out):
        return out
    w, h = spec["size"]
    fps = tuple(spec["fps"])
    rate = _rate(fps)
    n_all = spec["P"] + spec["Q"]
    sec = n_all * fps[1] / fps[0]
    ffmpeg, _ = tools()
    inputs, chains, labels = [], [], []
    for side in (spec["A"], spec["B"]):
        if not side:
            continue
        i = len(labels)
        if side["image"]:
            inputs += ["-loop", "1", "-framerate", rate, "-t", f"{sec + 1:.3f}", "-i", side["path"]]
            chains.append(f"color=c=black:s={w}x{h}:r={rate}[bg{i}];[{i}:v]format=rgba,{_fill(w, h)}[fg{i}];"
                          f"[bg{i}][fg{i}]overlay=shortest=1:format=auto,format=yuv420p,setsar=1,"
                          f"trim=end_frame={side['need']},setpts=N/({rate})/TB[s{i}]")
        else:
            inputs += ["-ss", f"{side['at']:.6f}", "-i", side["path"]]
            c = f"[{i}:v]fps={rate},{_fill(w, h)},format=yuv420p,trim=end_frame={side['avail']},setpts=N/({rate})/TB"
            if side["hold"]:
                c += f",tpad=start_mode=clone:start={side['hold']}"
            c += f",tpad=stop_mode=clone:stop={side['need']},trim=end_frame={side['need']},setpts=N/({rate})/TB[s{i}]"
            chains.append(c)
        labels.append(f"[s{len(labels)}]")
    kind = spec["kind"]
    if kind == "tr_dissolve":
        mix = f"{labels[0]}{labels[1]}xfade=transition=fade:duration={sec:.6f}:offset=0,format=yuv420p[v]"
    else:
        color = "white" if kind == "tr_white" else "black"
        parts, k = [], 0
        if spec["A"]:
            parts.append(f"{labels[k]}fade=t=out:s=0:n={spec['P'] + 1}:color={color}[fa]")
            k += 1
        if spec["B"]:
            parts.append(f"{labels[k]}fade=t=in:s=0:n={spec['Q']}:color={color}[fb]")
        if spec["A"] and spec["B"]:
            parts.append("[fa][fb]concat=n=2:v=1:a=0[v]")
        else:
            parts[-1] = parts[-1].rsplit("[", 1)[0] + "[v]"
        mix = ";".join(parts)
    graph = ";".join(chains + [mix])
    na = len(labels)
    cmd = [ffmpeg, "-v", "error", "-y", *inputs, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
           "-filter_complex", graph, "-map", "[v]", "-map", f"{na}:a", "-frames:v", str(n_all), "-t", f"{sec:.6f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-g", "6", "-keyint_min", "6", "-sc_threshold", "0",
           "-pix_fmt", "yuv420p", "-r", rate, "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart"]
    return _run(cmd, out, ctx, "전환을 만들지 못했습니다.")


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

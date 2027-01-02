"""재생 준비물: 가벼운 사본, 섞은 소리 조각, 소리 파형. 전부 캐시 폴더에 두고 파일 이름(열쇠)으로 다시 쓴다.

- 가벼운 사본: 1080까지 (1080 이하는 원래 크기, 4K는 1080), 키프레임 6프레임마다. 소리는 그대로 둔다.
- 섞은 소리: 타임라인을 10초 조각으로 나눠 섞는다. 편집하면 바뀐 조각만 다시 섞는다.
- 파형: 1초에 100칸, 칸마다 가장 큰 소리 (0~255).
- 전환: 전환이 덮는 구간만 결과 화면 크기로 만들어 둔다. 여분 프레임이 모자라면 끝 장면을 잠깐 멈춘 채로 섞는다.
- 이미지: 영상 위에 겹친 구간을 10초 눈금으로 미리 합성해 둔다 (위치·크기는 클립의 xf). 밑에 영상이 없으면 한 장을 이어 붙인다.
- 캐시 위치: 빠르고(NVMe > SSD) 여유 있는 드라이브를 처음에 한 번 고른다. 한도 20GB, 넘으면 오래된 것부터 지운다.
"""
from __future__ import annotations

import array
import base64
import functools
import json
import os
import shutil
import string
import subprocess
import sys

from nfcore import gfx, duck, punch
from nfcore.resolve import cache_key
from nfcore.time import TPS

from .media import tools

from nfcore.proc import KW as NOWIN
from . import quality    # 창 없이, 뒤 작업이면 낮은 우선순위로
CHUNK = 10 * TPS
PROXY_H = 1080
PROXY_VER = 1
LIMIT = 20 * 2**30
WAVE_RATE = 100                 # 파형 칸 / 초
FOLDERS = ("proxy", "mix", "wave", "thumb", "render", "gfx")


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

def _long(media):
    """중간본 45에서 정리 방법이 바뀐 영상: 긴 영상, 초당 프레임이 들쭉날쭉한 영상 (짧은 보통 컷의 사본은 다시 만들지 않는다)."""
    f = media.fps[0] / media.fps[1]
    return media.dur > 20 * TPS or not any(abs(f - x) < .02 for x in (12, 15, 23.976, 25, 29.97, 30, 48, 50, 59.94, 60))


def proxy_path(root, media):
    return os.path.join(root, "proxy", cache_key("proxy", media.sig, PROXY_H, PROXY_VER,
                                                 ("conform3" if _long(media) else "conform2") if needs_conform(media) else "") + ".mp4")   # conform2: 원본 색 행렬로 쌈 (중간본 34)


def needs_proxy(media):
    return media.kind == "video"


def needs_conform(media):
    """24fps가 아닌 영상은 엔진 방식으로 24fps로 정리한 사본을 쓴다 (엔진이 있을 때)."""
    if media.kind != "video" or not media.fps:
        return False
    if abs(media.fps[0] / media.fps[1] - 24) < 0.01:
        return False
    from . import seamwork
    return seamwork.ready()


def make_proxy(root, media, ctx=None):
    out = proxy_path(root, media)
    if os.path.exists(out):
        return out
    if needs_conform(media):
        from . import seamwork
        try:
            return seamwork.render_conform(out, media.path, ctx)
        except Exception:      # noqa: BLE001  정리에 실패하면 보통 사본으로
            if ctx:
                ctx.check()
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
    cap = quality.max_h(PROXY_H)                        # 내보내기 중이면 원본 크기 그대로
    if h > cap:
        w, h = round(w * cap / h / 2) * 2, cap
    return int(w), int(h)


def _fill(w, h):
    """화면을 꽉 채우고 넘치는 부분은 가운데를 기준으로 자른다."""
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1"


def _same(size, canvas):
    """소재와 화면의 가로세로 비율이 같은지."""
    return bool(size) and abs(size[0] * canvas[1] - size[1] * canvas[0]) <= 2 * max(canvas)


def _zoomed(w, h, tr, same=True):
    """펀치 인을 걸어 w×h로. 비율이 같으면 원본 크기에서 확대한 뒤 맞춘다 (화면보다 큰 원본은 확대해도 선명함이 남는다)."""
    z = punch.vf(tr)
    if not z:
        return _fill(w, h)
    return f"format=yuv420p,{z},{_fill(w, h)}" if same else f"{_fill(w, h)},format=yuv420p,{z},{_fill(w, h)}"


def render_punch(root, key, spec, path, same=True, fps=(24, 1), ctx=None):
    """펀치 인 조각: path의 spec["at"]부터 n프레임을 확대해 만든다."""
    out = render_path(root, key)
    if os.path.exists(out):
        return out
    w, h = view_size(spec["size"])
    rate, n = _rate(fps), spec["n"]
    sec = n * fps[1] / fps[0]
    ffmpeg, _ = tools()
    graph = (f"[0:v]fps={rate},{_zoomed(w, h, spec['track'], same)},format=yuv420p,setpts=N/({rate})/TB,"
             f"tpad=stop_mode=clone:stop={n},trim=end_frame={n},setpts=N/({rate})/TB[v]")
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{spec['at'] / TPS:.6f}", "-t", f"{sec + 1:.6f}", "-i", path,
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", graph, "-map", "[v]", "-map", "1:a",
           "-frames:v", str(n), "-t", f"{sec:.6f}", "-c:v", "libx264", *quality.enc("veryfast", 18), "-g", "6", "-keyint_min", "6",
           "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-r", rate, "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart"]
    return _run(cmd, out, ctx, "확대한 화면을 만들지 못했습니다.")


def _rate(fps):
    return f"{fps[0]}/{fps[1]}"


def render_path(root, key):
    return os.path.join(root, "render", key + ".mp4")


def image_xf(clip, media, canvas):
    from nfcore.ops import default_xf
    xf = (clip.data or {}).get("xf") if clip is not None else None
    return dict(xf) if xf else default_xf(media, canvas)


def _scaled(xf, canvas, view):
    k = view[0] / canvas[0]
    w, h = max(2, round(xf["w"] * k)), max(2, round(xf["h"] * k))
    return {"x": round(xf["x"] * k), "y": round(xf["y"] * k), "w": w, "h": h}


def _fades(seg, ramp):
    """이 조각에 걸린 이미지의 나타남·사라짐 (틱). 없으면 빈 목록."""
    if not ramp:
        return []
    s0, s1, fin, fout = ramp
    t0, t1 = seg.start, seg.start + seg.dur
    out = []
    if fin and s0 < t1 and t0 < s0 + fin:
        out.append(("in", s0, fin))
    if fout and s1 - fout < t1 and t0 < s1:
        out.append(("out", s1 - fout, fout))
    return out


def _under_zoom(seg, by_clip, f):
    """이미지 밑 영상의 펀치 인 식 (전환 화면에는 이미 들어 있다)."""
    return None if seg.under and seg.under[2] else punch.side_track(by_clip.get(seg.clip), seg.src_in, f)


def gfx_over(c, seg, canvas, fps, fades, box=None, path=None):
    """조각 위에 얹을 그래픽: 그림 파일과 그 안에서 볼 첫 장. box가 없으면 열쇠에 쓸 것만."""
    from .gfxdesk import spec_of
    f = TPS * fps[1] // fps[0]
    origin = min([seg.start] + [a for _, a, _ in fades])
    out = {"gfx": spec_of(c, canvas, fps)[0], "first": (origin - c.start) // f}
    if box:
        out.update(path=path, x=box["x"], y=box["y"], w=box["w"], h=box["h"], lead=(seg.start - origin) / TPS,
                   fades=[{"t": k, "st": (a - origin) / TPS, "d": d / TPS} for k, a, d in fades])
    return out


def _ani(c, seg):
    """이 조각에서 움직이는 이미지의 효과. 가만히 있는 구간이면 None."""
    fx = gfx.ani(c)
    return fx if fx and gfx.moving(fx, c.dur, seg.start - c.start, seg.start + seg.dur - c.start) else None


def _ani_fades(c, fx, seg):
    """효과에서 투명해지는 부분을 이 조각에 걸린 페이드로 (_fades와 같은 꼴: 종류, 시작 틱, 길이)."""
    a, b = seg.start, seg.start + seg.dur
    return [f for f in gfx.alphas(fx, c.start, c.dur) if (f[0] == "in" and a < f[1] + f[2]) or (f[0] == "out" and b > f[1])]


def _ani_graph(o, rate):
    """움직이는 이미지 (중간본 63): (크기를 맞춘 뒤에 붙일 필터, 얹을 자리 x, y 식). 계산은 gfx.move와 같다.
    걷히듯 드러나기는 잘라 내는 창을 옮기고, 커지기와 떠다니기는 반 픽셀씩도 움직이게 원근 필터로 (정수로 옮기면 떨려 보인다)."""
    m, w, h = o["mv"], o["w"], o["h"]
    fx, D, k, lead = m["fx"], m["dur"], m["k"], o.get("lead", 0)
    li, lo = gfx.fx_len(fx, round(D * TPS))
    out, X, Y = [], [str(o["x"])], [str(o["y"])]

    def U(v, at=0.0):                                     # 클립 시작에서 몇 초. v: "n"(자르기: 0부터 세는 장), "on"(원근: 1부터 세는 장), "t"(얹기: 초)
        return f"clip({m['u0'] + at:.6f}+{ {'n': f'n/({rate})', 'on': f'(on-1)/({rate})', 't': 't'}[v]},0,{D:.6f})"

    def P(s, v, at=0.0):                                  # 0 안 보임 → 1 다 보임
        return f"clip({U(v, at)}/{li:.6f},0,1)" if s == "in" else f"clip(({D:.6f}-{U(v, at)})/{lo:.6f},0,1)"
    zoom, slid = [], False
    for s, n in (("in", li), ("out", lo)):
        x = fx.get(s)
        if not x or not n:
            continue
        if x["k"] == "grow":
            zoom.append(s)
        elif x["k"] == "slide":
            vx, vy = gfx.DIR[x["dir"]]
            far = x["dist"] * k
            if vx:
                X.append(f"{vx * far:.4f}*pow(1-{P(s, 't', lead)},3)")
            if vy:
                Y.append(f"{vy * far:.4f}*pow(1-{P(s, 't', lead)},3)")
            slid = True
        elif x["k"] == "reveal":
            d = x["dir"]
            size = w if d in "lr" else h
            shown = lambda v, at=0.0, s=s, size=size: f"trunc({size}*(1-pow(1-{P(s, v, at)},2))+0.5)"      # noqa: E731
            pad = {"l": f"{2 * w}:{h}:{w}:0", "r": f"{2 * w}:{h}:0:0", "u": f"{w}:{2 * h}:0:{h}", "d": f"{w}:{2 * h}:0:0"}[d]
            at = shown("n") if d in "lu" else f"{size}-{shown('n')}"
            out.append(f"pad={pad}:color=black@0,crop={w}:{h}:" + (f"x='{at}':y=0" if d in "lr" else f"x=0:y='{at}'") + ":exact=1")
            (X if d in "lr" else Y).append(f"{shown('t', lead)}-{size}" if d in "lu" else f"{size}-{shown('t', lead)}")
    lp = fx.get("loop")
    if zoom or lp:
        b = int((lp["amp"] * k if lp else 0) + 3)
        W, H = w + 2 * b, h + 2 * b
        z = "*".join(f"(1-.7*pow(1-{P(s, 'on')},3))" for s in zoom) or "1"
        dx = dy = "0"
        if lp:
            q, a, om = f"({U('on')}+{lp.get('ph', 0):.6f})", lp["amp"] * k, 2 * 3.141592653589793 / max(.5, lp["sec"])
            dx, dy = f"{a * .6:.5f}*sin({om:.8f}*{q})", f"{a:.5f}*sin({om * .73:.8f}*{q}+1.1)"
        cx = f"{W / 2}+({dx})"
        cy = f"{H / 2}+({dy})"
        L, R = f"'{cx}-{W / 2}*({z})'", f"'{cx}+{W / 2}*({z})'"
        T, B = f"'{cy}-{H / 2}*({z})'", f"'{cy}+{H / 2}*({z})'"
        out.append(f"pad={W}:{H}:{b}:{b}:color=black@0,format=gbrap,premultiply=inplace=1,"
                   f"perspective=x0={L}:y0={T}:x1={R}:y1={T}:x2={L}:y2={B}:x3={R}:y3={B}:interpolation=linear:sense=destination:eval=frame,"
                   "unpremultiply=inplace=1,format=rgba")
        X.append(str(-b))
        Y.append(str(-b))
    expr = lambda v: v[0] if len(v) == 1 else ("'" + "+".join(f"({q})" for q in v) + "'")      # noqa: E731
    if slid or len(X) > 1 or len(Y) > 1:
        X, Y = (["round(" + "+".join(f"({q})" for q in v) + ")"] for v in (X, Y))
        return out, f"'{X[0]}'", f"'{Y[0]}'"
    return out, expr(X), expr(Y)


def comp_key(seg, by_clip, by, sigs, canvas, fps, ramps=None, base_sig=None):
    """이미지가 겹친 조각의 열쇠: 밑 영상 구간 + 이미지들의 파일·위치·크기·나타남/사라짐 + 결과 규격."""
    ramps = ramps or {}
    over = []
    for cid in seg.over:
        c = by_clip[cid]
        fades = [[k, a - seg.start, n] for k, a, n in _fades(seg, ramps.get(cid))]
        if gfx.of(c):
            over.append([gfx_over(c, seg, canvas, fps, _fades(seg, ramps.get(cid))), fades])
            continue
        over.append([sigs.get(c.media), image_xf(c, by[c.media], canvas), fades])
        fx = _ani(c, seg)
        if fx:
            over[-1].append(["ani", gfx.ANI_VER, fx, seg.start - c.start, c.dur])
    tr = _under_zoom(seg, by_clip, TPS * fps[1] // fps[0]) if seg.ref and seg.clip else None
    return cache_key("comp", list(view_size(canvas)), list(fps), seg.dur,
                     (seg.under[0] if seg.under else base_sig or sigs.get(seg.ref)) if seg.ref else None,
                     (seg.under[1] if seg.under else seg.src_in) if seg.ref else 0, over, *([punch.VER, tr] if tr else []))


@functools.lru_cache(256)
def _matrix(path, hd):
    """그래픽의 색을 영상의 색 방식으로 바꿀 때 쓸 것. 색 정보가 없는 영상은 재생기가 보는 방식(HD면 709)으로 — 그냥 두면 FFmpeg가 601로 바꿔 색이 어두워진다."""
    from .seamwork import color_of
    sp = str((color_of(path) or {}).get("color_space") or "") if path else ""
    return "bt709" if sp == "bt709" else "bt601" if sp in ("smpte170m", "bt470bg") else "bt709" if hd else "bt601"


def comp_spec(seg, by_clip, by, canvas, fps, ramps=None, base_path=None, desk=None):
    view = view_size(canvas)
    f = TPS * fps[1] // fps[0]
    n = seg.dur // f
    base = None
    if seg.ref:
        m = by[seg.ref]
        at = seg.under[1] if seg.under else seg.src_in               # 컷 연결 구간: 처리한 화면에서 (base_path가 그 파일)
        avail = n if seg.under else max(1, min(n, (m.dur - at) // f))
        base = {"path": base_path or m.path, "at": at / TPS, "avail": avail,
                "zoom": _under_zoom(seg, by_clip, f), "same": bool(seg.under) or _same(m.size, canvas)}
    over = []
    for cid in seg.over:
        c = by_clip[cid]
        m = by[c.media]
        fades = _fades(seg, (ramps or {}).get(cid))
        if gfx.of(c):
            k = gfx_over(c, seg, canvas, fps, fades)["gfx"]
            over.append(gfx_over(c, seg, canvas, fps, fades, desk.box(k), desk.path(k)))
            continue
        fx = _ani(c, seg)
        fades = fades + (_ani_fades(c, fx, seg) if fx else [])
        origin = min([seg.start] + [a for _, a, _ in fades])      # 조각 시작 전에 시작한 페이드는 거기서부터 그린다
        over.append({"path": m.path, **_scaled(image_xf(c, m, canvas), canvas, view),
                     "lead": (seg.start - origin) / TPS,
                     "fades": [{"t": k, "st": (a - origin) / TPS, "d": d / TPS} for k, a, d in fades],
                     **({"mv": {"fx": fx, "dur": c.dur / TPS, "u0": (origin - c.start) / TPS, "k": view[0] / canvas[0]}} if fx else {})})
    return {"size": list(view), "fps": list(fps), "n": n, "base": base, "over": over, "mx": _matrix(base["path"] if base else "", view[1] >= 720) if any("gfx" in o for o in over) else ""}


def render_comp(root, key, spec, ctx=None):
    """이미지를 겹친 조각 만들기. 밑에 영상이 없으면 한 장을 만들어 이어 붙인다 (빠름)."""
    out = render_path(root, key)
    if os.path.exists(out):
        return out
    w, h = spec["size"]
    fps = tuple(spec["fps"])
    rate = _rate(fps)
    n = spec["n"]
    sec = n * fps[1] / fps[0]
    ffmpeg, _ = tools()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    enc = ["-c:v", "libx264", "-g", "6", "-keyint_min", "6", "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-r", rate,
           "-c:a", "aac", "-b:a", "32k", "-movflags", "+faststart"]

    def overlays(first, start):
        ins, chain, cur = [], [], first
        for i, o in enumerate(spec["over"]):
            k = start + i
            lead = o.get("lead", 0)
            fx = "".join(f",fade=t={f['t']}:st={f['st']:.6f}:d={max(f['d'], 1e-3):.6f}:alpha=1" for f in o.get("fades", []))
            cut = f",trim=start={lead:.6f},setpts=PTS-STARTPTS" if lead else ""
            if "gfx" in o:                          # 움직이는 그림: 이 조각의 첫 장부터. 전환으로 앞뒤가 늘어난 곳은 첫 장·끝 장을 멈춰 둔다
                a = o["first"]
                ins += ["-i", o["path"]]
                head = (f"tpad=start_mode=clone:start={-a}" if a < 0 else f"trim=start_frame={a}") + f",setpts=N/({rate})/TB,tpad=stop_mode=clone:stop={n + round(lead * fps[0] / fps[1]) + 2}"
                chain.append(f"[{k}:v]{head},format=rgba{fx}{cut},scale=out_color_matrix={spec['mx']}:out_range=tv,format=yuva420p[o{i}];{cur}[o{i}]overlay={o['x']}:{o['y']}:format=auto:shortest=1[c{i}]")
                cur = f"[c{i}]"
                continue
            ins += ["-loop", "1", "-framerate", rate, "-t", f"{lead + sec + 1:.3f}", "-i", o["path"]]
            mv, px, py = _ani_graph(o, rate) if o.get("mv") else ([], o["x"], o["y"])
            chain.append(f"[{k}:v]format=rgba,scale={o['w']}:{o['h']}{''.join(',' + q for q in mv)}{fx}{cut}[o{i}];"
                         f"{cur}[o{i}]overlay=x={px}:y={py}:format=auto:shortest=1[c{i}]")
            cur = f"[c{i}]"
        return ins, chain, cur

    fading = any(o.get("fades") or o.get("mv") or "gfx" in o for o in spec["over"])
    if spec["base"] is None and not fading:
        frame = out + ".frame.png"
        ins, chain, cur = overlays("[bg]", 0)
        graph = f"color=c=black:s={w}x{h}:r={rate}:d=1[bg];" + ";".join(chain) + f";{cur}format=rgb24[v]"
        r = subprocess.run([ffmpeg, "-v", "error", "-y", *ins, "-filter_complex", graph, "-map", "[v]",
                            "-frames:v", "1", frame], capture_output=True, **NOWIN)
        if r.returncode or not os.path.exists(frame):
            raise RuntimeError("이미지를 겹치지 못했습니다. " + r.stderr.decode("utf-8", "replace")[-300:])
        cmd = [ffmpeg, "-v", "error", "-y", "-loop", "1", "-framerate", rate, "-t", f"{sec:.6f}", "-i", frame,
               "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a",
               "-frames:v", str(n), "-t", f"{sec:.6f}", *quality.enc("ultrafast", 16), "-tune", "stillimage", *enc]
        try:
            return _run(cmd, out, ctx, "이미지를 겹치지 못했습니다.")
        finally:
            try:
                os.remove(frame)
            except OSError:
                pass
    b = spec["base"]
    ins, chain, cur = overlays("[b]", 1)
    if b:
        src = ["-ss", f"{b['at']:.6f}", "-i", b["path"]]
        head = (f"[0:v]fps={rate},{_zoomed(w, h, b.get('zoom'), b.get('same'))},format=yuv420p,trim=end_frame={b['avail']},setpts=N/({rate})/TB,"
                f"tpad=stop_mode=clone:stop={n},trim=end_frame={n},setpts=N/({rate})/TB[b];")
    else:                                   # 밑에 영상이 없고 페이드가 있으면 검은 바탕 위에서 움직이게
        src = ["-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r={rate}:d={sec + 1:.3f}"]
        head = f"[0:v]format=yuv420p,trim=end_frame={n},setpts=N/({rate})/TB[b];"
    graph = head + ";".join(chain) + f";{cur}format=yuv420p[v]"
    na = 1 + len(spec["over"])
    cmd = [ffmpeg, "-v", "error", "-y", *src, *ins,
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", graph, "-map", "[v]", "-map", f"{na}:a",
           "-frames:v", str(n), "-t", f"{sec:.6f}", *quality.enc("veryfast", 18), *enc]
    return _run(cmd, out, ctx, "이미지를 겹치지 못했습니다.")


def seam_spec(s, left, right, by, fps, size, fxf=lambda c: None):
    """전환 하나를 만들 재료. 프레임 수로 계산한다.
    디졸브: 앞 장면이 경계 뒤로, 뒤 장면이 경계 앞으로 이어져야 하므로 여분이 없으면 끝 장면을 멈춘다.
    페이드: 앞 장면이 경계에서 가장 어두워지고(밝아지고) 뒤 장면이 거기서 살아난다 (여분이 필요 없음).
    fxf(클립): 색감·옷 색을 입혀 만들어 둔 파일 (소재와 같은 시간). 없으면 None = 원본."""
    f = TPS * fps[1] // fps[0]
    P, Q = s.pre // f, s.post // f
    dis = s.kind == "tr_dissolve"

    def side(c, at, need):
        m = by[c.media]
        if m.kind == "image":
            return {"path": m.path, "image": True, "at": 0.0, "hold": 0, "avail": need, "need": need,
                    "xf": _scaled(image_xf(c, m, size), size, view_size(size))}
        hold = 0
        if at < 0:
            hold, at = -at // f, 0
        avail = max(0, (m.dur - at) // f)
        if avail == 0:                          # 소재 끝: 마지막 프레임을 멈춰 쓴다
            at, avail = max(0, m.dur - f), 1
        return {"path": fxf(c) or m.path, "image": False, "at": at / TPS, "hold": hold,
                "avail": min(avail, need - hold), "need": need, "zoom": punch.side_track(c, at, f), "same": _same(m.size, size)}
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
            o = side["xf"]
            chains.append(f"color=c=black:s={w}x{h}:r={rate}[bg{i}];[{i}:v]format=rgba,scale={o['w']}:{o['h']}[fg{i}];"
                          f"[bg{i}][fg{i}]overlay={o['x']}:{o['y']}:shortest=1:format=auto,format=yuv420p,setsar=1,"
                          f"trim=end_frame={side['need']},setpts=N/({rate})/TB[s{i}]")
        else:
            inputs += ["-ss", f"{side['at']:.6f}", "-i", side["path"]]
            c = f"[{i}:v]fps={rate},{_zoomed(w, h, side.get('zoom'), side.get('same'))},format=yuv420p,trim=end_frame={side['avail']},setpts=N/({rate})/TB"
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
           "-c:v", "libx264", *quality.enc("veryfast", 18), "-g", "6", "-keyint_min", "6", "-sc_threshold", "0",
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


MIX_VER = 2          # 2: 자리 맞추기를 표본 단위로 직접 (ffmpeg 지연·채우기 필터에 맡기지 않음)
MIX_SR = 48000


def _near(fx, t0, length):
    """낮추는 곳은 이 조각에 걸치는 것만 (긴 배경음악의 한 곳이 바뀌어도 나머지 조각은 다시 섞지 않게)."""
    out = []
    for k, v in fx:
        if k == "duck":
            v = [r for r in json.loads(v) if r[0] - r[2] < t0 + length and t0 < r[1] + r[3]]
            if not v:
                continue
            v = json.dumps(v)
        out.append((k, v))
    return tuple(out)


def chunk_key(segs, t0, length, sigs):
    return cache_key("mix", MIX_VER, t0, length, [(sigs.get(s.media, s.media), s.start, s.dur, s.src_in, _near(s.fx, t0, length), s.fin, s.fout,
                                                   s.src_len) for s in segs])


def chunk_path(root, key):
    return os.path.join(root, "mix", key + ".wav")


def chunk_frames(length):
    return int(round(length / TPS * MIX_SR))


_CHUNK_OK = {}


def chunk_ok(path, length):
    """섞은 소리 조각이 있고 길이가 정확히 맞는지 (모자라거나 깨진 조각은 쓰면 뒤 소리가 앞당겨진다)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    k = (path, st.st_mtime_ns, st.st_size, length)
    if k in _CHUNK_OK:
        return _CHUNK_OK[k]
    import wave
    try:
        with wave.open(path, "rb") as w:
            ok = (w.getframerate() == MIX_SR and w.getnchannels() == 2 and w.getsampwidth() == 2
                  and abs(w.getnframes() - chunk_frames(length)) <= 1)
    except (OSError, EOFError, wave.Error):
        ok = False
    _CHUNK_OK[k] = ok
    return ok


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


def gain_curve(pts, t):
    """음량 점들 → 소재 시간 t마다의 배수. 화면의 선(음량선 높이)이 곧은 그대로 들리게 높이에서 잇는다 (app.js dbToP와 같은 식)."""
    import numpy as np
    top = 10 ** (12 / 20)
    p = [0.0 if d <= -60 else (10 ** (d / 20) / top) ** .5 for _, d in pts]
    return (np.interp(t, [a for a, _ in pts], p) ** 2 * top).astype(np.float32)


def mix_chunk(root, segs, t0, length, media_by_id, key, srcfn=None):
    """조각 하나를 섞어 WAV로. 소리마다 ffmpeg로 풀고(빠르기·무음·서서히 키우기/줄이기까지),
    조각 안 자리에는 표본 단위로 직접 놓는다 → 길이가 언제나 정확하고 소리가 앞당겨지지 않는다."""
    import numpy as np
    import wave
    out = chunk_path(root, key)
    if chunk_ok(out, length):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    ffmpeg, _ = tools()
    n_out = chunk_frames(length)
    buf = np.zeros((n_out, 2), np.float32)
    for s in segs:
        m = media_by_id.get(s.media)
        if not m or not m.audio or not os.path.exists(m.path):
            continue
        path = srcfn(s) if srcfn else m.path                   # 소리 손질 결과 (시간 0이 원본과 같다)
        if path is None:
            raise RuntimeError("소리 손질 결과가 아직 없습니다")
        a, b = max(s.start, t0), min(s.start + s.dur, t0 + length)
        if b <= a:
            continue
        k = s.src_len / s.dur if s.src_len else 1.0           # 속도 맞춤: 소재 k초를 1초에
        src = s.src_in + int((a - s.start) * k)
        n_src = int((b - a) * k)
        f = ["aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"] + _mute_filters(s, src, n_src)
        if abs(k - 1.0) > 1e-3:
            f.append(f"atempo={min(max(k, 0.5), 2.0):.6f}")
        if s.fin and a < s.start + s.fin:
            x0 = (s.start - a) / TPS
            f.append(f"volume=volume='min(1,max(0,(t-({x0:.6f}))/{s.fin / TPS:.6f}))':eval=frame")
        if s.fout and s.end - s.fout < b:
            x1 = (s.end - a) / TPS
            f.append(f"volume=volume='min(1,max(0,({x1:.6f}-t)/{s.fout / TPS:.6f}))':eval=frame")
        for kk, vv in s.fx:                                    # 소리 탭: 클립 페이드 인·아웃, 음량
            if kk == "fade":
                pf = json.loads(vv)
                if pf.get("fin") and a < s.cstart + pf["fin"]:
                    x0 = (s.cstart - a) / TPS
                    f.append(f"volume=volume='min(1,max(0,(t-({x0:.6f}))/{pf['fin'] / TPS:.6f}))':eval=frame")
                if pf.get("fout") and s.cend - pf["fout"] < b:
                    x1 = (s.cend - a) / TPS
                    f.append(f"volume=volume='min(1,max(0,({x1:.6f}-t)/{pf['fout'] / TPS:.6f}))':eval=frame")
        gp = next((json.loads(vv) for kk, vv in s.fx if kk == "gain"), {})
        pts, gain_db = gp.get("pts"), gp.get("db", 0.0)
        if pts:                                                # 음량 점: 아래에서 표본마다 직접 곱한다
            gain_db = 0.0
        if gain_db <= -60:
            f.append("volume=0")
        elif gain_db:
            f.append(f"volume={gain_db:.2f}dB")
        f.append(f"atrim=0:{(b - a) / TPS:.6f}")
        cmd = [ffmpeg, "-v", "error", "-nostdin", "-ss", f"{src / TPS:.6f}", "-t", f"{n_src / TPS:.6f}", "-i", path,
               "-vn", "-af", ",".join(f), "-ac", "2", "-ar", str(MIX_SR), "-f", "f32le", "-"]
        r = subprocess.run(cmd, capture_output=True, **NOWIN)
        if r.returncode:
            raise RuntimeError("소리를 풀지 못했습니다: " + r.stderr.decode("utf-8", "replace")[-300:])
        x = np.frombuffer(r.stdout[:len(r.stdout) // 8 * 8], np.float32).reshape(-1, 2)
        off = int(round((a - t0) / TPS * MIX_SR))           # 조각 안에서 이 소리가 시작하는 표본
        want = min(n_out - off, int(round((b - a) / TPS * MIX_SR)))
        if want > 0:
            x = x[:want]
            if pts:
                x = x * gain_curve(pts, src + np.arange(len(x)) * (TPS / MIX_SR * k))[:, None]
                gain_db = max(d for _, d in pts)
            low = next((json.loads(vv) for kk, vv in s.fx if kk == "duck"), None)
            if low:                                              # 대사·효과음이 날 때 낮추기
                x = x * duck.curve(low, a + np.arange(len(x)) * (TPS / MIX_SR)).astype(np.float32)[:, None]
            if gain_db > 0:                                      # 키운 소리가 찢어지지 않게 0.9 위는 부드럽게 눌러 준다
                ax = np.abs(x)
                over = ax > 0.9
                if over.any():
                    x = x.copy()
                    x[over] = np.sign(x[over]) * (0.9 + 0.08 * np.tanh((ax[over] - 0.9) / 0.08))   # 가장 커도 0.98
            buf[off:off + len(x)] += x
    pcm = (np.clip(buf, -1.0, 1.0) * 32767.0).round().astype("<i2")
    part = out + ".part.wav"
    with wave.open(part, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(MIX_SR)
        w.writeframes(pcm.tobytes())
    if not chunk_ok(part, length):
        os.remove(part)
        raise RuntimeError("섞은 소리 길이가 맞지 않습니다")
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

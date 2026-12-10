"""편집 탭: MP3·WAV 를 자르고 이어 붙인다.

- 파일을 열면 ffmpeg 로 한 번만 풀어 임시 파일(float32)에 두고, 푸는 동안 파형 요약(BASE 샘플마다 최솟값·최댓값)을 만든다.
- 편집 내용은 화면(app.js)이 '조각 목록'으로 들고 있다: [{src, a, b}] (원본 샘플 위치, b 는 포함하지 않음).
  원본 파일은 건드리지 않는다.
- 조각과 조각 사이(이음매)는 '이음매 겹침' 길이만큼 겹쳐서 앞 조각은 줄이고 뒤 조각은 키운다 (등전력 곡선).
  겹침은 두 조각 중 짧은 쪽 길이의 절반을 넘지 않는다. 같은 계산(layout)을 app.js 도 똑같이 한다.
- 재생(audio)과 저장(save)은 같은 render() 로 만든다. 들은 그대로 저장된다.
"""
import base64
import math
import os
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np

from . import config, media
from .errors import NoBgmCatError, OutputError, UnsupportedFile
from .log import get_logger

log = get_logger()
BASE = 256                 # 파형 요약 한 칸의 샘플 수
COARSE_MAX = 6000          # 화면에 처음 보내는 요약 칸 수 (전체 보기·작은 띠)
READ_BYTES = 1 << 22       # 푸는 동안 한 번에 읽는 양 (4MB)
_WAV_CODECS = ("pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le")
_MP3_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)


class Source:
    def __init__(self, sid: int, path: Path, raw: Path, n: int, ch: int, mn: np.ndarray, mx: np.ndarray, codec: str,
                 as_path: Path = None):
        self.id, self.path, self.raw, self.n, self.ch, self.codec = sid, path, raw, n, ch, codec
        self.as_path = Path(as_path) if as_path else path     # 이름·저장 위치의 기준 (저장 전 결과는 임시 파일이라 따로 받는다)
        self.mn, self.mx = mn, mx            # BASE 칸마다 (모든 채널 중) 최솟값·최댓값
        self.mm = np.memmap(raw, dtype=np.float32, mode="r", shape=(n, ch)) if n else np.zeros((0, ch), np.float32)
        try:
            self.mtime = path.stat().st_mtime
        except OSError:
            self.mtime = 0

    def info(self, sr: int) -> dict:
        k = max(1, math.ceil(len(self.mn) / COARSE_MAX))
        mn, mx = _group(self.mn, self.mx, k)
        return {"id": self.id, "name": self.as_path.name, "stem": self.as_path.stem, "path": str(self.as_path), "n": self.n,
                "dur": self.n / sr, "coarse": {"bucket": BASE * k, "mn": _r(mn), "mx": _r(mx)}}


def _r(a: np.ndarray) -> list:
    return np.round(a.astype(np.float64), 4).tolist()


def _group(mn: np.ndarray, mx: np.ndarray, k: int):
    if k <= 1 or len(mn) == 0:
        return mn, mx
    idx = np.arange(0, len(mn), k)
    return np.minimum.reduceat(mn, idx), np.maximum.reduceat(mx, idx)


def layout(lens: List[int], xf: int):
    """조각 길이들 → (시작 위치들, 이음매마다 겹침 길이, 전체 길이). 단위는 샘플."""
    pos, ovl, t = [], [0], 0
    for k, L in enumerate(lens):
        if k:
            d = int(min(xf, lens[k - 1] // 2, L // 2))
            ovl.append(d)
            t -= d
        pos.append(t)
        t += L
    ovl.append(0)
    return pos, ovl, max(0, t)


def decode(path: Path, sr: int, ch: int, raw: Path, duration: float, progress=None, cancelled=lambda: False):
    """ffmpeg 로 소리를 float32 로 풀어 raw 에 쓰고, 푸는 동안 파형 요약(BASE 칸)을 만든다. → (n, mn, mx) / 취소되면 None"""
    cmd = [media._tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
           "-ac", str(ch), "-ar", str(sr), "-f", "f32le", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=media._NO_WINDOW)
    err = []
    t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
    t.start()
    step = BASE * ch * 4
    mins, maxs, left, last = [], [], b"", 0.0
    total = max(1, int(duration * sr))
    try:
        with open(raw, "wb") as f:
            while True:
                buf = proc.stdout.read(READ_BYTES)
                if not buf:
                    break
                if cancelled():
                    proc.kill()
                    return None
                f.write(buf)
                buf = left + buf
                cut = len(buf) // step * step
                if cut:
                    a = np.frombuffer(buf[:cut], np.float32).reshape(-1, BASE * ch)
                    mins.append(a.min(axis=1))
                    maxs.append(a.max(axis=1))
                left = buf[cut:]
                p = min(1.0, (f.tell() // (4 * ch)) / total)
                if progress and p - last >= 0.05:
                    last = p
                    progress(p)
        proc.wait()
        t.join(2)
        if proc.returncode != 0:
            raise media.MediaError("소리를 꺼내지 못했어요. 파일이 손상되었을 수 있어요.",
                                   (err[0] if err else b"").decode("utf-8", "replace")[-2000:])
        usable = len(left) // (4 * ch) * (4 * ch)
        if usable:
            a = np.frombuffer(left[:usable], np.float32).reshape(-1, ch)
            mins.append(np.array([a.min()], np.float32))
            maxs.append(np.array([a.max()], np.float32))
        n = os.path.getsize(raw) // (4 * ch)
        if n == 0:
            raise media.MediaError("소리가 없는 파일이에요.")
    except BaseException:
        if proc.poll() is None:
            proc.kill()
        try:
            raw.unlink()
        except OSError:
            pass
        raise
    mn = np.concatenate(mins) if mins else np.zeros(0, np.float32)
    mx = np.concatenate(maxs) if maxs else np.zeros(0, np.float32)
    return n, mn, mx


class Editor:
    def __init__(self, on_event: Callable[[dict], None] = lambda e: None):
        self.on_event = on_event
        self.sources: Dict[int, Source] = {}
        self.sr = 0
        self.ch = 0
        self._next = 1
        self._lock = threading.RLock()
        self._loader = None
        self._pending: List[str] = []
        self._gen = 0                      # 모두 비우면 올라간다 (푸는 중이던 파일은 버림)
        self.saving = False
        self.video = None                  # 영상 모드: {"probe", "as"} — 영상 하나만, 길이는 그대로, 구간 채우기만
        self.fills: list = []
        self.plan: list = []
        self._feat = {}

    def _emit(self, kind: str, **kw):
        try:
            self.on_event({"type": kind, **kw})
        except Exception:
            log.exception("editor event failed")

    def _dir(self) -> Path:
        d = config.cache_dir() / "edit"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ------------------------------------------------------------ 열기
    def add(self, paths) -> int:
        """파일을 차례대로 푼다 (뒤에서). 다 풀린 파일마다 ed_added 알림.
        paths 의 항목은 경로 문자열이나 {"path": 실제 파일, "as": 이름·저장 위치 기준 경로} (저장 전 결과용)."""
        paths = [(p, None) if isinstance(p, str) else (p.get("path"), p.get("as")) for p in paths if p]
        paths = [(str(a), str(b) if b else None) for a, b in paths if a]
        if not paths:
            return 0
        with self._lock:
            self._pending.extend(paths)
            if self._loader is None or not self._loader.is_alive():
                self._loader = threading.Thread(target=self._load_all, name="editor-load", daemon=True)
                self._loader.start()
        return len(paths)

    def _load_all(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._loader = None
                    self._emit("ed_idle")
                    return
                (p, as_p), gen = self._pending.pop(0), self._gen
            try:
                src = self._load(Path(p), gen, Path(as_p) if as_p else None)
                if src is not None:
                    v = None
                    if self.video is not None:
                        v = {"name": src.as_path.name, "stem": src.as_path.stem, "ext": src.as_path.suffix.lower()}
                    self._emit("ed_added", source=src.info(self.sr), sr=self.sr, ch=self.ch, video=v)
            except NoBgmCatError as e:
                self._emit("ed_error", message=f"{Path(as_p or p).name}: {e.message}")
                if e.detail:
                    log.warning("editor load %s: %s", p, e.detail)
            except Exception:
                log.exception("editor load failed %s", p)
                self._emit("ed_error", message=f"{Path(p).name}: 파일을 열지 못했어요.")

    def _load(self, path: Path, gen: int, as_path: Path = None):
        ext = path.suffix.lower()
        is_video = ext in config.VIDEO_EXTENSIONS
        if ext not in config.AUDIO_EXTENSIONS and not is_video:
            raise UnsupportedFile("편집 탭에는 MP3·WAV 소리 파일이나 영상(MP4, MOV, M4V, MKV, WebM)을 넣을 수 있어요.")
        with self._lock:
            if self.video is not None:
                raise UnsupportedFile("영상을 편집하는 중에는 다른 파일을 넣을 수 없어요. '모두 비우기'를 누른 뒤 넣어 주세요.")
            if is_video and self.sources:
                raise UnsupportedFile("영상은 편집 중인 소리를 모두 비운 뒤 넣어 주세요. 영상은 한 번에 하나만 열려요.")
            for s in self.sources.values():      # 같은 파일을 다시 넣으면 이미 풀어 둔 것을 쓴다
                if s.path == path and path.exists() and s.mtime == path.stat().st_mtime:
                    ns = Source(self._next, path, s.raw, s.n, s.ch, s.mn, s.mx, s.codec, as_path or s.as_path)
                    self.sources[ns.id] = ns
                    self._next += 1
                    return ns
        pr = media.probe(path)
        if is_video and not pr.has_video:
            is_video = False
        with self._lock:
            if not self.sources:                  # 첫 파일의 샘플레이트·채널(소리 파일은 최대 2)에 맞춘다
                self.sr, self.ch = pr.sample_rate, (max(1, pr.channels) if is_video else min(2, max(1, pr.channels)))
            sr, ch, sid = self.sr, self.ch, self._next
            self._next += 1
        raw = self._dir() / f"src{sid}.f32"
        name = Path(as_path or path).name
        self._emit("ed_loading", name=name, progress=0.0)
        r = decode(path, sr, ch, raw, pr.duration, lambda p: self._emit("ed_loading", name=name, progress=p),
                   lambda: gen != self._gen)
        if r is None:
            return None
        n, mn, mx = r
        with self._lock:
            if gen != self._gen:
                return None
            src = Source(sid, path, raw, n, ch, mn, mx, pr.audio_codec if path.suffix.lower() == ".wav" else "", as_path)
            self.sources[sid] = src
            if is_video:
                self.video = {"probe": pr, "as": src.as_path}
                self.fills, self.plan = [], []
        log.info("editor opened %s (%.1fs, %d Hz, %d ch)", path.name, n / sr, sr, ch)
        return src

    def clear(self):
        with self._lock:
            self._gen += 1
            self._pending.clear()
            olds = list(self.sources.values())
            self.sources = {}
            self.sr = self.ch = 0
            self.video, self.fills, self.plan, self._feat = None, [], [], {}
        raws = {s.raw for s in olds}
        for s in olds:
            s.mm = None
        del olds
        for r in raws:
            try:
                r.unlink()
            except OSError:
                pass        # Windows 에서 아직 열려 있으면 다음 시작 때 지운다
        return True

    # ------------------------------------------------------------ 파형
    def peaks(self, sid: int, s0: int, s1: int, bucket: int) -> dict:
        """원본 [s0, s1) 구간의 파형 (bucket 샘플마다 최솟값·최댓값). bucket 이 BASE 이상이면 요약에서 바로 만든다."""
        src = self.sources.get(int(sid))
        if src is None:
            return {}
        s0, s1, bucket = max(0, int(s0)), min(src.n, int(s1)), max(1, int(bucket))
        if s1 <= s0:
            return {"s0": s0, "bucket": bucket, "mn": [], "mx": []}
        if bucket >= BASE:
            k = bucket // BASE
            i0, i1 = s0 // BASE, -(-s1 // BASE)
            mn, mx = _group(src.mn[i0:i1], src.mx[i0:i1], k)
            return {"s0": i0 * BASE, "bucket": k * BASE, "mn": _r(mn), "mx": _r(mx)}
        x = np.asarray(src.mm[s0:s1])
        mn, mx = x.min(axis=1), x.max(axis=1)
        if bucket > 1:
            mn, mx = _group(mn, mx, bucket)
        return {"s0": s0, "bucket": bucket, "mn": _r(mn), "mx": _r(mx)}

    # ------------------------------------------------------------ 소리 만들기
    def _clips(self, clips):
        out = []
        for c in clips or []:
            src = self.sources.get(int(c["src"]))
            if src is None:
                raise NoBgmCatError("편집 중인 파일을 찾지 못했어요. 다시 넣어 주세요.")
            a, b = max(0, int(c["a"])), min(src.n, int(c["b"]))
            if b > a:
                out.append((src, a, b))
        return out

    def render(self, clips, xf: int, start: int, n: int) -> np.ndarray:
        """편집 결과의 [start, start+n) 구간 (float32, (n, ch))."""
        cl = self._clips(clips) if not (clips and isinstance(clips[0], tuple)) else clips
        ch = self.ch or 1
        out = np.zeros((max(0, n), ch), np.float32)
        pos, ovl, _ = layout([b - a for _, a, b in cl], max(0, int(xf)))
        e = start + n
        for k, (src, a, b) in enumerate(cl):
            p, L = pos[k], b - a
            i0, i1 = max(start, p), min(e, p + L)
            if i1 <= i0:
                continue
            seg = np.array(src.mm[a + i0 - p: a + i1 - p], np.float32)
            loc = np.arange(i0 - p, i1 - p)
            din, dout = ovl[k], ovl[k + 1]
            if din:
                m = loc < din
                if m.any():
                    seg[m] *= np.sin(0.5 * np.pi * (loc[m] + 0.5) / din)[:, None]
            if dout:
                m = loc >= L - dout
                if m.any():
                    seg[m] *= np.cos(0.5 * np.pi * (loc[m] - (L - dout) + 0.5) / dout)[:, None]
            out[i0 - start: i1 - start] += seg
        if self.video is not None and self.plan:
            self._apply_fills(out, start)
        return out

    def audio(self, clips, xf: int, start: int, n: int) -> str:
        """재생용: 16비트로 줄여 base64 로 보낸다."""
        x = self.render(clips, xf, int(start), max(0, min(int(n), self.sr * 5)))
        return base64.b64encode((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()).decode("ascii")

    # ------------------------------------------------------------ 영상: 구간 채우기
    MARGIN = {"bg": 0.1, "mute": 0.03}     # 구간 앞뒤에서 원래 소리와 겹쳐 잇는 길이(초)

    def _source(self):
        return next(iter(self.sources.values()), None)

    def set_fills(self, fills) -> list:
        """채울 구간들 [{a, b, kind: "bg"|"mute"}] (샘플) → 배경 소리를 어디서 가져올지 정해 둔다 (재생·저장에 쓰임)."""
        src = self._source()
        if self.video is None or src is None:
            return []
        fl = []
        for f in fills or []:
            a, b = max(0, int(f["a"])), min(src.n, int(f["b"]))
            if b > a:
                fl.append({"a": a, "b": b, "kind": "mute" if f.get("kind") == "mute" else "bg"})
        fl.sort(key=lambda f: f["a"])
        plan = [self._plan_one(src, f, fl) for f in fl]
        self.fills, self.plan = fl, plan
        return [{"a": p["a"], "b": p["b"], "kind": p["kind"],
                 "donor": (p["tiles"][0][0] / self.sr) if p["tiles"] else None, "tiled": len(p["tiles"]) > 1}
                for p in plan]

    def _features(self, src):
        """20ms 마다 24개 주파수 띠의 세기 (배경 소리 고르기용). 한 번만 계산한다."""
        if src.id in self._feat:
            return self._feat[src.id]
        sr, nfft = self.sr, 2048
        hop = max(1, int(sr * 0.02))
        nyq = sr / 2
        edges = np.geomspace(60, min(16000, nyq * 0.95), 25)
        fr = np.fft.rfftfreq(nfft, 1 / sr)
        idx = [np.where((fr >= lo) & (fr < hi))[0] for lo, hi in zip(edges[:-1], edges[1:])]
        win = np.hanning(nfft).astype(np.float32)
        F = max(1, (src.n - nfft) // hop + 1)
        bands = np.zeros((F, len(idx)), np.float32)
        energy = np.zeros(F, np.float32)
        blk = 1024
        for i0 in range(0, F, blk):
            i1 = min(F, i0 + blk)
            s0, s1 = i0 * hop, min(src.n, (i1 - 1) * hop + nfft)
            mono = np.asarray(src.mm[s0:s1], np.float32).mean(axis=1)
            if len(mono) < (i1 - 1 - i0) * hop + nfft:
                mono = np.pad(mono, (0, (i1 - 1 - i0) * hop + nfft - len(mono)))
            frames = np.lib.stride_tricks.sliding_window_view(mono, nfft)[::hop][: i1 - i0] * win
            S = np.abs(np.fft.rfft(frames, axis=1)) ** 2
            for k, ix in enumerate(idx):
                bands[i0:i1, k] = S[:, ix].sum(axis=1) if len(ix) else 0
            energy[i0:i1] = S.sum(axis=1)
        self._feat[src.id] = (hop, nfft, bands + 1e-12, energy + 1e-12)
        return self._feat[src.id]

    def _plan_one(self, src, f, fills) -> dict:
        sr = self.sr
        a, b, kind = f["a"], f["b"], f["kind"]
        m = int(self.MARGIN[kind] * sr)
        lead, tail = min(m, a), min(m, src.n - b)
        p = {"a": a, "b": b, "kind": kind, "lead": lead, "tail": tail, "need": b - a + lead + tail,
             "tiles": [], "xf": int(0.1 * sr), "gain": 1.0}
        if kind == "mute":
            return p
        hop, nfft, bands, energy = self._features(src)
        F = len(energy)
        bad = np.zeros(F, bool)                    # 채울 구간(앞뒤 여유 포함)에 걸치는 칸은 배경 소리로 쓰지 않는다
        for g in fills:
            gm = int(self.MARGIN[g["kind"]] * sr)
            i0 = max(0, (g["a"] - gm - nfft) // hop)
            i1 = min(F, (g["b"] + gm) // hop + 1)
            bad[i0:i1] = True
        # 비교 기준: 이 구간 바로 앞뒤 1초의 배경 소리
        r0, r1 = max(0, (a - sr) // hop), min(F, (b + sr) // hop + 1)
        ref_idx = np.array([i for i in range(r0, r1) if not bad[i]], int)
        if len(ref_idx) < 5:
            ref_idx = np.where(~bad)[0]
        if len(ref_idx) == 0:
            p["kind_used"] = "mute"
            return p
        ref = 10 * np.log10(bands[ref_idx].mean(axis=0))
        need_f = -(-p["need"] // hop) + nfft // hop
        near = bad.copy()          # 바로 옆(앞뒤 1초)에서 가져오면 같은 소리가 곧바로 두 번 들리므로 되도록 피한다
        near[max(0, (a - sr - nfft) // hop): min(F, (b + sr) // hop + 1)] = True
        cn = np.concatenate([[0], np.cumsum(near)])
        cb = np.concatenate([[0], np.cumsum(bad)])
        win_bad = lambda w: cb[w:] - cb[:-w]
        piece = need_f
        valid = np.where(cn[piece:] - cn[:-piece] == 0)[0] if piece <= F else np.array([], int)
        if len(valid) == 0 and piece <= F:
            valid = np.where(win_bad(piece) == 0)[0]
        if len(valid) == 0:                         # 구간이 너무 길면 쓸 수 있는 가장 긴 조각을 이어 붙인다
            runs, best, cur = [], 0, 0
            for v in ~bad:
                cur = cur + 1 if v else 0
                best = max(best, cur)
            piece = best
            min_f = int(0.3 * sr / hop) + nfft // hop
            if piece < min_f:
                p["kind_used"] = "mute"
                return p
            valid = np.where(win_bad(piece) == 0)[0]
        step = max(1, len(valid) // 4000)
        cand = valid[::step]
        cbands = np.concatenate([np.zeros((1, bands.shape[1])), np.cumsum(bands, axis=0, dtype=np.float64)])
        mean_b = (cbands[cand + piece] - cbands[cand]) / piece
        lb = 10 * np.log10(mean_b)
        gain = np.clip((ref - lb).mean(axis=1), -6, 6)
        diff = np.sqrt(((lb + gain[:, None] - ref) ** 2).mean(axis=1))
        ev = np.lib.stride_tricks.sliding_window_view(energy, piece)[cand]
        crest = 10 * np.log10(ev.max(axis=1) / np.median(ev, axis=1))
        k = int(np.argmin(diff + 0.5 * crest))
        d0, g = int(cand[k] * hop), float(10 ** (gain[k] / 20))
        P = min(piece * hop, src.n - d0)
        X = p["xf"]
        tiles, off = [], 0
        while True:
            L = min(P, p["need"] - off)
            tiles.append((d0, L, off))
            if off + L >= p["need"] or P <= X * 2:
                break
            off += P - X
        p["tiles"], p["gain"] = tiles, g
        return p

    def _donor(self, src, p, u0: int, u1: int) -> np.ndarray:
        out = np.zeros((u1 - u0, src.ch), np.float32)
        X, last = p["xf"], len(p["tiles"]) - 1
        for k, (s0, L, off) in enumerate(p["tiles"]):
            i0, i1 = max(u0, off), min(u1, off + L)
            if i1 <= i0:
                continue
            seg = np.array(src.mm[s0 + i0 - off: s0 + i1 - off], np.float32)
            loc = np.arange(i0 - off, i1 - off)
            w = np.ones(len(loc), np.float32)
            if k > 0:
                m = loc < X
                w[m] = np.sin(0.5 * np.pi * (loc[m] + 0.5) / X)
            if k < last:
                m = loc >= L - X
                w[m] = np.cos(0.5 * np.pi * (loc[m] - (L - X) + 0.5) / X)
            out[i0 - u0: i1 - u0] += seg * w[:, None]
        return out * p["gain"]

    def _apply_fills(self, out: np.ndarray, start: int):
        src = self._source()
        e = start + len(out)
        for p in self.plan:
            A, B, lead, tail = p["a"], p["b"], p["lead"], p["tail"]
            R0, R1 = A - lead, B + tail
            i0, i1 = max(start, R0), min(e, R1)
            if i1 <= i0:
                continue
            t = np.arange(i0, i1)
            wo, wd = np.zeros(len(t), np.float32), np.ones(len(t), np.float32)
            m = t < A
            if m.any():
                ph = (t[m] - R0 + 0.5) / max(1, lead)
                wo[m], wd[m] = np.cos(0.5 * np.pi * ph), np.sin(0.5 * np.pi * ph)
            m = t >= B
            if m.any():
                ph = (t[m] - B + 0.5) / max(1, tail)
                wo[m], wd[m] = np.sin(0.5 * np.pi * ph), np.cos(0.5 * np.pi * ph)
            seg = out[i0 - start: i1 - start] * wo[:, None]
            if p["tiles"]:
                seg += self._donor(src, p, i0 - R0, i1 - R0) * wd[:, None]
            out[i0 - start: i1 - start] = seg

    def video_out_path(self) -> Path:
        ap = self.video["as"]
        p = ap.with_name(ap.stem + "_fill" + ap.suffix)
        k = 2
        while p.exists():
            p = ap.with_name(f"{ap.stem}_fill_{k}{ap.suffix}")
            k += 1
        return p

    def save_video(self) -> bool:
        src = self._source()
        if self.video is None or src is None or self.saving:
            return False
        self.saving = True
        threading.Thread(target=self._save_video, args=(src,), name="editor-save-video", daemon=True).start()
        return True

    def _save_video(self, src):
        raw = self._dir() / "fill_out.f32"
        try:
            out = self.video_out_path()
            clips = [(src, 0, src.n)]
            blk, s, last = self.sr * 10, 0, -1.0
            with open(raw, "wb") as f:
                while s < src.n:
                    n = min(blk, src.n - s)
                    f.write(self.render(clips, 0, s, n).tobytes())
                    s += n
                    p = 0.8 * s / src.n
                    if p - last >= 0.05:
                        last = p
                        self._emit("ed_save_progress", progress=p)
            vpath = src.path if src.path.exists() else src.as_path   # 저장 전 결과를 그사이 저장했으면 옮겨 간 파일을 쓴다
            if not vpath.exists():
                raise OutputError("영상 파일을 찾을 수 없어요. 영상 목록에서 빼거나 옮겼는지 확인해 주세요.")
            vp = media.probe(vpath)
            self._emit("ed_save_progress", progress=0.85)
            media.mux(vp, raw, out)
            log.info("editor saved video %s (%d fills)", out, len(self.plan))
            self._emit("ed_saved", path=str(out))
        except NoBgmCatError as e:
            if e.detail:
                log.warning("editor save video: %s", e.detail)
            self._emit("ed_save_error", message=e.message)
        except OSError:
            log.exception("editor save video failed")
            self._emit("ed_save_error", message="파일을 저장하지 못했어요. 폴더에 쓰기 권한이 있는지, 저장 공간이 충분한지 확인해 주세요.")
        except Exception:
            log.exception("editor save video failed")
            self._emit("ed_save_error", message="저장 중 문제가 생겼어요.")
        finally:
            self.saving = False
            try:
                raw.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------ 저장
    def out_path(self, clips, fmt: str) -> Path:
        src = self._clips(clips)[0][0]
        ext, ap = "." + fmt, src.as_path
        p = ap.with_name(ap.stem + config.EDIT_SUFFIX + ext)
        k = 2
        while p.exists():
            p = ap.with_name(f"{ap.stem}{config.EDIT_SUFFIX}_{k}{ext}")
            k += 1
        return p

    def save(self, clips, xf: int, fmt: str) -> bool:
        if fmt not in config.AUDIO_FORMATS or self.saving:
            return False
        try:
            cl = self._clips(clips)
        except NoBgmCatError as e:
            self._emit("ed_save_error", message=e.message)
            return False
        if not cl:
            return False
        self.saving = True
        threading.Thread(target=self._save, args=(cl, int(xf), fmt), name="editor-save", daemon=True).start()
        return True

    def _save(self, cl, xf: int, fmt: str):
        tmp = None
        try:
            first = cl[0][0]
            out = self.out_path([{"src": first.id, "a": cl[0][1], "b": cl[0][2]}], fmt)
            tmp = out.with_name(out.stem + ".partial" + out.suffix)
            sr, ch = self.sr, self.ch
            if fmt == "mp3":
                codec = ["-c:a", "libmp3lame", "-b:a", "320k"] + ([] if sr in _MP3_RATES else ["-ar", "48000"])
            else:
                codec = ["-c:a", first.codec if first.codec in _WAV_CODECS else "pcm_s24le"]
            cmd = [media._tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
                   "-i", "pipe:0", *codec, str(tmp)]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=media._NO_WINDOW)
            err = []
            t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
            t.start()
            _, _, total = layout([b - a for _, a, b in cl], xf)
            blk, s, last = sr * 10, 0, -1.0
            try:
                while s < total:
                    n = min(blk, total - s)
                    proc.stdin.write(self.render(cl, xf, s, n).tobytes())
                    s += n
                    p = s / total
                    if p - last >= 0.05:
                        last = p
                        self._emit("ed_save_progress", progress=p)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            proc.wait()
            t.join(2)
            if proc.returncode != 0:
                raise OutputError("소리 파일을 만들지 못했어요.", (err[0] if err else b"").decode("utf-8", "replace")[-2000:])
            try:
                os.replace(tmp, out)
            except PermissionError as e:
                raise OutputError("파일을 저장하지 못했어요. 같은 이름의 파일이 다른 프로그램에서 열려 있는지 확인해 주세요.", str(e))
            log.info("editor saved %s (%.1fs, %d clips, xf %d)", out, total / sr, len(cl), xf)
            self._emit("ed_saved", path=str(out))
        except NoBgmCatError as e:
            if e.detail:
                log.warning("editor save: %s", e.detail)
            self._emit("ed_save_error", message=e.message)
        except OSError as e:
            log.exception("editor save failed")
            self._emit("ed_save_error", message="파일을 저장하지 못했어요. 폴더에 쓰기 권한이 있는지, 저장 공간이 충분한지 확인해 주세요.")
        except Exception:
            log.exception("editor save failed")
            self._emit("ed_save_error", message="저장 중 문제가 생겼어요.")
        finally:
            self.saving = False
            if tmp is not None and tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


class Listener:
    """영상 목록의 '듣기': 원본·기본값·더 강하게 결과를 풀어 두고 조금씩 보내 준다."""
    KEEP = 3

    def __init__(self):
        self._c = OrderedDict()
        self._lock = threading.Lock()
        self._n = 0

    def open(self, job_id: int, paths: dict) -> dict:
        key = tuple(sorted((k, str(v), os.path.getmtime(v) if v and os.path.exists(v) else 0) for k, v in paths.items() if v))
        with self._lock:
            ent = self._c.get(job_id)
            if ent and ent["key"] == key:
                self._c.move_to_end(job_id)
                return ent["info"]
        orig = paths.get("orig")
        pr = media.probe(Path(orig))
        sr, ch = pr.sample_rate, min(2, max(1, pr.channels))
        d = config.cache_dir() / "listen"
        d.mkdir(parents=True, exist_ok=True)
        srcs, info = {}, {"sr": sr, "ch": ch, "which": {}}
        for w, pth in paths.items():
            if not pth or not os.path.exists(pth):
                continue
            with self._lock:
                self._n += 1
                raw = d / f"l{job_id}_{w}_{self._n}.f32"
            dp = pr if w == "orig" else media.probe(Path(pth))
            n, mn, mx = decode(Path(pth), sr, ch, raw, dp.duration)
            src = Source(0, Path(pth), raw, n, ch, mn, mx, "")
            srcs[w] = src
            k = max(1, math.ceil(len(mn) / 700))
            a, b = _group(mn, mx, k)
            info["which"][w] = {"n": n, "peaks": _r(np.maximum(np.abs(a), np.abs(b)))}
        info["dur"] = max((s.n for s in srcs.values()), default=0) / sr
        with self._lock:
            old = self._c.pop(job_id, None)
            self._c[job_id] = {"key": key, "info": info, "src": srcs}
            while len(self._c) > self.KEEP:
                _, o = self._c.popitem(last=False)
                self._free(o)
        if old:
            self._free(old)
        return info

    @staticmethod
    def _free(ent):
        for s in ent["src"].values():
            s.mm = None
            try:
                s.raw.unlink()
            except OSError:
                pass

    def audio(self, job_id: int, which: str, start: int, n: int) -> str:
        with self._lock:
            ent = self._c.get(int(job_id))
        if not ent or which not in ent["src"]:
            return ""
        src, ch = ent["src"][which], ent["info"]["ch"]
        start, n = max(0, int(start)), max(0, min(int(n), ent["info"]["sr"] * 5))
        x = np.zeros((n, ch), np.float32)
        seg = np.asarray(src.mm[start: start + n])
        x[: len(seg)] = seg
        return base64.b64encode((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()).decode("ascii")

    def drop(self, job_id: int):
        with self._lock:
            ent = self._c.pop(int(job_id), None)
        if ent:
            self._free(ent)

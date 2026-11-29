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
    def __init__(self, sid: int, path: Path, raw: Path, n: int, ch: int, mn: np.ndarray, mx: np.ndarray, codec: str):
        self.id, self.path, self.raw, self.n, self.ch, self.codec = sid, path, raw, n, ch, codec
        self.mn, self.mx = mn, mx            # BASE 칸마다 (모든 채널 중) 최솟값·최댓값
        self.mm = np.memmap(raw, dtype=np.float32, mode="r", shape=(n, ch)) if n else np.zeros((0, ch), np.float32)
        try:
            self.mtime = path.stat().st_mtime
        except OSError:
            self.mtime = 0

    def info(self, sr: int) -> dict:
        k = max(1, math.ceil(len(self.mn) / COARSE_MAX))
        mn, mx = _group(self.mn, self.mx, k)
        return {"id": self.id, "name": self.path.name, "stem": self.path.stem, "path": str(self.path), "n": self.n,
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
        """파일을 차례대로 푼다 (뒤에서). 다 풀린 파일마다 ed_added 알림."""
        paths = [str(p) for p in paths if p]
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
                p, gen = self._pending.pop(0), self._gen
            try:
                src = self._load(Path(p), gen)
                if src is not None:
                    self._emit("ed_added", source=src.info(self.sr), sr=self.sr, ch=self.ch)
            except NoBgmCatError as e:
                self._emit("ed_error", message=f"{Path(p).name}: {e.message}")
                if e.detail:
                    log.warning("editor load %s: %s", p, e.detail)
            except Exception:
                log.exception("editor load failed %s", p)
                self._emit("ed_error", message=f"{Path(p).name}: 파일을 열지 못했어요.")

    def _load(self, path: Path, gen: int):
        if path.suffix.lower() not in config.AUDIO_EXTENSIONS:
            raise UnsupportedFile("편집 탭에는 MP3·WAV 소리 파일만 넣을 수 있어요.")
        with self._lock:      # 같은 파일을 다시 넣으면 이미 풀어 둔 것을 쓴다
            for s in self.sources.values():
                if s.path == path and path.exists() and s.mtime == path.stat().st_mtime:
                    ns = Source(self._next, path, s.raw, s.n, s.ch, s.mn, s.mx, s.codec)
                    self.sources[ns.id] = ns
                    self._next += 1
                    return ns
        pr = media.probe(path)
        with self._lock:
            if not self.sources:                  # 첫 파일의 샘플레이트·채널(최대 2)에 맞춘다
                self.sr, self.ch = pr.sample_rate, min(2, max(1, pr.channels))
            sr, ch, sid = self.sr, self.ch, self._next
            self._next += 1
        raw = self._dir() / f"src{sid}.f32"
        self._emit("ed_loading", name=path.name, progress=0.0)
        cmd = [media._tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-vn",
               "-ac", str(ch), "-ar", str(sr), "-f", "f32le", "pipe:1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=media._NO_WINDOW)
        err = []
        t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
        t.start()
        step = BASE * ch * 4
        mins, maxs, left, last = [], [], b"", 0.0
        total = max(1, int(pr.duration * sr))
        try:
            with open(raw, "wb") as f:
                while True:
                    buf = proc.stdout.read(READ_BYTES)
                    if not buf:
                        break
                    if gen != self._gen:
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
                    if p - last >= 0.05:
                        last = p
                        self._emit("ed_loading", name=path.name, progress=p)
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
        with self._lock:
            if gen != self._gen:
                return None
            src = Source(sid, path, raw, n, ch, mn, mx, pr.audio_codec if path.suffix.lower() == ".wav" else "")
            self.sources[sid] = src
        log.info("editor opened %s (%.1fs, %d Hz, %d ch)", path.name, n / sr, sr, ch)
        return src

    def clear(self):
        with self._lock:
            self._gen += 1
            self._pending.clear()
            olds = list(self.sources.values())
            self.sources = {}
            self.sr = self.ch = 0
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
        return out

    def audio(self, clips, xf: int, start: int, n: int) -> str:
        """재생용: 16비트로 줄여 base64 로 보낸다."""
        x = self.render(clips, xf, int(start), max(0, min(int(n), self.sr * 5)))
        return base64.b64encode((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()).decode("ascii")

    # ------------------------------------------------------------ 저장
    def out_path(self, clips, fmt: str) -> Path:
        src = self._clips(clips)[0][0]
        ext = "." + fmt
        p = src.path.with_name(src.path.stem + config.EDIT_SUFFIX + ext)
        k = 2
        while p.exists():
            p = src.path.with_name(f"{src.path.stem}{config.EDIT_SUFFIX}_{k}{ext}")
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

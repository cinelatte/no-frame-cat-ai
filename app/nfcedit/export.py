"""내보내기 (중간본 26).

영상: 원본으로, 화면과 같은 조각 목록(resolve.video_segments)을 따라간다. 재생용 준비물(1080까지·빠른 화질)은 쓰지 않고
같은 재료로 내보내기 화질(quality.export_mode — 원본 크기, CRF 12)로 다시 만든 뒤(캐시 열쇠 끝 '-x', 다음 번에는 다시 쓴다)
조각마다 프레임을 정확히 풀어 한 줄로 이어 인코딩한다(H.264 CRF 16, 소리 AAC 320k). 4K를 고르면 마지막에 lanczos로 늘린다.
소리: 미리 듣기와 같은 섞기(prep.mix_chunk)를 60초씩 이어 붙인다 → 영상에 넣거나 WAV·MP3로.
소리 클립 저장(NO BGM CAT): 원본 파일 전체(손질 결과 + 무음 구간, 원본 옆 이름 규칙) 또는 타임라인에 쓴 부분만(음량·페이드까지).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import replace

import numpy as np

from nfcore import gfx, punch, resolve
from nfcore.jobs import Cancelled
from nfcore.proc import KW as NOWIN
from nfcore.time import TPS

from . import gfxdesk, prep, quality
from .media import tools

PIECE = 60 * TPS
FINAL_CRF = "16"


def _x(key):
    return key + "-x"


class Export:
    def __init__(self, api):
        self.api = api
        self.state = None        # {"id", "title", "bubble", "f", "msg", "kind"}
        self._procs = []

    # ── 공통 ─────────────────────────────────────────
    def _prog(self, f, msg, title=None):
        st = self.state or {}
        self.state = dict(st, f=round(max(0.0, min(1.0, f)), 4), msg=msg, title=title or st.get("title", "내보내는 중"))
        self.api._tasks.push()

    def _run(self, cmd, what):
        r = subprocess.run(cmd, capture_output=True, **NOWIN)
        if r.returncode:
            raise RuntimeError(f"{what}: " + r.stderr.decode("utf-8", "replace")[-400:])

    def _kill(self):
        for p in self._procs:
            try:
                p.kill()
            except OSError:
                pass
        self._procs = []

    def cancel(self):
        self.api._q.cancel(kind="export")
        self._kill()

    def start(self, kind, opts):
        """kind: video | audio | clip. 대기열 'export' 줄에서 하나씩."""
        p = self.api._ed.project
        label = {"video": "영상 내보내기", "audio": "소리 내보내기", "clip": "소리 저장"}[kind]
        title = {"video": "영상 내보내는 중", "audio": "소리 내보내는 중", "clip": "소리 저장하는 중"}[kind]
        self.state = {"id": "export", "kind": kind, "title": title, "f": 0.0, "msg": "준비 중", "path": opts["path"]}
        self.api._tasks.push(force=True)

        def run(ctx):
            t0 = time.time()
            try:
                with quality.export_mode():
                    out = {"video": self._video, "audio": self._audio, "clip": self._clip}[kind](ctx, p, opts)
            except Cancelled:
                self._kill()
                self._cleanup(opts["path"])
                self.state = None
                self.api._tasks.push(force=True)
                self.api._notify({"type": "notice", "text": f"{label}를 멈췄습니다"})
                raise
            except Exception as e:      # noqa: BLE001
                self._kill()
                self._cleanup(opts["path"])
                self.state = None
                self.api._tasks.push(force=True)
                self.api._log.exception("%s 실패", label)
                self.api._notify({"type": "error", "text": f"{label}를 하지 못했습니다: {str(e)[:200]}"})
                raise
            self.state = None
            self.api._tasks.push(force=True)
            self.api._log.info("%s 끝 %s (%.1f초)", label, out, time.time() - t0)
            self.api._notify({"type": "exported", "path": out, "text": f"{label}를 마쳤습니다"})
            if kind == "video":
                try:
                    self.api._log.info("이음새 기록 %d곳", self.api._records.note_all(p, self._range(p, opts) if opts.get("range") else None))
                except Exception:      # noqa: BLE001  기록을 못 해도 내보낸 것은 그대로
                    self.api._log.exception("이음새 기록 못 함")
            return out
        self.api._q.add("export", run, lane="export", prio=10, key="export", label=label)

    @staticmethod
    def _cleanup(path):
        for f in (path + ".part.mp4", path + ".part.wav", path + ".part.mp3", path + ".part" + os.path.splitext(path)[1]):
            try:
                os.remove(f)
            except OSError:
                pass

    # ── 소리 ─────────────────────────────────────────
    def _wait_sound(self, ctx, p, rng, only=None):
        """소리 손질(배경음악 없애기·구간 채우기) 결과가 다 나올 때까지 기다린다."""
        by = p.media_by_id()
        lay = [g for g in resolve.audio_layout(only or p.timeline) if g.start < rng[1] and rng[0] < g.end]
        self.api._sound.queue(p)
        t0 = time.time()
        while True:
            src = self.api._sound_src(by)
            left = sum(1 for g in lay if src(g) is None)
            if not left:
                return lay, src
            bad = [v for v in self.api._sound.st.values() if v["state"] in ("error", "need")]
            if bad:
                raise RuntimeError("소리 손질을 끝내지 못한 클립이 있습니다: " + (bad[0].get("msg") or ""))
            if time.time() - t0 > 3600:
                raise RuntimeError("소리 손질을 너무 오래 기다렸습니다")
            self._prog(0.0, f"소리 손질이 끝나기를 기다리는 중 ({left}곳)")
            for _ in range(10):
                ctx.check()
                time.sleep(0.1)

    def _mix(self, ctx, p, rng, out, f0, f1, only=None):
        """rng 구간 소리를 48kHz 스테레오 16비트 WAV로 (60초씩 섞어 이어 붙인다)."""
        lay, src = self._wait_sound(ctx, p, rng, only)
        by = p.media_by_id()
        root = self.api._cache
        t0, t1 = rng
        n_all = prep.chunk_frames(t1 - t0)
        with wave.open(out, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(prep.MIX_SR)
            written, t, i = 0, t0, 0
            tag = f"{os.getpid()}-{int(time.time() * 1000)}"
            while t < t1:
                ctx.check()
                n = min(PIECE, t1 - t)
                segs = prep.chunk_segs(lay, t, n)
                key = f"exp-{tag}-{i}"
                path = prep.mix_chunk(root, segs, t, n, by, key, src)
                with wave.open(path) as r:
                    data = r.readframes(r.getnframes())
                want = min(prep.chunk_frames(t + n - t0) - written, len(data) // 4)
                w.writeframes(data[: want * 4])
                written += want
                os.remove(path)
                t += n
                i += 1
                self._prog(f0 + (f1 - f0) * (t - t0) / max(1, t1 - t0), "소리를 섞는 중")
            if written < n_all:
                w.writeframes(b"\0" * 4 * (n_all - written))
        return out

    def _audio(self, ctx, p, opts):
        rng = self._range(p, opts)
        path, fmt = opts["path"], opts.get("fmt", "wav")
        tmp = path + ".part.wav"
        self._mix(ctx, p, rng, tmp, 0.0, 0.9)
        if fmt == "mp3":
            self._prog(0.92, "MP3로 만드는 중")
            ff = tools()[0]
            self._run([ff, "-v", "error", "-y", "-i", tmp, "-c:a", "libmp3lame", "-b:a", "320k", path + ".part.mp3"], "MP3를 만들지 못했습니다")
            os.replace(path + ".part.mp3", path)
            os.remove(tmp)
        else:
            os.replace(tmp, path)
        return path

    @staticmethod
    def _range(p, opts):
        r = opts.get("range")
        end = p.timeline.end
        if r:
            a, b = max(0, int(r[0])), min(end, int(r[1]))
            if b > a:
                return a, b
        return 0, end

    # ── 영상 ─────────────────────────────────────────
    def _sources(self, ctx, p, rng, f0, f1):
        """화면 조각들 → [(조각, 파일, 파일 안 시작 초)] — 처리한 조각은 내보내기 화질로 다시 만든다."""
        tl, by = p.timeline, p.media_by_id()
        sigs = {m.id: m.sig for m in p.media}
        images = frozenset(m.id for m in p.media if m.kind == "image")
        root = self.api._cache
        segs = resolve.video_segments(tl, sigs, cached=lambda k: True, images=images, bypass=False)
        segs, zooms, _ = punch.apply(tl, segs, sigs, by, prep.view_size(tl.size), cached=lambda k: True)
        segs = [g for g in segs if g.start < rng[1] and rng[0] < g.end]
        pos = {c.id: c for _, c in tl.clips()}
        look = (tl.fps, tl.size)
        makers = {}
        for t in tl.tracks:
            for c in t.clips:
                if c.kind == "media" and c.media in by:
                    k = resolve.fx_key(sigs.get(c.media, c.media), c.fx)
                    if k:
                        makers.setdefault(k, ("fx", c))
        for s in tl.seams:
            if s.kind in ("cut", "xfade") or not (s.pre or s.post):
                continue
            left, right, _, _ = resolve.seam_zone(s, pos)
            if resolve.nfc_live(s, left, right):
                makers[resolve.seam_key(s, left, right, sigs, look)] = ("nfc" if s.kind == "nfc" else "tr", s, left, right)
        desk = self.api._seams
        by_clip = pos
        ramps = resolve.image_ramps(tl, images)
        conf = {}

        def direct(m):
            """24fps로 정리할 때 새로 만드는 프레임이 없으면 원본에서 쓸 장만 바로 꺼낸다 (중간본 45: 소재 전체를 한 번 더 압축하지 않아
            빠르고 화질도 덜 잃는다). → 정리 계획"""
            from . import seamwork
            if tl.fps != (24, 1) or not prep.needs_conform(m):
                return None
            self._prog(f0, f"{os.path.basename(m.path)} 프레임을 살펴보는 중")
            r = seamwork.cadence_of(m.path)
            return r if all(a == b or t <= 0 for a, b, t in r["map"]) else None

        def media_file(m):
            if prep.needs_conform(m):                     # 24fps로 정리한 사본도 내보내기 화질로
                if m.id not in conf:
                    out = os.path.join(root, "export", resolve.cache_key("confx", m.sig, resolve.PIECE_COLOR, *((3,) if prep._long(m) else ())) + ".mp4")
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    if not os.path.exists(out):
                        from . import seamwork
                        seamwork.render_conform(out, m.path, ctx)
                    conf[m.id] = out
                return conf[m.id]
            return m.path

        def dyed(c):                                     # 전환에 쓸 색 맞춘 화면
            k = resolve.fx_key(sigs.get(c.media, c.media), c.fx) if c.kind == "media" else None
            return make(k) if k and k in makers else None

        def make(key):
            out = prep.render_path(root, _x(key))
            if os.path.exists(out):
                return out
            if key in zooms:                             # 펀치 인: 색·컷 연결 처리를 내보내기 화질로 만든 뒤 그 위에서 확대
                sp = zooms[key]
                m = by[sp["media"]]
                src = make(sp["base"][1]) if sp["base"][0] == "cache" else media_file(m)
                return prep.render_punch(root, _x(key), sp, src, prep._same(m.size, tl.size), tl.fps, ctx)
            mk = makers.get(key)
            if mk is None:
                raise RuntimeError("처리한 조각을 다시 만들 재료가 없습니다")
            if mk[0] == "fx":
                c = mk[1]
                desk._render_fx(ctx, c, by[c.media].path, out)
            elif mk[0] == "nfc":
                _, s, a, b = mk
                desk._render_zone(ctx, s, a, b, by, out)
            else:
                _, s, a, b = mk
                prep.render_seam(root, _x(key), prep.seam_spec(s, a, b, by, tl.fps, tl.size, dyed), ctx)
            return out

        out = []
        for i, g in enumerate(segs):
            ctx.check()
            self._prog(f0 + (f1 - f0) * i / max(1, len(segs)), f"처리한 조각을 원본 화질로 만드는 중 ({i + 1} / {len(segs)})")
            if g.kind == "gap":
                out.append((g, None, 0.0))
            elif g.kind == "cache":
                out.append((g, make(g.ref), g.src_in / TPS))
            elif g.kind == "comp":
                fxk = None
                base = None
                if g.under:
                    base, fxk = make(g.under[0]), _x(g.under[0])
                elif g.clip and g.clip in by_clip:
                    c = by_clip[g.clip]
                    k = resolve.fx_key(sigs.get(c.media, c.media), c.fx) if c.kind == "media" else None
                    if k:
                        base, fxk = make(k), _x(k)
                    elif g.ref and g.ref in by and prep.needs_conform(by[g.ref]):
                        base = media_file(by[g.ref])
                self.api._gfx.wait(ctx, {k: j for k, j in (gfxdesk.spec_of(by_clip[c], tl.size, tl.fps) for c in g.over if gfx.of(by_clip[c]))},
                                   lambda left: self._prog(f0 + (f1 - f0) * i / max(1, len(segs)), f"텍스트와 그래픽을 그리는 중 ({left}개 남음)"))
                k = _x(prep.comp_key(g, by_clip, by, sigs, tl.size, tl.fps, ramps, base_sig=fxk))
                path = prep.render_path(root, k)
                if not os.path.exists(path):
                    prep.render_comp(root, k, prep.comp_spec(g, by_clip, by, tl.size, tl.fps, ramps, base_path=base, desk=self.api._gfx), ctx)
                out.append((g, path, 0.0))
            else:
                m = by.get(g.ref)
                if not m or not os.path.exists(m.path):
                    out.append((g, None, 0.0))
                else:
                    r = direct(m)
                    out.append((g, (m.path, [a for a, _, _ in r["map"]]) if r else media_file(m), g.src_in / TPS))
        return out

    def _video(self, ctx, p, opts, only_audio=None):
        tl = p.timeline
        rng = self._range(p, opts)
        path = opts["path"]
        W, H = tl.size
        fr = tl.fps
        F = tl.frame
        wav = path + ".part.wav"
        srcs = self._sources(ctx, p, rng, 0.0, 0.35)
        self._mix(ctx, p, rng, wav, 0.35, 0.42, only=only_audio)
        ff = tools()[0]
        rate = f"{fr[0]}/{fr[1]}"
        total = round((rng[1] - rng[0]) / F)
        vf = ["-vf", "scale=3840:2160:flags=lanczos"] if opts.get("size") == "4k" else []
        from nfc import io as nio
        from . import seamwork
        vids = [m for m in p.media if m.kind == "video" and os.path.exists(m.path)]
        tags = nio.color_tags(seamwork.color_of(vids[0].path)) if vids else []   # 원본의 색 정보 태그를 결과에도
        # 넘기는 화면(-i -)에도 같은 태그를 붙인다: 결과에만 붙이면 FFmpeg 9.1은 넘긴 화면을 다른 색 방식으로 보고 영상 전체 색을 한 번 더 바꾼다(중간본 34 → 어두워짐)
        enc = subprocess.Popen([ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{H}", "-r", rate,
                                *tags, "-i", "-", "-i", wav, "-map", "0:v", "-map", "1:a", *vf, "-c:v", "libx264", "-preset", "medium",
                                "-crf", FINAL_CRF, "-pix_fmt", "yuv420p", *tags, "-c:a", "aac", "-b:a", "320k",
                                "-frames:v", str(total), "-movflags", "+faststart", path + ".part.mp4"],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NOWIN)
        self._procs = [enc]
        err = []
        threading.Thread(target=lambda: err.append(enc.stderr.read()), daemon=True).start()
        fsize = W * H * 3 // 2
        black = bytes([16]) * (W * H) + bytes([128]) * (W * H // 2)
        done = 0
        try:
            for g, file, at in srcs:
                a, b = max(g.start, rng[0]), min(g.end, rng[1])
                n = round((b - rng[0]) / F) - round((a - rng[0]) / F)
                if n <= 0:
                    continue
                at += (a - g.start) / TPS
                last = black
                if isinstance(file, tuple):                # 원본에서 고른 장만
                    src, want = file
                    i0 = round(at * 24)
                    want = want[i0:i0 + n]
                    self._procs = [enc]
                    for buf in seamwork._yuv_frames(src, nio.probe(src), (W, H), want, f"{prep._fill(W, H)},format=yuv420p", self._procs) if want else ():
                        enc.stdin.write(buf)
                        last = bytes(buf) if n == 1 else buf
                        n -= 1
                        done += 1
                        if done % 12 == 0:
                            ctx.check()
                            self._prog(0.42 + 0.58 * done / max(1, total), f"영상을 만드는 중 · {done} / {total}프레임")
                    last = bytes(last)
                elif file:
                    dec = subprocess.Popen([ff, "-v", "error", "-nostdin", "-ss", f"{at:.6f}", "-i", file, "-map", "0:v:0",
                                            "-vf", f"fps={rate},{prep._fill(W, H)},format=yuv420p", "-frames:v", str(n),
                                            "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **NOWIN)
                    self._procs = [enc, dec]
                    got = 0
                    while got < n:
                        buf = dec.stdout.read(fsize)
                        if len(buf) < fsize:
                            break
                        enc.stdin.write(buf)
                        last = buf
                        got += 1
                        done += 1
                        if done % 12 == 0:
                            ctx.check()
                            self._prog(0.42 + 0.58 * done / max(1, total), f"영상을 만드는 중 · {done} / {total}프레임")
                    dec.stdout.close()
                    dec.wait()
                    n -= got
                for _ in range(n):                         # 모자라면 마지막 장면을 이어서 (빈 곳은 검은 화면)
                    enc.stdin.write(last)
                    done += 1
                    if done % 24 == 0:
                        ctx.check()
            enc.stdin.close()
            enc.wait()
        except (BrokenPipeError, OSError) as e:
            raise RuntimeError("영상을 만들지 못했습니다: " + (b"".join(err).decode("utf-8", "replace")[-300:] or str(e)))
        if enc.returncode:
            raise RuntimeError("영상을 만들지 못했습니다: " + b"".join(err).decode("utf-8", "replace")[-300:])
        os.replace(path + ".part.mp4", path)
        os.remove(wav)
        self._prog(1.0, "끝났습니다")
        return path

    # ── 소리 클립 저장 (NO BGM CAT) ─────────────────────
    def _clip(self, ctx, p, opts):
        from .sound import clip_spec
        tl, by = p.timeline, p.media_by_id()
        tr, c = tl.find(opts["clip_id"])
        m = by[c.media]
        fmt, scope, path = opts["fmt"], opts["scope"], opts["path"]
        ff = tools()[0]
        if scope == "clip":
            only = replace(tl, tracks=(replace(tr, clips=(c,)),), seams=())
            rng = (c.start, c.end)
            if fmt == "video":
                return self._video(ctx, p, {"path": path, "range": rng}, only_audio=only)
            tmp = path + ".part.wav"
            self._mix(ctx, p, rng, tmp, 0.0, 0.9, only=only)
        else:                                               # 원본 파일 전체: 손질 결과 + 무음 구간
            sp = clip_spec(c)
            if sp:
                self._wait_sound(ctx, p, (c.start, c.end), only=replace(tl, tracks=(replace(tr, clips=(c,)),), seams=()))
            from nfsound import clean
            base = self.api._sound.path(m, sp) if sp else m.path
            self._prog(0.3, "소리를 만드는 중")
            x = clean.decode(ff, base)
            if not sp:
                off = int(round(clean._offset(tools()[1], m.path) * clean.SR))
                if off:
                    x = np.concatenate([np.zeros((off, 2), np.float32), x])
            mute = next((f for f in c.fx if f.kind == "mute" and f.on), None)
            if mute:
                x = x.copy()
                ramp = int(0.03 * clean.SR)
                for a, b in mute.p.get("ranges", []):
                    i0, i1 = int(a / TPS * clean.SR), min(len(x), int(b / TPS * clean.SR))
                    if i1 <= i0:
                        continue
                    x[i0:i1] = 0
                    k = min(ramp, i0)
                    if k:
                        x[i0 - k:i0] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
                    k = min(ramp, len(x) - i1)
                    if k:
                        x[i1:i1 + k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
            tmp = path + ".part.wav"
            clean.write_wav24(tmp, x)
            if fmt == "video":
                self._prog(0.7, "영상에 소리를 넣는 중 (화면은 다시 압축하지 않음)")
                ext = os.path.splitext(path)[1]
                self._run([ff, "-v", "error", "-y", "-i", m.path, "-i", tmp, "-map", "0:v:0", "-map", "1:a", "-c:v", "copy",
                           "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", path + ".part" + ext],
                          "영상을 만들지 못했습니다")
                os.replace(path + ".part" + ext, path)
                os.remove(tmp)
                return path
        if fmt == "mp3":
            self._prog(0.92, "MP3로 만드는 중")
            self._run([ff, "-v", "error", "-y", "-i", tmp, "-c:a", "libmp3lame", "-b:a", "320k", path + ".part.mp3"], "MP3를 만들지 못했습니다")
            os.replace(path + ".part.mp3", path)
            os.remove(tmp)
        else:
            os.replace(tmp, path)
        self._prog(1.0, "끝났습니다")
        return path


def nbc_name(m, c, scope, fmt):
    """NO BGM CAT 이름 규칙: 원본이름_NoBgmCat[_strong][_voice][_clean][_loud] (채우기만이면 _fill), 부분이면 _part."""
    from .sound import clip_spec
    sp = clip_spec(c) or {}
    b = sp.get("bgm")
    stem = os.path.splitext(os.path.basename(m.path))[0]
    if b:
        tag = "_NoBgmCat" + ("_strong" if b.get("strong") else "") + ("_voice" if b.get("voice") else "") \
              + ("_clean" if b.get("denoise") else "") + ("_loud" if b.get("loud") else "")
    elif sp.get("fills"):
        tag = "_fill"
    else:
        tag = "_edit"
    if scope == "clip":
        tag += "_part"
    ext = {"mp3": ".mp3", "wav": ".wav"}.get(fmt) or (os.path.splitext(m.path)[1] if scope == "file" else ".mp4")
    return stem + tag + ext

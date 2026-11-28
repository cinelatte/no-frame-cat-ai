"""배경음 분리 엔진.

1) estimate(): 영상 소리를 좌우 합친 한 채널로 두 모델(BandIt v2, TIGER-DnR)에 넣어
   각 모델이 본 '음악' 소리를 구하고, 원래 샘플레이트로 바꿔 작업 폴더에 저장한다.
   (저장해 두므로 '더 강하게 다시 처리'는 모델을 다시 돌리지 않는다.)
2) render(): 주파수 칸마다 음악 비율을 구해 좌우 채널 각각에서 걷어 내고, 원본 화면에 붙인다.
     BandIt 비율 rb = min(1, |BandIt 음악| / |원본|), TIGER 비율 rt 도 같은 방식
     음악 비율 r = (1 - w) * sqrt(rb * rt) + w * rb      (기본값 w=0.5, 더 강하게 w=0.75)
     결과 = 원본 - ISTFT(STFT(원본) * r)
"""
import json
import os
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import torch

from . import config, device as devmod, media
from .errors import Cancelled, GpuMemoryError, ModelMissing, NoBgmCatError
from .log import get_logger

ProgressFn = Callable[[float, str], None]
log = get_logger()
PREPARE_MSG = "잠시 기다려 주세요 · 처음 한 번은 처리 준비가 필요해요."
MUSIC_FILES = ("est_bandit.f32", "est_tiger.f32")
VOICE_FILES = ("est_bandit_speech.f32", "est_tiger_dialog.f32")


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


class Engine:
    def __init__(self, dev: Optional[torch.device] = None):
        self.dev = dev or devmod.pick()
        self.bandit = None
        self.tiger = None          # TIGER 음악 네트워크
        self.tiger_dialog = None   # TIGER 대사 네트워크 ('대사만 남기기')
        self.denoiser = None       # DeepFilterNet3 ('녹음 잡음 제거', 처음 쓸 때 불러옴)

    # ------------------------------------------------------------------ 모델
    def load(self, progress: ProgressFn = lambda f, m: None):
        if self.bandit is not None and self.tiger is not None:
            return
        md = config.models_dir()
        bw, tw, tc = md / config.BANDIT_WEIGHTS_FILE, md / config.TIGER_WEIGHTS_FILE, md / config.TIGER_CONFIG_FILE
        for p in (bw, tw, tc):
            if not p.exists():
                raise ModelMissing("분리 모델 파일이 없어요. 프로그램을 다시 설치해 주세요.", str(p))
        t0 = time.time()
        progress(0.0, PREPARE_MSG)
        from .models.bandit.bandit import Bandit
        m = Bandit(in_channels=1, stems=["speech", "music"], band_type="musical", n_bands=64,
                   normalize_channel_independently=False, treat_channel_as_feature=True, n_sqm_modules=8,
                   emb_dim=128, rnn_dim=256, bidirectional=True, rnn_type="GRU", mlp_dim=512,
                   hidden_activation="Tanh", hidden_activation_kwargs=None, complex_mask=True, use_freq_weights=True,
                   n_fft=2048, win_length=2048, hop_length=512, window_fn="hann_window", wkwargs=None, power=None,
                   center=True, normalized=True, pad_mode="reflect", onesided=True, fs=config.BANDIT_SR)
        ck = torch.load(bw, map_location="cpu", weights_only=True)
        sd = {k[6:]: v for k, v in ck["state_dict"].items()
              if k.startswith("model.") and not k.startswith("model.mask_estim.sfx.")}
        del ck
        m.load_state_dict(sd, strict=True)
        self.bandit = m.eval().to(self.dev)
        progress(0.5, PREPARE_MSG)

        from safetensors.torch import load_file
        from .models.tiger.tiger import TIGER
        cfg = json.loads(tc.read_text(encoding="utf-8"))
        keys = ("out_channels", "in_channels", "num_blocks", "upsampling_depth", "att_n_head", "att_hid_chan",
                "att_kernel_size", "att_stride", "win", "stride", "num_sources", "sample_rate")
        weights = load_file(str(tw))
        nets = {}
        for name in ("music", "dialog"):     # DnR 가중치에는 음악·대사·효과음 네트워크가 따로 들어 있다
            t = TIGER(**{k: cfg[k] for k in keys if k in cfg})
            pre = name + "."
            t.load_state_dict({k[len(pre):]: v for k, v in weights.items() if k.startswith(pre)}, strict=True)
            nets[name] = t.eval().to(self.dev)
        del weights
        self.tiger, self.tiger_dialog = nets["music"], nets["dialog"]
        progress(1.0, PREPARE_MSG)
        log.info("models loaded on %s in %.1fs", self.dev, time.time() - t0)

    # ------------------------------------------------------------ 1) 판단
    def estimate(self, job_dir: Path, pr: media.Probe, progress: ProgressFn, cancel=None, voice: bool = False):
        """판단 결과(음악 후보, voice 이면 대사 후보까지)를 만든다. 이미 있는 것은 다시 만들지 않는다."""
        job_dir.mkdir(parents=True, exist_ok=True)
        self.load(lambda f, m: progress(0.02 * f, m))
        need_music = not all((job_dir / f).exists() for f in MUSIC_FILES) or not (job_dir / "meta.json").exists()
        need_voice = voice and not all((job_dir / f).exists() for f in VOICE_FILES)
        if not (need_music or need_voice):
            return
        _check(cancel)
        progress(0.02, "소리를 꺼내는 중이에요.")
        n_b = media.decode_audio(pr.path, job_dir / "in_bandit.f32", config.BANDIT_SR, 1)
        n_t = media.decode_audio(pr.path, job_dir / "in_tiger.f32", config.TIGER_SR, 1)
        n_native = media.decode_audio(pr.path, job_dir / "mix.f32", pr.sample_rate, pr.channels) if need_music else None
        (job_dir / "mix.f32").unlink(missing_ok=True)
        _check(cancel)
        heads = [h for h, need in (("music", need_music), ("speech", need_voice)) if need]
        bandit_out = {"music": job_dir / "est_bandit_48k.f32", "speech": job_dir / "est_bandit_speech_48k.f32"}
        passes = [("bandit", 1.0)] + ([("tiger_music", 0.8)] if need_music else []) + ([("tiger_dialog", 0.8)] if need_voice else [])
        total = sum(w for _, w in passes)
        spans, acc = {}, 0.04
        for name, w in passes:
            spans[name] = (acc, 0.88 * w / total)
            acc += 0.88 * w / total
        what = "대사와 배경음" if need_voice else "배경음"
        try:
            a0, d0 = spans["bandit"]
            self._run_bandit(job_dir / "in_bandit.f32", n_b, {h: bandit_out[h] for h in heads},
                             lambda f: progress(a0 + d0 * f, f"{what} 후보를 찾는 중 · 첫 번째 모델 {round(f * 100)}%"), cancel)
            if need_music:
                a1, d1 = spans["tiger_music"]
                self._run_tiger(self.tiger, job_dir / "in_tiger.f32", n_t, job_dir / "est_tiger_44k.f32",
                                lambda f: progress(a1 + d1 * f, f"배경음 후보를 확인하는 중 · 두 번째 모델 {round(f * 100)}%"), cancel)
            if need_voice:
                a2, d2 = spans["tiger_dialog"]
                self._run_tiger(self.tiger_dialog, job_dir / "in_tiger.f32", n_t, job_dir / "est_tiger_dialog_44k.f32",
                                lambda f: progress(a2 + d2 * f, f"대사 후보를 확인하는 중 · 두 번째 모델 {round(f * 100)}%"), cancel,
                                track=2)
        except NoBgmCatError:
            raise
        except RuntimeError as e:
            if devmod.is_oom(e):
                devmod.free_memory(self.dev)
                raise GpuMemoryError("그래픽카드 메모리가 부족해요. 다른 프로그램(게임, 영상 편집 등)을 닫고 다시 시도해 주세요.", str(e))
            raise
        finally:
            devmod.free_memory(self.dev)
        _check(cancel)
        conv = []
        if need_music:
            conv += [("est_bandit_48k.f32", config.BANDIT_SR, "est_bandit.f32"), ("est_tiger_44k.f32", config.TIGER_SR, "est_tiger.f32")]
        if need_voice:
            conv += [("est_bandit_speech_48k.f32", config.BANDIT_SR, "est_bandit_speech.f32"),
                     ("est_tiger_dialog_44k.f32", config.TIGER_SR, "est_tiger_dialog.f32")]
        for src, sr, dst in conv:
            media.resample_raw(job_dir / src, sr, job_dir / dst, pr.sample_rate)
            (job_dir / src).unlink(missing_ok=True)
        for f in ("in_bandit.f32", "in_tiger.f32"):
            (job_dir / f).unlink(missing_ok=True)
        if need_music:
            (job_dir / "meta.json").write_text(json.dumps({
                "source": str(pr.path), "mtime": pr.path.stat().st_mtime, "size": pr.path.stat().st_size,
                "sample_rate": pr.sample_rate, "channels": pr.channels, "samples": n_native}), encoding="utf-8")

    @torch.no_grad()
    def _run_bandit(self, in_raw: Path, n: int, outs: dict, prog, cancel):
        """8초 구간, 4초 간격, Hann 창으로 겹쳐 더한다. outs: {"music"/"speech": 결과 파일} — 한 번에 같이 계산."""
        x = np.memmap(in_raw, dtype=np.float32, mode="r", shape=(n,))
        heads = list(outs)
        out_raw = outs[heads[0]]
        res = {h: np.memmap(outs[h], dtype=np.float32, mode="w+", shape=(n,)) for h in heads}
        chunk, hop = int(config.BANDIT_CHUNK_S * config.BANDIT_SR), int(config.BANDIT_HOP_S * config.BANDIT_SR)
        win = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(chunk) / (chunk - 1))
        wsum = np.memmap(str(out_raw) + ".w", dtype=np.float32, mode="w+", shape=(n,))
        starts = list(range(-chunk + hop, n, hop))
        m = self.bandit
        seg = np.zeros(chunk, dtype=np.float32)
        for i, s in enumerate(starts):
            _check(cancel)
            a, b = max(0, s), min(n, s + chunk)
            seg[:] = 0
            seg[a - s:b - s] = x[a:b]
            t = torch.from_numpy(seg).to(self.dev).view(1, 1, chunk)
            X = m.stft(t)
            q = m.tf_model(m.band_split(X))
            for h in heads:
                mask = m.mask_estim[h](q)
                y = m.istft(torch.reshape(X * mask.to(X.dtype), X.shape), chunk).reshape(chunk).float().cpu().numpy()
                res[h][a:b] += (y * win)[a - s:b - s]
            wsum[a:b] += win[a - s:b - s]
            prog((i + 1) / len(starts))
        for h in heads:
            _divide_blocks(res[h], wsum, 1e-8)
            res[h].flush()
        del res, wsum
        Path(str(out_raw) + ".w").unlink(missing_ok=True)

    @torch.no_grad()
    def _run_tiger(self, net, in_raw: Path, n: int, out_raw: Path, prog, cancel, track: int = 0):
        """공식 방식과 같게 12초 구간, 4초 간격으로 처리하고 겹친 추정을 평균한다."""
        x = np.memmap(in_raw, dtype=np.float32, mode="r", shape=(n,))
        out = np.memmap(out_raw, dtype=np.float32, mode="w+", shape=(n,))
        chunk, hop = int(config.TIGER_CHUNK_S * config.TIGER_SR), int(config.TIGER_HOP_S * config.TIGER_SR)
        cnt = np.memmap(str(out_raw) + ".w", dtype=np.float32, mode="w+", shape=(n,))
        starts = list(range(-(chunk - hop), n, hop))
        seg = np.zeros(chunk, dtype=np.float32)
        for i, s in enumerate(starts):
            _check(cancel)
            a, b = max(0, s), min(n, s + chunk)
            seg[:] = 0
            seg[a - s:b - s] = x[a:b]
            t = torch.from_numpy(seg).to(self.dev).view(1, 1, chunk)
            y = net(t)[0, track, :chunk].float().cpu().numpy()  # 공식 코드와 같게: 음악 네트워크 0번, 대사 네트워크 2번 출력
            out[a:b] += y[a - s:b - s]
            cnt[a:b] += 1
            prog((i + 1) / len(starts))
        _divide_blocks(out, cnt, 1.0)
        out.flush()
        del out, cnt
        Path(str(out_raw) + ".w").unlink(missing_ok=True)

    # ------------------------------------------------------------ 2) 결과
    @staticmethod
    def has_estimates(job_dir: Path, pr: media.Probe, voice: bool = False) -> bool:
        try:
            meta = json.loads((job_dir / "meta.json").read_text(encoding="utf-8"))
            st = pr.path.stat()
            return (meta["source"] == str(pr.path) and meta["mtime"] == st.st_mtime and meta["size"] == st.st_size
                    and all((job_dir / f).exists() for f in MUSIC_FILES + (VOICE_FILES if voice else ())))
        except (OSError, ValueError, KeyError):
            return False

    def _clean(self, job_dir: Path, pr: media.Probe, strength: float, progress: ProgressFn, cancel, tag: str,
               loud: bool = False, voice: bool = False, denoise: bool = False):
        """배경음을 걷어 낸 소리(float32 raw, 원본 샘플레이트·채널)를 만들어 (경로, 음량 필터)를 돌려준다.
        voice   : 배경음악 + 효과음·주변 소리를 지우고 대사만 남긴다 (대사 판별 결과 사용)
        denoise : 그다음 녹음 잡음을 줄인다 (DeepFilterNet3)
        loud    : 원본과 결과의 음량(LUFS)을 재서 원본 음량까지 키우는 필터를 만든다 (최대 +12dB)."""
        meta = json.loads((job_dir / "meta.json").read_text(encoding="utf-8"))
        C = meta["channels"]
        mix_raw = job_dir / f"mix_{tag}.f32"
        progress(0.0, "소리를 꺼내는 중이에요.")
        media.decode_audio(pr.path, mix_raw, pr.sample_rate, C)
        try:
            n = min(meta["samples"], mix_raw.stat().st_size // (4 * C))
            mix = np.memmap(mix_raw, dtype=np.float32, mode="r", shape=(n, C))
            files = VOICE_FILES if voice else MUSIC_FILES
            eb = np.memmap(job_dir / files[0], dtype=np.float32, mode="r")
            et = np.memmap(job_dir / files[1], dtype=np.float32, mode="r")
            clean_raw = job_dir / f"clean_{tag}.f32"
            out = np.memmap(clean_raw, dtype=np.float32, mode="w+", shape=(n, C))
            N, H = config.MASK_NFFT, config.MASK_HOP
            win = torch.hann_window(N)
            # 블록 길이를 hop 의 배수로 맞춰 프레임 격자가 블록마다 같게 한다 (한 번에 계산한 것과 동일한 결과)
            block = max(H, int(config.MASK_BLOCK_S * pr.sample_rate) // H * H)
            margin = config.MASK_MARGIN
            starts = list(range(0, n, block))
            for i, s in enumerate(starts):
                _check(cancel)
                a, b = max(0, s - margin), min(n, s + block + margin)
                L = b - a
                pad = "reflect" if L > N // 2 else "constant"
                st = lambda y: torch.stft(y, N, H, window=win, center=True, pad_mode=pad, return_complex=True)
                xs = torch.from_numpy(np.ascontiguousarray(mix[a:b].T))  # (C, L)
                mag = st(xs.mean(0)).abs() + 1e-9
                rb = (st(_slice(eb, a, b)).abs() / mag).clamp(max=1.0)
                rt = (st(_slice(et, a, b)).abs() / mag).clamp(max=1.0)
                if voice:   # 대사 비율: 두 모델이 함께 대사라고 볼수록 남긴다 (w 가 클수록 엄격)
                    r = (1.0 - strength) * 0.5 * (rb + rt) + strength * torch.sqrt(rb * rt)
                    clean = torch.istft(st(xs) * r, N, H, window=win, center=True, length=L).T.numpy()
                else:       # 음악 비율만큼 빼 낸다
                    r = (1.0 - strength) * torch.sqrt(rb * rt) + strength * rb
                    music = torch.istft(st(xs) * r, N, H, window=win, center=True, length=L)
                    clean = (xs - music).T.numpy()
                e = min(n, s + block)
                out[s:e] = clean[s - a:e - a]
                progress(0.05 + (0.55 if denoise else 0.75) * (i + 1) / len(starts),
                         "대사만 남기고 있어요." if voice else "배경음을 지우고 있어요.")
            step = 1 << 22
            peak = max((float(np.max(np.abs(out[i:i + step]))) for i in range(0, n, step)), default=0.0)
            if peak > 1.0:  # 드물게 1을 넘으면 잘림 대신 전체를 살짝 줄인다
                for i in range(0, n, step):
                    out[i:i + step] = out[i:i + step] / peak * 0.999
            out.flush()
            del out, mix
            if denoise:
                _check(cancel)
                dn_raw = job_dir / f"clean_dn_{tag}.f32"
                try:
                    self._get_denoiser().run_file(clean_raw, dn_raw, pr.sample_rate, C, n,
                                                  lambda f: progress(0.6 + 0.2 * f, "녹음 잡음을 줄이고 있어요."), cancel)
                except RuntimeError as e:
                    dn_raw.unlink(missing_ok=True)
                    if devmod.is_oom(e):
                        devmod.free_memory(self.dev)
                        raise GpuMemoryError("그래픽카드 메모리가 부족해요. 다른 프로그램(게임, 영상 편집 등)을 닫고 다시 시도해 주세요.", str(e))
                    raise
                finally:
                    devmod.free_memory(self.dev)
                os.replace(dn_raw, clean_raw)
            af = None
            if loud:
                _check(cancel)
                progress(0.82, "원래 음량을 맞추는 중이에요.")
                if meta.get("loud_orig") is None:
                    meta["loud_orig"] = media.loudness(mix_raw, pr.sample_rate, C)
                    (job_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
                lc = media.loudness(clean_raw, pr.sample_rate, C)
                gain = max(0.0, min(config.LOUD_MAX_GAIN_DB, meta["loud_orig"] - lc))
                af = media.loud_filter(gain)
                log.info("loud: 원본 %.1f LUFS, 결과 %.1f LUFS, +%.1fdB", meta["loud_orig"], lc, gain)
            return clean_raw, af
        finally:
            mix_raw.unlink(missing_ok=True)

    def _get_denoiser(self):
        if self.denoiser is None:
            from .denoise import Denoiser
            self.denoiser = Denoiser(self.dev)
        self.denoiser.load()
        return self.denoiser

    def render(self, job_dir: Path, pr: media.Probe, strength: float, out_path: Path, progress: ProgressFn, cancel=None,
               loud: bool = False, voice: bool = False, denoise: bool = False):
        """결과 영상(원본 화면 + 새 소리). 소리 파일(MP3·WAV)이면 같은 형식의 소리 파일."""
        tag = uuid.uuid4().hex[:8]
        clean_raw, af = self._clean(job_dir, pr, strength, progress, cancel, tag, loud, voice, denoise)
        try:
            _check(cancel)
            if pr.is_audio:
                progress(0.85, "결과 소리 파일을 만드는 중이에요.")
                media.encode_audio(pr, clean_raw, out_path, pr.container_ext.lstrip("."), af)
            else:
                progress(0.85, "결과 영상을 만드는 중이에요.")
                media.mux(pr, clean_raw, out_path, af)
        finally:
            clean_raw.unlink(missing_ok=True)
        progress(1.0, "끝났어요.")

    def render_audio(self, job_dir: Path, pr: media.Probe, strength: float, out_path: Path, fmt: str,
                     progress: ProgressFn = lambda f, m: None, cancel=None, loud: bool = False,
                     voice: bool = False, denoise: bool = False):
        """소리 파일(MP3 320kbps / WAV 24비트). 결과 영상에서 다시 뽑지 않고 판단 결과로 바로 만든다."""
        tag = uuid.uuid4().hex[:8]
        clean_raw, af = self._clean(job_dir, pr, strength, progress, cancel, tag, loud, voice, denoise)
        try:
            progress(0.85, "소리 파일을 만드는 중이에요.")
            media.encode_audio(pr, clean_raw, out_path, fmt, af)
        finally:
            clean_raw.unlink(missing_ok=True)
        progress(1.0, "끝났어요.")


def _divide_blocks(out, den, floor, step=1 << 22):
    for i in range(0, out.shape[0], step):
        out[i:i + step] = out[i:i + step] / np.maximum(den[i:i + step], floor)


def _slice(m: np.ndarray, a: int, b: int) -> torch.Tensor:
    """[a, b) 구간. 파일이 짧으면(변환 오차로 몇 샘플) 0으로 채운다."""
    z = np.zeros(b - a, dtype=np.float32)
    e = min(b, m.shape[0])
    if e > a:
        z[:e - a] = m[a:e]
    return torch.from_numpy(z)

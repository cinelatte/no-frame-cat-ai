"""녹음 잡음 제거 (DeepFilterNet3, 48kHz 에서 동작).
배경음을 걷어 낸 소리에 남은 지지직·웅웅거림·바람 소리 같은 녹음 잡음을 줄인다. 말소리 크기는 거의 그대로 둔다.

모델 코드(models/dfnet)는 NO VOICE CAT 과 같은 것이다: 원본 df 패키지를 옮기고, Rust 로 된 신호 처리(libdf)는
Python 3.14 Windows 판이 없어 models/dfnet/dsp.py 에서 PyTorch 로 똑같이 계산한다.
48kHz 변환은 추가 부품(scipy) 없이 FFmpeg 로 한다."""
import os
from pathlib import Path

import numpy as np
import torch

from . import config, media
from .errors import Cancelled, ModelMissing
from .log import get_logger

log = get_logger()
DF_SR = 48000


class Denoiser:
    def __init__(self, dev: torch.device):
        self.dev = dev
        self._m = None

    def load(self):
        if self._m is not None:
            return
        from .models.dfnet import _compat, dsp
        from .models.dfnet.config import config as dfconfig
        base = config.models_dir() / config.DF_DIR
        ck = base / "checkpoints" / "model_120.ckpt.best"
        if not (base / "config.ini").exists() or not ck.exists():
            raise ModelMissing("잡음 제거 모델 파일이 없어요. 프로그램을 다시 설치해 주세요.", str(base))
        dfconfig.load(str(base / "config.ini"), config_must_exist=True, allow_defaults=True, allow_reload=True)
        _compat.set_device(self.dev)
        from .models.dfnet.deepfilternet3 import ModelParams, init_model
        p = ModelParams()
        st = dsp.DFState(p.sr, p.fft_size, p.hop_size, p.nb_erb, p.min_nb_freqs)
        model = init_model(st, run_df=True, train_mask=True)
        model.load_state_dict(torch.load(ck, map_location="cpu", weights_only=True))
        model.to(self.dev).eval()
        self._m = (model, st, p.nb_df, dsp.norm_alpha(p.sr, p.hop_size, p.norm_tau))

    @torch.no_grad()
    def _enhance(self, audio: torch.Tensor) -> torch.Tensor:
        """df.enhance.enhance 와 같은 계산. audio: (C, T) 48kHz."""
        from .models.dfnet import dsp
        from .models.dfnet._compat import as_complex, as_real
        model, st, nb_df, a = self._m
        if hasattr(model, "reset_h0"):
            model.reset_h0(batch_size=audio.shape[0], device=self.dev)
        orig = audio.shape[-1]
        audio = torch.nn.functional.pad(audio, (0, st.n))
        spec = st.analysis(audio)
        erb_feat = dsp.erb_norm(dsp.erb(spec, st.widths), a).unsqueeze(1)
        spec_feat = as_real(dsp.unit_norm(spec[..., :nb_df], a).unsqueeze(1))
        spec = as_real(spec.unsqueeze(1))
        out = model(spec.to(self.dev).clone(), erb_feat.to(self.dev), spec_feat.to(self.dev))[0].cpu()
        y = st.synthesis(as_complex(out.squeeze(1)))
        d = st.n - st.hop
        return y[:, d:orig + d]

    def run_file(self, in_raw: Path, out_raw: Path, sr: int, channels: int, n: int,
                 progress=lambda f: None, cancel=None, block_s: float = 60.0):
        """float32 raw(원본 샘플레이트·채널, n 샘플) → 잡음을 줄인 같은 모양의 raw.
        48kHz 로 바꾼 뒤 1분씩 처리하고(1초 겹쳐 서서히 이음) 원래 샘플레이트로 되돌린다."""
        self.load()
        in_raw, out_raw = Path(in_raw), Path(out_raw)
        a48, b48 = in_raw.with_name(in_raw.name + ".48k"), out_raw.with_name(out_raw.name + ".48k")
        back = out_raw.with_name(out_raw.name + ".back")
        try:
            if sr != DF_SR:
                media.resample_raw(in_raw, sr, a48, DF_SR, channels)
            src = a48 if sr != DF_SR else in_raw
            m = os.path.getsize(src) // (4 * channels)
            x = np.memmap(src, dtype=np.float32, mode="r", shape=(m, channels))
            out = np.memmap(b48, dtype=np.float32, mode="w+", shape=(m, channels))
            blk, ov = int(block_s * DF_SR), DF_SR
            fade = np.linspace(0, 1, ov, dtype=np.float32)[:, None]
            starts = list(range(0, m, blk))
            for i, s in enumerate(starts):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                a, b = max(0, s - ov), min(m, s + blk)
                seg = torch.from_numpy(np.ascontiguousarray(x[a:b].T, dtype=np.float32))
                y = self._enhance(seg).numpy()
                if y.shape[1] < b - a:
                    y = np.pad(y, ((0, 0), (0, b - a - y.shape[1])))
                y = y[:, :b - a].T
                k = s - a
                if k > 0:            # 앞 블록과 겹친 1초는 서서히 바꿔 이음
                    out[a:s] = out[a:s] * (1 - fade[-k:]) + y[:k] * fade[-k:]
                out[s:b] = y[k:]
                progress((i + 1) / len(starts))
            out.flush()
            del out, x
            if sr != DF_SR:
                media.resample_raw(b48, DF_SR, back, sr, channels)
                res = back
            else:
                res = b48
            # 길이를 원본과 똑같이 맞춘다
            got = os.path.getsize(res) // (4 * channels)
            y = np.memmap(res, dtype=np.float32, mode="r", shape=(got, channels))
            o = np.memmap(out_raw, dtype=np.float32, mode="w+", shape=(n, channels))
            step = 1 << 20
            for i in range(0, n, step):
                j = min(n, i + step)
                if i < got:
                    k = min(j, got)
                    o[i:k] = y[i:k]
                if j > got:
                    o[max(i, got):j] = 0
            peak = 0.0
            for i in range(0, n, step):
                peak = max(peak, float(np.abs(o[i:i + step]).max()) if n else 0.0)
            if peak > 0.999:
                for i in range(0, n, step):
                    o[i:i + step] = o[i:i + step] / peak * 0.999
            o.flush()
            del o, y
        finally:
            for p in (a48, b48, back):
                p.unlink(missing_ok=True)

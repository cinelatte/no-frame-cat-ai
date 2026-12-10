"""DeepFilterNet 신호 처리(libdf, Rust)를 PyTorch 로 다시 쓴 것.
원본 libdf 에는 Python 3.14 용 Windows 판이 없어서 같은 계산을 직접 한다.
(원본: https://github.com/Rikorose/DeepFilterNet libDF/src/lib.rs — MIT / Apache 2.0)
2단계 시험 환경의 libdf 결과와 수치가 같은지 research/stage6/test_dfnet.py 로 확인했다."""
import math
import numpy as np
import torch

MEAN_NORM_INIT = (-60.0, -90.0)
UNIT_NORM_INIT = (0.001, 0.0001)


def erb_widths(sr=48000, fft_size=960, nb_bands=32, min_nb_freqs=2):
    def freq2erb(f): return 9.265 * math.log1p(f / (24.7 * 9.265))
    def erb2freq(n): return 24.7 * 9.265 * (math.exp(n / 9.265) - 1.0)
    freq_width = sr / fft_size
    lo, hi = freq2erb(0.0), freq2erb(sr // 2)
    step = (hi - lo) / nb_bands
    erb, prev, over = [], 0, 0
    for i in range(1, nb_bands + 1):
        fb = int(round(erb2freq(lo + i * step) / freq_width))
        n = fb - prev - over
        if n < min_nb_freqs:
            over, n = min_nb_freqs - n, min_nb_freqs
        else:
            over = 0
        erb.append(n)
        prev = fb
    erb[-1] += 1
    too_large = sum(erb) - (fft_size // 2 + 1)
    if too_large > 0:
        erb[-1] -= too_large
    return erb


def norm_alpha(sr=48000, hop=480, tau=1.0):
    a_ = math.exp(-(hop / sr) / tau)
    p, a = 3, 1.0
    while a >= 1.0:
        a = round(a_, p)
        p += 1
    return a


class DFState:
    def __init__(self, sr=48000, fft_size=960, hop_size=480, nb_bands=32, min_nb_erb_freqs=2):
        self.sr, self.n, self.hop = sr, fft_size, hop_size
        h = fft_size // 2
        i = torch.arange(fft_size, dtype=torch.float64)
        s = torch.sin(0.5 * math.pi * (i + 0.5) / h)
        self.window = torch.sin(0.5 * math.pi * s * s).float()
        self.wnorm = 1.0 / (fft_size ** 2 / (2 * hop_size))
        self.widths = erb_widths(sr, fft_size, nb_bands, min_nb_erb_freqs)

    def erb_widths(self):
        return np.array(self.widths, dtype=np.uint64)

    def analysis(self, x: torch.Tensor) -> torch.Tensor:
        """x: (C, T) → (C, 프레임, F) 복소수. libdf 처럼 앞에 (창-hop) 만큼 0 을 둔 상태에서 hop 마다 한 프레임."""
        C, T = x.shape
        pad = self.n - self.hop
        frames = T // self.hop
        xp = torch.nn.functional.pad(x, (pad, 0))[:, :pad + frames * self.hop]
        fr = xp.unfold(1, self.n, self.hop) * self.window
        return torch.fft.rfft(fr, dim=-1) * self.wnorm

    def synthesis(self, spec: torch.Tensor) -> torch.Tensor:
        """(C, 프레임, F) 복소수 → (C, 프레임*hop). 역변환은 정규화하지 않음(realfft 와 같게)."""
        C, Tf, _ = spec.shape
        fr = torch.fft.irfft(spec, n=self.n, dim=-1) * self.n * self.window
        out = torch.zeros(C, (Tf + 1) * self.hop, dtype=fr.dtype)
        ov = self.n // self.hop
        for k in range(ov):
            seg = fr[:, :, k * self.hop:(k + 1) * self.hop].reshape(C, -1)
            out[:, k * self.hop:k * self.hop + Tf * self.hop] += seg
        # libdf 는 프레임마다 앞 hop 만큼만 내보내고 나머지는 다음 프레임에 더한다
        return out[:, :Tf * self.hop]


def erb(spec: torch.Tensor, widths, db=True) -> torch.Tensor:
    """(C, T, F) 복소수 → (C, T, 밴드) 밴드별 평균 에너지(dB)."""
    p = spec.real ** 2 + spec.imag ** 2
    out, s = [], 0
    for w in widths:
        out.append(p[..., s:s + w].mean(-1))
        s += w
    e = torch.stack(out, -1)
    return 10 * torch.log10(e + 1e-10) if db else e


def erb_norm(x: torch.Tensor, alpha: float) -> torch.Tensor:
    C, T, B = x.shape
    state = torch.linspace(MEAN_NORM_INIT[0], MEAN_NORM_INIT[1], B).repeat(C, 1)
    out = torch.empty_like(x)
    for t in range(T):
        state = x[:, t] * (1 - alpha) + state * alpha
        out[:, t] = (x[:, t] - state) / 40.0
    return out


def unit_norm(spec: torch.Tensor, alpha: float) -> torch.Tensor:
    C, T, F = spec.shape
    state = torch.linspace(UNIT_NORM_INIT[0], UNIT_NORM_INIT[1], F).repeat(C, 1)
    out = torch.empty_like(spec)
    mag = spec.abs()
    for t in range(T):
        state = mag[:, t] * (1 - alpha) + state * alpha
        out[:, t] = spec[:, t] / state.sqrt()
    return out

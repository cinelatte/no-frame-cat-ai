"""DeepFilterNet 원본 코드(df 패키지)가 쓰던 도구를 대신하는 작은 모음.
loguru·libdf·df.utils 없이 돌아가게 한다."""
import logging
import numpy as np
import torch
from torch import Tensor

from . import dsp

logger = logging.getLogger("NoBgmCat.dfnet")


def as_complex(x: Tensor):
    if torch.is_complex(x):
        return x
    if x.shape[-1] != 2:
        raise ValueError(f"Last dimension need to be of length 2 (re + im), but got {x.shape}")
    if x.stride(-1) != 1:
        x = x.contiguous()
    return torch.view_as_complex(x)


def as_real(x: Tensor):
    if torch.is_complex(x):
        return torch.view_as_real(x)
    return x


_device = None


def get_device():
    return _device or torch.device("cpu")


def set_device(d):
    global _device
    _device = d


def get_norm_alpha(log: bool = True) -> float:
    p = ModelParams()
    return dsp.norm_alpha(p.sr, p.hop_size, p.norm_tau)


def unit_norm_init(num_freq_bins: int) -> np.ndarray:
    return np.linspace(dsp.UNIT_NORM_INIT[0], dsp.UNIT_NORM_INIT[1], num_freq_bins, dtype=np.float32)


class ModelParams:
    """df.model.ModelParams 대신: DeepFilterNet3 설정만 쓴다."""

    def __init__(self):
        from .deepfilternet3 import ModelParams as P
        self.__dict__["_p"] = P()

    def __getattr__(self, a):
        return getattr(self._p, a)

"""처리 장치 선택. 운영체제별로 달라지는 부분은 이 파일에만 둔다.

Windows: NVIDIA(CUDA) 필수. Mac: Apple 칩(MPS). 개발·테스트용으로 CPU 도 허용한다.
"""
import os
import platform

import torch

from .errors import GpuUnavailable


def describe() -> dict:
    info = {"os": platform.system(), "torch": torch.__version__, "cuda": torch.cuda.is_available(),
            "mps": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())}
    if info["cuda"]:
        p = torch.cuda.get_device_properties(0)
        info["gpu"] = p.name
        info["gpu_memory_gb"] = round(p.total_memory / 1024 ** 3, 1)
    return info


def pick(allow_cpu: bool = None) -> torch.device:
    if allow_cpu is None:
        allow_cpu = os.environ.get("NOBGMCAT_ALLOW_CPU") == "1"
    if torch.cuda.is_available():
        return torch.device("cuda")
    if platform.system() == "Darwin" and getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    if allow_cpu:
        n = os.cpu_count() or 2
        torch.set_num_threads(max(1, n))
        return torch.device("cpu")
    raise GpuUnavailable("NVIDIA 그래픽카드를 찾지 못했어요. 이 프로그램은 NVIDIA 그래픽카드가 있어야 사용할 수 있습니다.")


def is_oom(exc: BaseException) -> bool:
    if isinstance(exc, getattr(torch.cuda, "OutOfMemoryError", ())):
        return True
    return "out of memory" in str(exc).lower()


def free_memory(dev: torch.device):
    if dev.type == "cuda":
        torch.cuda.empty_cache()
    elif dev.type == "mps":
        try:
            torch.mps.empty_cache()
        except Exception:
            pass

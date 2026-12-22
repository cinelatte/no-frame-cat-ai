"""보간 (이음매 다듬기).

같은 순간에 해당하는 앞 영상 프레임 a 와 뒤 영상 프레임 b 를 받아,
a 에서 b 로 mix(0~1) 만큼 넘어간 중간 프레임을 만든다.

두 가지 방식이 있다.
  "rife"  : RIFE (rife-ncnn-vulkan 실행 파일). 기본값. 실행 파일 위치는 set_rife() 로 정한다.
  "opencv": OpenCV 광학 흐름으로 만든 대체 구현. RIFE 를 쓸 수 없을 때 쓴다.
"""
import os
import subprocess
import tempfile

import cv2
import numpy as np

from .flowutil import clean_edge, flow, gray_norm, keep_edge, resize_flow, warp

SIZE = (960, 540)
PAD = 32                 # 화면 밖에서 끌려 들어올 자리: 가장자리를 거울처럼 이어 붙여 둔다


def _flags():
    try:
        from nfcore.proc import flags
        return flags()
    except ImportError:
        return 0x08000000 if os.name == "nt" else 0


_rife = {"exe": None, "model": None, "gpu": "0", "env": None}


def set_rife(exe, model, gpu="0", env=None):
    """RIFE 실행 파일, 모델 폴더(예: rife-v4.6), 사용할 그래픽카드 번호를 정한다."""
    _rife.update(exe=exe, model=model, gpu=str(gpu), env=env)


def rife_ready():
    return bool(_rife["exe"]) and os.path.isfile(_rife["exe"]) and os.path.isdir(_rife["model"] or "")


def between(a, b, mix, method="rife"):
    if mix <= 0:
        return a
    if mix >= 1:
        return b
    ca, cb = clean_edge(a), clean_edge(b)
    out = None
    if method == "rife" and rife_ready():
        pad = lambda f: cv2.copyMakeBorder(f, PAD, PAD, PAD, PAD, cv2.BORDER_REFLECT_101)      # noqa: E731
        out = _between_rife(pad(ca), pad(cb), mix)
        if out is not None:
            out = out[PAD:-PAD, PAD:-PAD].copy()
    if out is None:
        out = _between_opencv(ca, cb, mix)
    return keep_edge(out, a, b, mix)


def _between_rife(a, b, mix):
    """RIFE 로 만든 중간 프레임. 만들지 못하면 None."""
    with tempfile.TemporaryDirectory() as d:
        pa, pb, po = (os.path.join(d, n) for n in ("a.png", "b.png", "o.png"))
        # cv2.imwrite 는 윈도우에서 한글이 들어간 경로에 저장하지 못하므로 직접 쓴다
        for path, img in ((pa, a), (pb, b)):
            with open(path, "wb") as fh:
                fh.write(cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes())
        env = dict(os.environ, **(_rife["env"] or {}))
        r = subprocess.run([_rife["exe"], "-0", pa, "-1", pb, "-o", po, "-m", _rife["model"],
                            "-s", f"{mix:.6f}", "-g", _rife["gpu"]],
                           capture_output=True, env=env,
                           creationflags=_flags())
        out = None
        if r.returncode == 0 and os.path.isfile(po):
            out = cv2.imdecode(np.fromfile(po, np.uint8), cv2.IMREAD_COLOR)
    return out if out is not None and out.shape == a.shape else None


def _between_opencv(a, b, mix):
    H, W = a.shape[:2]
    ga = gray_norm(cv2.resize(a, SIZE, interpolation=cv2.INTER_AREA))
    gb = gray_norm(cv2.resize(b, SIZE, interpolation=cv2.INTER_AREA))
    f_ab = cv2.GaussianBlur(flow(ga, gb), (0, 0), 2.0)
    f_ba = cv2.GaussianBlur(flow(gb, ga), (0, 0), 2.0)
    # 중간 프레임의 각 점에서 a, b 쪽으로 거슬러 올라가는 흐름 (근사)
    to_a = resize_flow(-mix * f_ab, W, H)
    to_b = resize_flow(-(1 - mix) * f_ba, W, H)
    wa = warp(a, to_a, cv2.BORDER_REFLECT_101).astype(np.float32)
    wb = warp(b, to_b, cv2.BORDER_REFLECT_101).astype(np.float32)
    return np.clip(wa * (1 - mix) + wb * mix, 0, 255).astype(np.uint8)

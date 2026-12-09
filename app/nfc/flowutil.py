"""광학 흐름(두 프레임 사이에서 각 점이 어디로 움직였는지) 계산 도우미."""
import threading

import cv2
import numpy as np

_local = threading.local()   # 계산기는 스레드마다 따로 (여러 영상을 동시에 검사할 때 하나를 같이 쓰면 프로그램이 꺼진다)


def _dis():
    d = getattr(_local, "dis", None)
    if d is None:
        d = _local.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    return d


def gray_norm(f):
    """밝기 차이의 영향을 없애기 위해 평균·표준편차를 맞춘 흑백 프레임."""
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    return np.clip(g * 48 + 128, 0, 255).astype(np.uint8)


def flow(a_gray, b_gray):
    """a 의 각 점 p 에 대해, b 에서 같은 내용이 있는 위치가 p + flow(p) 이다."""
    return _dis().calc(a_gray, b_gray, None)


def grid(h, w):
    return np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))


def warp(img, fl, border=cv2.BORDER_REPLICATE):
    """out(p) = img(p + fl(p))."""
    h, w = fl.shape[:2]
    gx, gy = grid(h, w)
    return cv2.remap(img, gx + fl[..., 0], gy + fl[..., 1], cv2.INTER_LINEAR, borderMode=border)


def valid_mask(fl_ab, fl_ba, tol=1.5, margin=0.05):
    """앞뒤 흐름이 서로 맞아떨어지는 (믿을 수 있는) 점만 True. 가장자리는 뺀다."""
    back = warp(fl_ba, fl_ab)
    ok = np.hypot(fl_ab[..., 0] + back[..., 0], fl_ab[..., 1] + back[..., 1]) < tol
    h, w = ok.shape
    my, mx = int(h * margin), int(w * margin)
    ok[:my] = False
    ok[-my:] = False
    ok[:, :mx] = False
    ok[:, -mx:] = False
    return ok


def resize_flow(fl, w, h):
    """흐름을 다른 해상도로 바꾼다 (벡터 크기도 함께 조정)."""
    sh, sw = fl.shape[:2]
    out = cv2.resize(fl, (w, h), interpolation=cv2.INTER_LINEAR)
    out[..., 0] *= w / sw
    out[..., 1] *= h / sh
    return out


def smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)

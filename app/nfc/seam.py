"""이음매 하나의 처리 계획: 색 맞춤 -> 위치 맞춤 -> 보간.

용어
  a : 앞 영상에서 마지막으로 쓰는 프레임 번호
  b : 뒤 영상에서 앞 영상 a 번과 같은 순간인 프레임 번호 (실제로 이어 붙는 첫 프레임은 b+1)
  d : 이음매 기준 시간. 앞 영상 a+d 번과 뒤 영상 b+d 번이 같은 순간이다.

여러 영상을 이을 때는 앞에서부터 차례로 계획을 세운다.
뒤 영상의 색·위치는 "결과 영상에 실제로 나가는 앞 영상 프레임"(앞 이음매의 보정까지 반영된 것)에
맞추기 때문에, 이음매마다 바로 앞 영상에 맞추는 방식이 자연스럽게 이어진다.
"""
from dataclasses import dataclass, field

import numpy as np

from . import align, color, morph


@dataclass
class SeamPlan:
    a: int
    b: int
    last_a: int
    last_b: int
    gains: np.ndarray = None       # gains[k]: 뒤 영상 b+k 번에 곱할 색 비율 (k<0 은 gains[0])
    T: tuple = None                # 위치 맞춤 변환
    amt: np.ndarray = None         # amt[k]: 뒤 영상 b+k 번에 적용할 위치 맞춤 양
    window: tuple = None           # 보간 구간 (d0, d1)
    method: str = "rife"
    info: dict = field(default_factory=dict)

    def correct_b(self, frame, m):
        """뒤 영상 m 번 원본 프레임에 이 이음매의 색·위치 보정을 적용한다."""
        k = m - self.b
        if self.gains is not None:
            if k < 0:
                frame = color.apply(frame, self.gains[0])
            elif k < len(self.gains):
                frame = color.apply(frame, self.gains[k])
        if self.T is not None:
            if k < 0:
                a = self.amt[0]
            elif k < len(self.amt):
                a = self.amt[k]
            else:
                a = 0.0
            frame, _ = align.apply(frame, self.T, float(a))
        return frame

    def mix_at(self, d):
        """보간 구간 안이면 앞→뒤로 넘어간 비율(0~1), 아니면 None."""
        if self.window is None:
            return None
        d0, d1 = self.window
        if d0 <= d <= d1:
            return (d - d0 + 1) / (d1 - d0 + 2)
        return None


def window(a, b, last_a, last_b, half=3):
    """보간 구간 [d0, d1] 을 정한다. 양쪽 영상에 모두 프레임이 있는 범위 안에서만 잡는다."""
    total = 2 * half
    lo, hi = -b, min(last_a - a, last_b - b)     # 두 영상이 겹치는 범위
    d0 = max(lo, -half + 1)
    d1 = min(hi, d0 + total - 1)
    d0 = max(lo, d1 - total + 1)
    if d1 < d0:
        return None
    return d0, d1


def make_plan(get_a, get_b, a, b, last_a, last_b, *, do_color=True, do_align=True,
              do_morph=True, fade=30, half=3, method="rife"):
    """get_a(n): 결과 영상에 나가는 모습의 앞 영상 프레임, get_b(n): 뒤 영상 원본 프레임."""
    p = SeamPlan(a, b, last_a, last_b, method=method)
    n = int(min(fade, last_b - b))
    if do_color and n >= 1:
        gains, seam_gain = color.plan(get_a(a), [get_b(b + k) for k in range(n + 1)], n)
        p.gains = gains[:n + 1]
        p.info["color_gain_bgr"] = [round(float(x), 4) for x in seam_gain]
    if do_align:
        bb = get_b(b) if p.gains is None else color.apply(get_b(b), p.gains[0])
        T, resid = align.estimate(get_a(a), bb)
        H, W = bb.shape[:2]
        applied = align.limit(T, W, H)       # 확대 한도 안에서 적용할 비율
        p.T = T
        p.amt = align.amounts(max(n, 1) + 1, max(n, 1)) * applied
        z = align.matrix(T, applied, W, H)[1]
        p.info["align"] = {"scale": round(T[0], 4), "tx": round(T[1], 1), "ty": round(T[2], 1),
                           "residual_px": round(resid, 1), "applied": round(applied, 3),
                           "zoom_at_seam": round(z, 4)}
    if do_morph:
        p.window = window(a, b, last_a, last_b, half)
        if p.window:
            p.info["morph_window"] = list(p.window)
            p.info["morph_method"] = method if (method != "rife" or morph.rife_ready()) else "opencv"
    return p

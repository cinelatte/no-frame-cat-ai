"""이음매 하나의 처리 계획: 색감 맞춤 -> 위치 맞춤 -> 보간.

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

from . import texture
from . import align, color, morph
from .grade import Grade


@dataclass
class SeamPlan:
    a: int
    b: int
    last_a: int
    last_b: int
    grade: Grade = None            # 색감 맞춤 (뒤 영상 전체에 계속 적용)
    T: tuple = None                # 위치 맞춤 변환
    amt: np.ndarray = None         # amt[k]: 뒤 영상 b+k 번에 적용할 위치 맞춤 양
    window: tuple = None           # 보간 구간 (d0, d1)
    method: str = "rife"
    ease: bool = False             # 보간 비율을 부드러운 곡선으로 (긴 보간)
    blend: str = "morph"           # 보간 구간을 넘기는 방식: "morph"(모양을 옮김) | "dissolve"(겹침)
    sharp: float = 0.0             # 뒤 영상 선명도 보정량 (texture.sharp_amount), 이음매 뒤 서서히 0 으로
    fps: float = 30.0
    ramp: dict = None              # 속도 맞춤 (ramp.decide), 없으면 None
    follow: dict = None            # 겹치기 카메라 따라가기: {"side": 멈춘 쪽 "a"|"b", "M": {d: 2x3}} (follow.py)
    soft: dict = None              # 겹치기 질감 맞춤: {"side": 또렷한 쪽 "a"|"b", "sigma": 원래 크기 가우스}
    prep: dict = None              # 따라가기 겹치기 넘어가기 준비 {"side","n","edge","sigma","dl"} (engine._prep)
    lshift: float = 0.0            # 뒤 영상 밝기 맞춤 (Lab L, 8비트 단위): 초점 맞은 곳(인물) 밝기를 앞 영상에 — 이음매 뒤 서서히 0 으로
    info: dict = field(default_factory=dict)

    def correct_b(self, frame, m):
        """뒤 영상 m 번 원본 프레임에 이 이음매의 색·위치 보정을 적용한다."""
        k = m - self.b
        if self.grade is not None:
            frame = self.grade.apply(frame, k)
        if self.T is not None:
            if k < 0:
                a = self.amt[0]
            elif k < len(self.amt):
                a = self.amt[k]
            else:
                a = 0.0
            frame, _ = align.apply(frame, self.T, float(a))
        if self.sharp:
            w = texture.fade_weight(k, self.fps)
            if w > 0:
                frame = texture.apply_sharp(frame, self.sharp * w, texture.SEAM_SIGMA)
        if self.lshift:
            w = texture.fade_weight(k, self.fps)
            if w > 0:
                frame = texture.shift_l(frame, self.lshift * w)
        return frame

    def mix_at(self, d):
        """보간 구간 안이면 앞→뒤로 넘어간 비율(0~1), 아니면 None."""
        if self.window is None:
            return None
        d0, d1 = self.window
        if d0 <= d <= d1:
            x = (d - d0 + 1) / (d1 - d0 + 2)
            return x * x * (3 - 2 * x) if self.ease else x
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
    if do_color:
        ds = [d for d in (-2, 0, 2) if 0 <= b + d <= last_b and 0 <= a + d <= last_a]
        g = Grade([get_a(a + d) for d in ds], [get_b(b + d) for d in ds])
        if g.ok:
            g.set_drift(drift_gains(get_b, b, n))
            p.grade = g
        p.info["grade"] = g.info
    if do_align:
        bb = get_b(b) if p.grade is None else p.grade.apply(get_b(b), 0)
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


def drift_gains(get_b, b, n, step=5):
    """뒤 영상 자체의 색 변화: gains[k] 를 b+k 번에 곱하면 b 번의 색 수준이 된다 (k=0..n)."""
    if n < 1:
        return [np.ones(3)]
    drift = {0: np.ones(3)}
    keys = list(range(0, n, step)) + [n]
    for prev, cur in zip(keys[:-1], keys[1:]):
        g, _ = color.gain_between(get_b(b + prev), get_b(b + cur))
        drift[cur] = drift[prev] * g
    ks = np.array(sorted(drift))
    logs = np.stack([np.interp(np.arange(n + 1), ks, np.log([drift[k][c] for k in ks])) for c in range(3)], 1)
    return list(np.exp(logs))

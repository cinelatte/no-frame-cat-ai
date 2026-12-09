"""속도 맞춤: 이음매 앞뒤의 움직임 속도가 크게 다를 때 서서히 빨라지거나 느려지게 한다.

앞 영상 끝이 거의 멈춰 있고 뒤 영상이 처음부터 빠르게 움직이면(예: 카메라가 바로 돌기 시작),
뒤 영상 처음 0.5~1초를 느린 속도에서 원래 속도로 서서히 올린다 ("in").
반대로 앞 영상 끝이 빠르고 뒤 영상이 멈춰 있으면 앞 영상 끝을 서서히 늦춘다 ("out").
느리게 하면서 생기는 사이 프레임은 보간으로 만들고, 그 구간의 소리도 같은 비율로 늘린다.
"""
import numpy as np

from . import texture

RATIO = 2.5        # 빠른 쪽이 느린 쪽의 이 배수보다 빠르고
GAP_PX = 4.0       # 차이가 이 픽셀(화면 폭 1920 기준, 프레임당)보다 크면 속도 맞춤
LONG_RATIO = 4.0   # 이 배수 이상 차이 나면 1초, 아니면 0.5초에 걸쳐 맞춤
MIN_RATE = 0.15    # 가장 느린 속도(원래 속도의 비율)
MAX_RATE = 0.8


def speed(get, idx):
    """idx 구간의 평소 움직임 속도 (프레임당 픽셀, 가운데값)."""
    idx = list(idx)
    v = [texture.motion_px(get(idx[i]), get(idx[i + 1])) for i in range(len(idx) - 1)]
    return float(np.median(v)) if v else 0.0


def decide(va, vb, fps):
    """속도 맞춤 계획. 필요 없으면 None."""
    if vb > RATIO * va and vb - va > GAP_PX:
        side, ratio = "in", vb / max(va, 0.5)
    elif va > RATIO * vb and va - vb > GAP_PX:
        side, ratio = "out", va / max(vb, 0.5)
    else:
        return None
    sec = 1.0 if ratio >= LONG_RATIO else 0.5
    n = max(4, round(float(fps) * sec))
    r0 = float(np.clip(1.0 / ratio, MIN_RATE, MAX_RATE))
    x = (np.arange(n) + 0.5) / n
    rates = r0 + (1 - r0) * x * x * (3 - 2 * x)             # 느림 -> 원래 속도 (부드러운 곡선)
    m = max(1, int(round(rates.sum())))
    rates = rates * (m / rates.sum())                         # 원본을 정수 프레임만큼 쓰도록 맞춤
    xs = np.concatenate([[0.0], np.cumsum(rates)[:-1]])       # 구간 첫 프레임에서 얼마나 나아갔는지
    return {"side": side, "sec": sec, "n": n, "m": m, "r0": round(r0, 3), "x": xs.tolist(),
            "va": round(va, 2), "vb": round(vb, 2)}


def positions(r, anchor):
    """실제로 읽을 원본 위치들. "in": anchor(뒤 영상 이음매 뒤 첫 프레임)부터, "out": anchor(앞 영상 마지막 프레임)까지."""
    xs = r["x"]
    if r["side"] == "in":
        return [anchor + x for x in xs]
    return [anchor - xs[len(xs) - 1 - i] for i in range(len(xs))]

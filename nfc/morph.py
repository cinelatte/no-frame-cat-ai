"""보간 (이음매 다듬기).

같은 순간에 해당하는 앞 영상 프레임 a 와 뒤 영상 프레임 b 를 받아,
a 에서 b 로 mix(0~1) 만큼 넘어간 중간 프레임을 만든다.

1단계 시험용: OpenCV 광학 흐름으로 만든 대체 구현이다.
실제 프로그램에서는 이 함수만 RIFE 로 바꿔 끼우면 된다 (입력·출력이 같다).
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm, resize_flow, warp

SIZE = (960, 540)


def between(a, b, mix):
    if mix <= 0:
        return a
    if mix >= 1:
        return b
    H, W = a.shape[:2]
    ga = gray_norm(cv2.resize(a, SIZE, interpolation=cv2.INTER_AREA))
    gb = gray_norm(cv2.resize(b, SIZE, interpolation=cv2.INTER_AREA))
    f_ab = cv2.GaussianBlur(flow(ga, gb), (0, 0), 2.0)
    f_ba = cv2.GaussianBlur(flow(gb, ga), (0, 0), 2.0)
    # 중간 프레임의 각 점에서 a, b 쪽으로 거슬러 올라가는 흐름 (근사)
    to_a = resize_flow(-mix * f_ab, W, H)
    to_b = resize_flow(-(1 - mix) * f_ba, W, H)
    wa = warp(a, to_a).astype(np.float32)
    wb = warp(b, to_b).astype(np.float32)
    return np.clip(wa * (1 - mix) + wb * mix, 0, 255).astype(np.uint8)

"""색·밝기 맞춤.

이음매에서 뒤 영상의 색을 앞 영상에 맞추고, 그 보정을 서서히 푼다.

단순히 화면 전체 평균을 비교하면 "화면 내용이 달라져서 생긴 차이"까지 색 차이로 잘못 본다.
그래서 광학 흐름으로 같은 내용끼리 짝지은 뒤, 그 짝들 사이의 색 비율만 잰다.

또 Seedance 는 시작 직후 몇 프레임 동안 스스로 색이 변하다가 자리를 잡는 경우가 많다.
이 변화(뒤 영상 자체의 색 흐름)도 같은 방법으로 재서, 보정을 풀 때 함께 상쇄한다.
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm, smoothstep, valid_mask, warp

SIZE = (480, 270)   # 색 분석용 축소 크기
STEP = 5            # 뒤 영상 자체의 색 흐름을 잴 때 건너뛰는 프레임 수
MAX_GAIN = 1.35     # 보정 한도 (이보다 큰 차이는 색 문제가 아니라 다른 장면일 가능성이 높다)


def _small(f):
    return cv2.resize(f, SIZE, interpolation=cv2.INTER_AREA)


def gain_between(ref, img):
    """img 에 곱하면 ref 의 색 수준이 되는 채널별 비율(B,G,R)과, 짝지어진 화면 비율을 돌려준다."""
    r, m = _small(ref), _small(img)
    gr, gm = gray_norm(r), gray_norm(m)
    f_rm, f_mr = flow(gr, gm), flow(gm, gr)
    ok = valid_mask(f_rm, f_mr)
    if ok.mean() < 0.03:  # 짝지을 수 있는 내용이 거의 없으면 보정하지 않는다
        return np.ones(3), float(ok.mean())
    mw = warp(m, f_rm).astype(np.float64)
    rr = r.astype(np.float64)
    g = np.array([rr[..., c][ok].mean() / max(mw[..., c][ok].mean(), 1e-3) for c in range(3)])
    return np.clip(g, 1 / MAX_GAIN, MAX_GAIN), float(ok.mean())


def plan(a_seam, b_frames, fade=30):
    """색 보정 계획을 세운다.

    a_seam  : 앞 영상의 이음매 프레임 A[i]
    b_frames: 뒤 영상 프레임들. b_frames[0] 이 A[i] 와 같은 순간인 B[j] 이다.
    fade    : 보정을 푸는 데 걸리는 프레임 수

    돌려주는 값: gains[k] = b_frames[k] 에 곱할 채널별 비율 (k >= fade 는 1).
    """
    n = min(fade, len(b_frames) - 1)
    seam_gain, _ = gain_between(a_seam, b_frames[0])        # B[j] -> A[i] 수준
    # 뒤 영상 자체의 색 흐름: drift[k] = B[j+k] 에 곱하면 B[j] 수준이 되는 비율
    drift = {0: np.ones(3)}
    keys = list(range(0, n, STEP)) + [n]
    for prev, cur in zip(keys[:-1], keys[1:]):
        g, _ = gain_between(b_frames[prev], b_frames[cur])
        drift[cur] = drift[prev] * g
    ks = np.array(sorted(drift))
    dr = np.stack([np.interp(np.arange(n + 1), ks, np.log([drift[k][c] for k in ks]))
                   for c in range(3)], axis=1)                # (n+1, 3) 로그 값
    log_o = np.log(seam_gain)
    gains = np.ones((len(b_frames), 3))
    for k in range(n + 1):
        e = smoothstep(k / n) if n else 1.0
        # 목표: 이음매에서는 앞 영상 수준, fade 가 끝나면 뒤 영상 본래 수준
        target = -(log_o + dr[n]) * e
        gains[k] = np.exp(target + log_o + dr[k])
    return gains, seam_gain


def apply(frame, gain):
    if np.allclose(gain, 1.0, atol=1e-4):
        return frame
    return np.clip(frame.astype(np.float32) * gain.astype(np.float32), 0, 255).astype(np.uint8)

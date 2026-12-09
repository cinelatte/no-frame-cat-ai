"""이음매의 질감 맞추기와 넘기는 방식(모핑 / 디졸브) 고르기.

선명도 맞춤
    이음매 앞뒤 프레임의 세부 질감 강도(밝기의 고주파 성분 크기)를 재서, 뒤 영상을 앞 영상에 맞게
    살짝 선명하게(언샤프 마스크) 하거나 부드럽게 한다. 이음매에서 다 맞추고 SHARP_FADE 초에 걸쳐
    뒤 영상 원래 선명도로 서서히 돌아간다.

모핑 / 디졸브
    색·위치를 맞춘 뒤에도 남는 모양 차이(같은 점이 옮겨진 거리 중 넓은 영역이 함께 움직이는 부분 —
    노이즈·질감 차이로 생기는 자잘한 흔들림은 뺌)를 재서, 모양이 어긋나 있으면 모핑(디졸브로 겹치면
    두 겹으로 보임), 모양은 맞고 질감만 다르면 디졸브를 추천한다. 디졸브 길이는 이음매 앞뒤의 움직임으로 정한다
    (움직이면 4프레임, 거의 멈춰 있으면 6프레임 — 움직이는 화면을 길게 겹치면 두 겹으로 보이기 때문).
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm

SIGMA = 1.2            # 세부 질감을 가르는 흐림 정도 (1080p 기준)
SHARP_FADE = 2.0       # 원래 선명도로 돌아가는 시간(초)
MIN_DIFF = 0.06        # 선명도 차이가 6% 안쪽이면 손대지 않음
MAX_SHARPEN = 1.0      # 언샤프 강도 상한
MAX_SOFTEN = 0.6       # 부드럽게 하는 강도 상한
GHOST_PX = 4.0         # 같은 순간의 앞·뒤 영상 모양 차이(화면 폭 1920 기준 픽셀)가 이보다 크면 모핑 추천
                       # — 디졸브는 두 영상을 반투명하게 겹치므로, 모양이 어긋나 있으면 인물이 두 겹으로 비친다
MOVE_PX = 2.0          # 이음매 앞뒤 움직임이 이보다 크면 디졸브 4프레임, 작으면 6프레임


def _sigma(f):
    return SIGMA * f.shape[1] / 1920.0


def _hf(f):
    """밝기의 고주파 성분 (가장자리 10% 는 뺌)."""
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
    s = _sigma(f)
    d = g - cv2.GaussianBlur(g, (0, 0), s)
    h, w = d.shape
    return d[h // 10: h - h // 10, w // 10: w - w // 10]


def energy(frames):
    return float(np.mean([np.std(_hf(f)) for f in frames]))


def sharp_amount(a_frames, b_frames):
    """뒤 영상에 줄 선명도 보정량. 양수: 선명하게(언샤프 강도), 음수: 부드럽게, 0: 그대로."""
    ea, eb = energy(a_frames), energy(b_frames)
    if eb <= 1e-6:
        return 0.0, ea, eb
    r = ea / eb
    if abs(r - 1) < MIN_DIFF:
        return 0.0, ea, eb
    amt = min(r - 1, MAX_SHARPEN) if r > 1 else -min(1 - r, MAX_SOFTEN)
    return float(amt), ea, eb


def apply_sharp(frame, amt):
    """amt > 0 이면 언샤프, < 0 이면 고주파를 그만큼 줄인다."""
    if abs(amt) < 1e-3:
        return frame
    f = frame.astype(np.float32)
    blur = cv2.GaussianBlur(f, (0, 0), _sigma(frame))
    return np.clip(f + amt * (f - blur), 0, 255).astype(np.uint8)


def fade_weight(k, fps):
    """이음매 뒤 k 번째 프레임에서 보정을 얼마나 남길지 (이음매·보간 구간 1 -> SHARP_FADE 초 뒤 0)."""
    if k <= 1:
        return 1.0
    n = max(1.0, SHARP_FADE * float(fps))
    x = min(1.0, (k - 1) / n)
    return 1.0 - x * x * (3 - 2 * x)


def _small(f):
    return gray_norm(cv2.resize(f, (480, 270), interpolation=cv2.INTER_AREA))


def _coherent(fa, fb):
    """두 프레임 사이 이동 중 넓은 영역이 함께 움직이는 부분의 크기 (화면 폭 1920 기준 픽셀, 90% 지점)."""
    F = flow(_small(fa), _small(fb)) * (1920.0 / 480)
    Fs = np.dstack([cv2.GaussianBlur(F[..., i], (0, 0), 12) for i in range(2)])
    m = np.linalg.norm(Fs, axis=2)
    h, w = m.shape
    return float(np.percentile(m[h // 10: h - h // 10, w // 10: w - w // 10], 90))


def shape_diff(fa, fb):
    """색·위치를 맞춘 두 프레임 사이에 남는 모양 차이."""
    return _coherent(fa, fb)


def motion_px(f0, f1):
    """평소 프레임 사이 움직임."""
    return _coherent(f0, f1)


def recommend(ghost_px):
    """ghost_px: 색·위치를 맞춘 뒤 같은 순간의 앞 영상 프레임과 뒤 영상 프레임 사이에 남는 모양 차이."""
    return "morph" if ghost_px > GHOST_PX else "dissolve"


def dissolve_len(move_px):
    return 4 if move_px > MOVE_PX else 6

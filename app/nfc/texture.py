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

from . import par
from .flowutil import flow, gray_norm

SIGMA = 1.2            # 세부 질감을 가르는 흐림 정도 (1080p 기준)
SHARP_FADE = 1.5       # 원래 선명도·밝기로 돌아가는 시간(초) — 손으로 한 장면 10 컷1→2-1과 같게 (중간본 36, 전 2.0)
SEAM_SIGMA = 1.6       # 컷 연결 선명도 맞춤 언샤프의 흐림 크기 (1080p 기준) — 1.2는 가는 결만 세게 살려 얼굴이 거칠었다
MIN_DIFF = 0.06        # 선명도 차이가 6% 안쪽이면 손대지 않음
MAX_SHARPEN = 2.0      # 언샤프 강도 상한 (손 작업과 같은 범위)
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


def focus_mask(frame):
    """선명도를 잴 곳 (원래 크기 참/거짓): 초점이 가장 잘 맞은 곳(잔결 상위 15%, 가장자리 10% 뺌) — 대개 인물(얼굴·모자·옷).
    화면 전체로 재면 넓은 배경에 묻혀, 인물만 흐려진 컷(장면 10 컷1 → 2-1: 얼굴 잔결 22 → 6)을 '차이 없음'으로 본다.
    (피부색으로 얼굴을 찾으면 갈색 옷도 피부로 잡혀 쓰지 않는다)"""
    H, W = frame.shape[:2]
    s = cv2.resize(frame, (480, 270), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY).astype(np.float32)
    d = cv2.GaussianBlur(np.abs(g - cv2.GaussianBlur(g, (0, 0), 1.0)), (0, 0), 6)
    m = (d >= np.percentile(d, 85)).astype(np.uint8)
    m[:27], m[-27:], m[:, :48], m[:, -48:] = 0, 0, 0, 0
    return cv2.resize(m, (W, H), interpolation=cv2.INTER_NEAREST) > 0


def _hf_all(f):
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return g - cv2.GaussianBlur(g, (0, 0), _sigma(f))


def region_energy(frames, mask):
    vals = [float(np.std(_hf_all(f)[mask])) for f in frames]
    return float(np.mean(vals)) if vals else 0.0


def lap_var(frame, mask):
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(g, cv2.CV_64F)[mask].var())


def sharp_amount(a_frames, b_frames, weights=None):
    """뒤 영상에 줄 선명도 보정량. 양수: 선명하게(언샤프 강도), 음수: 부드럽게, 0: 그대로.
    잴 곳은 앞 영상의 초점 맞은 곳(focus_mask), 잔결은 라플라시안 분산, 강도는 SEAM_SIGMA 언샤프를 0.1씩 걸어 보며 고른다.
    뒤 영상은 여러 장(b_frames, 각 장에 실제로 걸릴 비율 weights)을 재서, 어느 장도 앞 영상을 넘지 않는 강도를 고른다
    (장마다 앞 영상과 가장 같아지는 강도 중 0에 가장 가까운 값 — 중간본 38)."""
    fa = a_frames[-1]
    mask = focus_mask(fa)
    if int(mask.sum()) < 2000:
        mask = np.ones(fa.shape[:2], bool)
    ea = lap_var(fa, mask)
    weights = list(weights) if weights else [1.0] * len(b_frames)
    ebs = [lap_var(f, mask) for f in b_frames]
    eb = ebs[0] if ebs else 0.0
    if eb <= 1e-6:
        return 0.0, ea, eb
    r = ea / eb
    if abs(r - 1) < MIN_DIFF:
        return 0.0, ea, eb
    sign = 1 if r > 1 else -1
    steps = np.arange(0.1, (MAX_SHARPEN if sign > 0 else MAX_SOFTEN) + 1e-6, 0.1) * sign
    picks = []
    for f, w, e0 in zip(b_frames, weights, ebs):
        if (e0 - ea) * sign >= 0:          # 이 장은 이미 앞 영상만큼(또는 넘게) — 더하면 넘친다
            picks.append(0.0)
            continue
        best = (abs(e0 - ea), 0.0)
        x = f.astype(np.float32)                                  # 흐린 화면은 강도와 상관없으니 한 번만 만든다 (전에는 강도마다)
        d = x - cv2.GaussianBlur(x, (0, 0), SEAM_SIGMA * f.shape[1] / 1920.0)
        es = par.run(lambda amt: lap_var(np.clip(x + float(amt) * max(w, 1e-3) * d, 0, 255).astype(np.uint8)
                                         if abs(float(amt) * max(w, 1e-3)) >= 1e-3 else f, mask), steps)
        for amt, e in zip(steps, es):
            if abs(e - ea) < best[0]:
                best = (abs(e - ea), float(amt))
        picks.append(best[1])
    amt = min(picks, key=abs) if picks else 0.0
    return round(amt, 2), ea, eb


def apply_sharp(frame, amt, sigma=None):
    """amt > 0 이면 언샤프, < 0 이면 고주파를 그만큼 줄인다. sigma: 1080p 기준 흐림 크기 (없으면 SIGMA)."""
    if abs(amt) < 1e-3:
        return frame
    f = frame.astype(np.float32)
    s = (sigma if sigma else SIGMA) * frame.shape[1] / 1920.0
    blur = cv2.GaussianBlur(f, (0, 0), s)
    out = np.empty_like(frame)

    def band(y):
        out[y] = np.clip(f[y] + amt * (f[y] - blur[y]), 0, 255).astype(np.uint8)
    par.rows(band, frame.shape[0])
    return out


L_MIN, L_MAX = 0.25, 6.0      # 인물 밝기 차이(8비트 L)가 이 안일 때만 맞춤 — 작은 차이도 맞춤 (손 작업처럼, 중간본 36) (색감 맞춤 뒤 남은 차이 — 크면 다른 것을 재고 있는 것)


def shift_l(frame, dl):
    """밝기(Lab L)만 dl 만큼 (8비트 단위) 옮긴다."""
    if abs(dl) < 0.05:
        return frame
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    L = lab[..., 0].astype(np.float32) + float(dl)
    lab[..., 0] = np.clip(L + 0.5, 0, 255).astype(np.uint8)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def focus_l_shift(fa, fb):
    """앞 영상 fa 와 (색·위치를 맞춘) 뒤 영상 fb 의 인물(초점 맞은 곳) 밝기 차이 → 뒤 영상에 더할 L. 작거나 너무 크면 0."""
    m = focus_mask(fa)
    if int(m.sum()) < 2000:
        return 0.0
    la = float(cv2.cvtColor(fa, cv2.COLOR_BGR2LAB)[..., 0][m].mean())
    lb = float(cv2.cvtColor(fb, cv2.COLOR_BGR2LAB)[..., 0][m].mean())
    d = la - lb
    return round(d, 2) if L_MIN <= abs(d) <= L_MAX else 0.0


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

"""겹치기에서 카메라 따라가기 · 질감(선명도) 맞추기 (중간본 33).

이어 생성한 두 영상의 이음매에서 한쪽은 카메라가 움직이고(예: 위로 올라가며 멀어짐) 다른 쪽은 멈춰 있으면,
겹치는 동안 크기가 다른 두 화면이 포개져 물체가 두 겹으로 보인다. 그래서 멈춘 쪽을 움직이는 쪽의
카메라 움직임에 맞춰 같이 움직여 겹친다 (움직이는 쪽이 끝나는/시작하는 자리에서는 원래 모습 그대로).

또 두 영상의 선명도가 크게 다르면(한쪽이 흐리게 생성됨) 겹치는 동안 또렷한 쪽을 흐린 쪽만큼 서서히 흐리게 한다.
"""
import cv2
import numpy as np

W = 640                 # 계산용 너비
MIN_INLIERS = 40        # 같은 장면으로 볼 점 수
CAM_GAIN = 0.6          # 카메라 움직임으로 맞추면 차이가 이 비율 아래로 줄어야 '카메라 움직임'
MIN_MOVE = 0.004        # 이 정도(화면 대비)도 안 움직이면 따라갈 필요 없음
SOFT_RATIO = 1.6        # 선명도가 이 배 넘게 다르면 맞춘다
_orb = None


def _g(f):
    h, w = f.shape[:2]
    s = W / w
    return cv2.cvtColor(cv2.resize(f, (W, max(2, round(h * s))), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), s


def transform(ref, f):
    """ref 화면의 자리 → f 화면의 자리 (같은 크기·돌기·이동, 원래 크기 픽셀). 못 찾으면 None."""
    global _orb
    if _orb is None:
        _orb = cv2.ORB_create(3000)
    (gr, s), (gf, _) = _g(ref), _g(f)
    kr, dr = _orb.detectAndCompute(gr, None)
    kf, df = _orb.detectAndCompute(gf, None)
    if dr is None or df is None or len(kr) < MIN_INLIERS or len(kf) < MIN_INLIERS:
        return None
    m = sorted(cv2.BFMatcher(cv2.NORM_HAMMING, True).match(dr, df), key=lambda x: x.distance)[:800]
    if len(m) < MIN_INLIERS:
        return None
    M, inl = cv2.estimateAffinePartial2D(np.float32([kr[x.queryIdx].pt for x in m]), np.float32([kf[x.trainIdx].pt for x in m]),
                                         ransacReprojThreshold=2.5)
    if M is None or inl is None or int(inl.sum()) < MIN_INLIERS:
        return None
    M = M.astype(np.float64)
    M[:, 2] /= s
    return M


def _diff(a, b):
    return float(np.abs(cv2.GaussianBlur(a, (0, 0), 1.5).astype(np.float32) - cv2.GaussianBlur(b, (0, 0), 1.5).astype(np.float32)).mean())


def is_camera(ref, f):
    """ref → f 가 화면 전체가 함께 움직인 카메라 움직임인지 (그렇다면 변환, 아니면 None)."""
    M = transform(ref, f)
    if M is None:
        return None
    h, w = f.shape[:2]
    move = max(abs(np.hypot(M[0, 0], M[1, 0]) - 1), abs(M[0, 2]) / w, abs(M[1, 2]) / h)
    if move < MIN_MOVE:
        return None
    gr, s = _g(ref)
    gf, _ = _g(f)
    Ms = M.copy()
    Ms[:, 2] *= s
    wr = cv2.warpAffine(gr, Ms.astype(np.float32), (gr.shape[1], gr.shape[0]), borderMode=cv2.BORDER_REPLICATE)
    if _diff(wr, gf) > CAM_GAIN * _diff(gr, gf):
        return None
    return M


def warp(frame, M):
    h, w = frame.shape[:2]
    f = frame.copy()                 # 생성 영상 맨 가장자리 한두 줄은 어두운 경우가 많다 — 옮기면 화면 안에 선으로 보여 안쪽 줄로 덮음
    f[:2], f[-2:] = frame[2], frame[-3]
    f[:, :2], f[:, -2:] = f[:, 2:3], f[:, -3:-2]
    return cv2.warpAffine(f, M.astype(np.float32), (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)


def sharpness(f):
    g, _ = _g(f)
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def soft_sigma(sharp_frame, soft_frame):
    """또렷한 화면을 흐린 화면만큼 흐리게 할 가우스 크기 (원래 크기 기준). 차이가 작으면 0."""
    (ga, s), (gb, _) = _g(sharp_frame), _g(soft_frame)
    lap = lambda g: float(cv2.Laplacian(g, cv2.CV_64F).var())      # noqa: E731
    va, vb = lap(ga), lap(gb)
    if vb <= 0 or va < SOFT_RATIO * vb:
        return 0.0
    best = (abs(va - vb), 0.0)
    for sig in np.arange(0.3, 3.01, 0.1):                       # 원래 크기 sig = 줄인 화면 sig * s
        v = lap(cv2.GaussianBlur(ga, (0, 0), float(sig) * s))
        if abs(v - vb) < best[0]:
            best = (abs(v - vb), float(sig))
    return round(best[1], 2)


PREP_RATIO = 1.15       # 따라가기 겹치기: 선명도가 이만큼 넘게 다르면 넘어가기 전에 맞춤 (손 작업 장면 10: 약 1.5배)


def match_sigma(sharp_frame, soft_frame):
    """또렷한 화면을 흐린 화면만큼 흐리게 할 가우스 크기 — 원래 크기에서 라플라시안 분산을 0.1씩 견줘 (손 작업과 같게).
    차이가 PREP_RATIO 안쪽이면 0."""
    ga = cv2.cvtColor(sharp_frame, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(soft_frame, cv2.COLOR_BGR2GRAY)
    lap = lambda g: float(cv2.Laplacian(g, cv2.CV_64F).var())      # noqa: E731
    va, vb = lap(ga), lap(gb)
    if vb <= 0 or va < PREP_RATIO * vb:
        return 0.0
    best = (abs(va - vb), 0.0)
    for sig in np.arange(0.1, 3.01, 0.1):
        v = lap(cv2.GaussianBlur(ga, (0, 0), float(sig)))
        if abs(v - vb) < best[0]:
            best = (abs(v - vb), float(sig))
    return round(best[1], 2)


def blur(frame, sigma):
    return cv2.GaussianBlur(frame, (0, 0), sigma) if sigma > 0.05 else frame

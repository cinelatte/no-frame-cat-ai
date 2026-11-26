"""위치 맞춤 (화면 밀기 + 살짝 확대).

이음매에서 뒤 영상 B[j] 를 앞 영상 A[i] 위치에 맞추는 변환(크기 s, 이동 tx, ty)을 구하고,
그 변환을 서서히 풀어 원래 화면으로 돌아오게 한다.
화면을 옮기면 가장자리에 빈 곳이 생기므로, 빈 곳이 보이지 않을 만큼만 확대한다.
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm, grid, smoothstep

SIZE = (960, 540)   # 위치 분석용 축소 크기
MAX_SHIFT = 0.06    # 이동 한도 (화면 너비 대비). 넘으면 한도까지만 맞춘다
MAX_SCALE = 0.06    # 크기 변화 한도
MAX_ZOOM = 1.05     # 빈 곳을 가리기 위한 확대 한도. 넘으면 한도 안에서만 맞춘다


def _weights(h, w):
    """화면 가운데(주요 인물이 있는 곳)를 더 중요하게 본다."""
    gx, gy = grid(h, w)
    c = np.exp(-(((gx - w / 2) / (w * 0.25)) ** 2 + ((gy - h * 0.55) / (h * 0.30)) ** 2))
    return (0.2 + c).astype(np.float64)


def estimate(a_seam, b_seam):
    """B[j] 의 점 p 를 A[i] 의 위치 s*p + t 로 옮기는 변환을 구한다 (원본 해상도 기준).

    돌려주는 값: (s, tx, ty), 맞춘 뒤에도 남는 어긋남(픽셀, 원본 해상도 기준)
    """
    H, W = a_seam.shape[:2]
    a = gray_norm(cv2.resize(a_seam, SIZE, interpolation=cv2.INTER_AREA))
    b = gray_norm(cv2.resize(b_seam, SIZE, interpolation=cv2.INTER_AREA))
    fl = flow(a, b)
    h, w = fl.shape[:2]
    gx, gy = grid(h, w)
    xa, ya = gx.ravel().astype(np.float64), gy.ravel().astype(np.float64)
    xb, yb = xa + fl[..., 0].ravel(), ya + fl[..., 1].ravel()
    base = _weights(h, w).ravel()
    wt = base.copy()
    for _ in range(8):  # 튀는 점의 영향을 줄이며 되풀이해서 맞춘다
        sw = wt.sum()
        mxb, myb = (wt * xb).sum() / sw, (wt * yb).sum() / sw
        mxa, mya = (wt * xa).sum() / sw, (wt * ya).sum() / sw
        num = (wt * ((xb - mxb) * (xa - mxa) + (yb - myb) * (ya - mya))).sum()
        den = (wt * ((xb - mxb) ** 2 + (yb - myb) ** 2)).sum()
        s = num / den
        tx, ty = mxa - s * mxb, mya - s * myb
        r = np.hypot(s * xb + tx - xa, s * yb + ty - ya)
        k = max(1.0, np.median(r) * 2.0)
        wt = base * np.where(r < k, 1.0, k / r)
    resid = float((base * r).sum() / base.sum()) * W / w
    s, tx, ty = float(s), float(tx) * W / w, float(ty) * H / h
    # 한도 적용 (화면 중심 기준의 이동량으로 따진다)
    cx, cy = W / 2, H / 2
    dx, dy = s * cx + tx - cx, s * cy + ty - cy
    s = float(np.clip(s, 1 - MAX_SCALE, 1 + MAX_SCALE))
    lim = MAX_SHIFT * W
    m = np.hypot(dx, dy)
    if m > lim:
        dx, dy = dx * lim / m, dy * lim / m
    return (s, dx + cx - s * cx, dy + cy - s * cy), resid


def _cover_zoom(s, tx, ty, W, H):
    """변환 뒤 화면 가장자리에 빈 곳이 보이지 않게 하는 최소 확대 배율 (화면 중심 기준)."""
    cx, cy = W / 2, H / 2
    z = 1.0
    for lo, hi, c in ((tx, s * W + tx, cx), (ty, s * H + ty, cy)):
        if lo > 0:
            z = max(z, c / max(c - lo, 1e-6))
        if hi < 2 * c:
            z = max(z, c / max(hi - c, 1e-6))
    return z


def matrix(T, amount, W, H):
    """변환 T 를 amount(1=전부 적용, 0=적용 안 함) 만큼 적용하는 2x3 행렬과 확대 배율."""
    s, tx, ty = T
    cx, cy = W / 2, H / 2
    # 화면 중심 기준의 (크기, 이동) 으로 바꿔서 줄인다
    dx, dy = s * cx + tx - cx, s * cy + ty - cy
    s2 = float(np.exp(np.log(s) * amount))
    dx2, dy2 = dx * amount, dy * amount
    tx2, ty2 = dx2 + cx - s2 * cx, dy2 + cy - s2 * cy
    z = _cover_zoom(s2, tx2, ty2, W, H)
    # 확대는 화면 중심 기준: p' = z*(s2*p + t2 - c) + c
    M = np.array([[z * s2, 0, z * (tx2 - cx) + cx],
                  [0, z * s2, z * (ty2 - cy) + cy]], np.float64)
    return M, z


def apply(frame, T, amount):
    if amount <= 1e-4:
        return frame, 1.0
    H, W = frame.shape[:2]
    M, z = matrix(T, amount, W, H)
    out = cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    return out, z


def amounts(n_frames, fade=30):
    """프레임별 적용량. 이음매(k=0)에서 1, fade 프레임 뒤에 0."""
    k = np.arange(n_frames)
    return 1.0 - smoothstep(k / max(fade, 1))


def limit(T, W, H, max_zoom=MAX_ZOOM):
    """확대가 한도를 넘지 않도록, 변환을 얼마만큼(0~1) 적용할지 정한다."""
    if matrix(T, 1.0, W, H)[1] <= max_zoom:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(20):
        mid = (lo + hi) / 2
        if matrix(T, mid, W, H)[1] <= max_zoom:
            lo = mid
        else:
            hi = mid
    return lo

"""이음매의 종류 알아보기.

1. 하드컷: 두 영상이 서로 다른 숏이라 이어지는 장면이 아님 (예: 정면 클로즈업 -> 마이크 앞 미디엄 숏).
   후보 점수가 나쁘고(어긋남 큼), 두 화면에서 같은 물체를 비슷한 자리·크기로 거의 찾을 수 없으면 하드컷으로 본다.
2. 멈춘 구간: 앞 영상 끝과 뒤 영상 앞에서 인물과 카메라가 거의 움직이지 않는 길이.
   두 영상 모두 멈춘 구간이 있으면, 그 구간끼리 겹쳐서 긴 보간으로 이을 수 있다.
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm

STILL_PX = 1.8          # 프레임 사이 움직임(화면 폭 1920 기준 픽셀, 90% 지점)이 이보다 작으면 멈춘 것으로 봄
SIZE = (320, 180)
HARD_INLIERS = 40       # 같은 물체로 확인된 점이 이보다 적으면 다른 숏으로 봄
SCALE_OK = (0.85, 1.18)
MOVE_OK = 0.08          # 화면 가운데가 폭의 8% 넘게 옮겨지면 다른 숏으로 봄


def _g(f):
    return gray_norm(cv2.resize(f, SIZE, interpolation=cv2.INTER_AREA))


def motion(get, idx):
    """idx 의 연속한 프레임 사이 움직임 목록 (len(idx)-1 개)."""
    out, prev = [], None
    for i in idx:
        g = _g(get(i))
        if prev is not None:
            m = np.linalg.norm(flow(prev, g), axis=2) * (1920.0 / SIZE[0])
            out.append(float(np.percentile(m, 90)))
        prev = g
    return out


def still_tail(src, max_frames):
    """영상 끝에서부터 멈춰 있는 프레임 수."""
    lo = max(0, src.n - max_frames - 1)
    m = motion(src.get, range(lo, src.n))
    k = 0
    for v in reversed(m):
        if v >= STILL_PX:
            break
        k += 1
    return min(k + 1, src.n) if m else 1


def still_head(src, max_frames):
    """영상 처음부터 멈춰 있는 프레임 수."""
    m = motion(src.get, range(0, min(src.n, max_frames + 1)))
    k = 0
    for v in m:
        if v >= STILL_PX:
            break
        k += 1
    return k + 1


def _small(f):
    return cv2.resize(f, (640, max(2, round(f.shape[0] * 640 / f.shape[1]))), interpolation=cv2.INTER_AREA)


def _geometry(a, b, sift, bf):
    """두 화면의 같은 물체 점 수와 (확대율, 가운데 이동 비율)."""
    ka, da = sift.detectAndCompute(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), None)
    kb, db = sift.detectAndCompute(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), None)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return 0, None
    m = [x[0] for x in bf.knnMatch(da, db, k=2) if len(x) == 2 and x[0].distance < 0.75 * x[1].distance]
    if len(m) < 8:
        return len(m), None
    pa = np.float32([ka[x.queryIdx].pt for x in m])
    pb = np.float32([kb[x.trainIdx].pt for x in m])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4)
    if M is None:
        return 0, None
    s = float(np.hypot(M[0, 0], M[1, 0]))
    h, w = a.shape[:2]
    c = np.array([w / 2, h / 2])
    moved = M[:, :2] @ c + M[:, 2] - c
    return int(inl.sum()), (s, float(np.hypot(*moved)) / w)


def is_hardcut(A, B, best):
    """하드컷인지와 근거. best 는 점수가 가장 좋은 후보."""
    sift = cv2.SIFT_create(2000)
    bf = cv2.BFMatcher(cv2.NORM_L2)
    pairs = [(A.last, 0), (best["a"], best["b"] + 1)]
    good, detail = 0, []
    for ia, ib in pairs:
        n, g = _geometry(_small(A.get(ia)), _small(B.get(min(B.last, max(0, ib)))), sift, bf)
        ok = g is not None and n >= HARD_INLIERS and SCALE_OK[0] <= g[0] <= SCALE_OK[1] and g[1] <= MOVE_OK
        detail.append({"a": int(ia), "b": int(ib), "points": n,
                       "scale": None if g is None else round(g[0], 3), "move": None if g is None else round(g[1], 3)})
        good += ok
    return good == 0, detail

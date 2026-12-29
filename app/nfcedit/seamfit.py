"""이음매 고정 보정과 이어진 시점 찾기 (중간본 17).

- 고정 보정: 뒤 영상 전체에 같은 크기(가로·세로 따로)·위치 보정을 한 번 건다. 클립 내내 같으므로 움직임으로 보이지 않고,
  서서히 풀어 주는 방식처럼 물컹하지 않다. 값은 화면 크기에 대한 비율로 저장해 원본·사본 어느 크기에도 같게 쓴다.
- 이어진 시점: 뒤 영상의 자를 자리 프레임이 앞 영상의 몇 번 프레임과 같은 순간인지 찾는다.
  앞 끝보다 이른 순간이면 컷 뒤에 동작이 되감기고, 늦은 순간이면 건너뛴다.
"""
import cv2
import numpy as np

from nfc.flowutil import clean_edge, keep_edge

W_SMALL = 480            # 계산용 축소 너비
MAX_SCALE = 0.04         # 크기 보정 한도 (가로·세로 각각)
MAX_ANISO = 0.025        # 가로·세로 크기 차이 한도 (넘으면 화면이 눌려 보일 수 있어 고정 보정을 하지 않음)
MAX_SHIFT = 0.03         # 위치 보정 한도 (화면 대비)
MAX_TILT = 0.015         # 기울기·비틀림 한도 (넘으면 크기·위치만)
MAX_ZOOM = 1.05          # 가장자리 빈 곳을 가리는 확대 한도
EDGE_OK = 0.004          # 이만큼(화면 대비)까지의 가장자리 빈 곳은 확대 없이 가장자리 픽셀로 채움
BAR = 24                 # 검은 띠(레터박스·필러박스): 이 밝기 아래인 줄이 두 화면 모두에서
BAR_MIN = 0.02           # 한쪽 띠가 화면의 이 비율 이상이고 위아래(양옆) 모두 있을 때만
SAME = 1.15              # 남는 차이가 가장 작은 곳의 이 배 안이면 '같은 만큼 맞음'
REPEAT_MIN = 3           # 이 장수 이상 되감기거나 건너뛰면 '반복/건너뜀'


def _small(frame):
    h, w = frame.shape[:2]
    s = W_SMALL / w
    g = cv2.cvtColor(cv2.resize(frame, (W_SMALL, int(round(h * s))), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    return g.astype(np.float32), s


def _crop(g):
    h, w = g.shape
    return g[int(h * .08):int(h * .92), int(w * .08):int(w * .92)]


def _diff(a, b):
    return float(np.abs(_crop(cv2.GaussianBlur(a, (0, 0), 2)) - _crop(cv2.GaussianBlur(b, (0, 0), 2))).mean())


def to_px(m, W, H):
    """비율 기준 2x3 → 픽셀 기준 2x3 (뒤 영상 좌표 → 앞 영상 좌표)."""
    M = np.vstack([np.asarray(m, np.float64).reshape(2, 3), [0, 0, 1]])
    S = np.diag([W, H, 1.0])
    return (S @ M @ np.linalg.inv(S))[:2]


def bars_of(ga, gb):
    """두 회색 화면 모두에서 늘 검은 위·아래·왼쪽·오른쪽 띠 → (t, b, l, r) 화면 비율, 없으면 None."""
    mx = np.maximum(ga, gb)
    h, w = mx.shape
    rows, cols = mx.max(axis=1) < BAR, mx.max(axis=0) < BAR

    def run(v):
        n = 0
        for x in v:
            if not x:
                break
            n += 1
        return n
    t, b, l, r = run(rows), run(rows[::-1]), run(cols), run(cols[::-1])
    t, b = (t, b) if min(t, b) >= BAR_MIN * h and h - t - b >= h // 2 else (0, 0)
    l, r = (l, r) if min(l, r) >= BAR_MIN * w and w - l - r >= w // 2 else (0, 0)
    if not (t or l):
        return None
    return [round(t / h, 4), round(b / h, 4), round(l / w, 4), round(r / w, 4)]


def _bar_px(bars, H, W):
    t, b, l, r = bars
    return int(round(t * H)), H - int(round(b * H)), int(round(l * W)), W - int(round(r * W))


EASE_SEC = 1.5           # 컷 순간에 맞춘 틀을 이만큼에 걸쳐 뒤 영상 원래 틀로 서서히 (중간본 36: 손으로 한 장면 10 컷1→2-1)


def weight(fit, n):
    """소재 n 번 프레임에 걸 보정 비율 — 컷 자리(at)까지 1, 그 뒤 ease 장에 걸쳐 0 (at 이 없는 예전 보정은 늘 1)."""
    at = (fit or {}).get("at")
    if at is None:
        return 1.0
    if n <= at:
        return 1.0
    x = min(1.0, (n - at) / max(1.0, float(fit.get("ease") or 1)))
    return 1.0 - x * x * (3 - 2 * x)


def eased(fit, at, fps):
    """고정 보정에 서서히 풀기를 붙인다 (컷 자리 소재 번호 at)."""
    if not fit:
        return fit
    return dict(fit, at=int(at), ease=int(round(EASE_SEC * fps)))


def apply(frame, m, bars=None, w=1.0):
    """보정을 건다 (w: 비율, 1 = 다 걸기, 0 = 원래 틀). bars가 있으면 검은 띠는 그대로 두고 그 안의 화면에만."""
    if w < 0.002:
        return frame
    if w < 0.999:
        m = [(1 - w) * i + w * float(x) for i, x in zip((1, 0, 0, 0, 1, 0), m)]
    H, W = frame.shape[:2]
    if bars:
        y0, y1, x0, x1 = _bar_px(bars, H, W)
        if y1 - y0 > 8 and x1 - x0 > 8:
            out = frame.copy()
            c = clean_edge(frame[y0:y1, x0:x1])
            out[y0:y1, x0:x1] = cv2.warpAffine(c, to_px(m, x1 - x0, y1 - y0).astype(np.float32), (x1 - x0, y1 - y0),
                                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            return out
    out = cv2.warpAffine(clean_edge(frame), to_px(m, W, H).astype(np.float32), (W, H), flags=cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_REPLICATE)
    return keep_edge(out, frame, out, min(1.0, w))           # 원래 틀로 돌아가며 맨 가장자리 줄도 서서히 원래대로


def _cover(M3, W, H):
    """가장자리 빈 곳이 EDGE_OK를 넘지 않게 하는 최소 확대(화면 중심 기준) → (확대 반영한 3x3, 확대 배율)."""
    tol = EDGE_OK
    corners = np.array([[0, 0, 1], [W, 0, 1], [0, H, 1], [W, H, 1]], np.float64).T
    C = np.array([[1, 0, W / 2], [0, 1, H / 2], [0, 0, 1]])

    def ok(z):
        Z = C @ np.diag([z, z, 1]) @ np.linalg.inv(C)
        src = np.linalg.inv(Z @ M3) @ corners
        x, y = src[0], src[1]
        return (x.min() >= -tol * W and x.max() <= W * (1 + tol) and y.min() >= -tol * H and y.max() <= H * (1 + tol))
    if ok(1.0):
        return M3, 1.0
    lo, hi = 1.0, MAX_ZOOM
    if not ok(hi):
        return None, None
    for _ in range(24):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if ok(mid) else (mid, hi)
    Z = C @ np.diag([hi, hi, 1]) @ np.linalg.inv(C)
    return Z @ M3, hi


def estimate(fa, fb, iters=200):
    """앞 영상 프레임 fa와 뒤 영상 프레임 fb(같은 순간)를 맞추는 고정 보정 → dict 또는 None(보정이 도움 안 됨).

    dict: m(비율 기준 2x3), sx, sy(크기), dx, dy(화면 대비 이동), zoom, before, after(맞추기 전후 차이).
    fa, fb 대신 _small()로 줄인 회색 화면을 줘도 된다 (여러 번 견줄 때)."""
    ga = fa if fa.ndim == 2 else _small(fa)[0]
    gb = fb if fb.ndim == 2 else _small(fb)[0]
    bars = bars_of(ga, gb)               # 검은 띠가 있으면 띠 안의 화면만 맞춘다 (띠가 크기 맞춤을 막지 않게)
    if bars:
        y0, y1, x0, x1 = _bar_px(bars, *ga.shape)
        ga, gb = np.ascontiguousarray(ga[y0:y1, x0:x1]), np.ascontiguousarray(gb[y0:y1, x0:x1])
    h, w = ga.shape
    before = _diff(ga, gb)
    # 1) 크기 하나 + 이동 (넓게 찾기: 화면 전체 위상 상관으로 이동을 먼저)
    (dx0, dy0), _ = cv2.phaseCorrelate(cv2.GaussianBlur(gb, (0, 0), 2), cv2.GaussianBlur(ga, (0, 0), 2))
    best = None
    for M0 in (np.array([[1, 0, dx0], [0, 1, dy0]], np.float32), np.eye(2, 3, dtype=np.float32)):
        for mode in (cv2.MOTION_AFFINE,):
            try:
                Wi = np.linalg.inv(np.vstack([M0, [0, 0, 1]]))[:2].astype(np.float32)   # ECC는 앞 좌표 → 뒤 좌표
                cc, Wi = cv2.findTransformECC(cv2.GaussianBlur(ga, (0, 0), 1.5), cv2.GaussianBlur(gb, (0, 0), 1.5),
                                              Wi, mode, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iters, 1e-6),
                                              None, 1)
            except cv2.error:
                continue
            F = np.linalg.inv(np.vstack([Wi.astype(np.float64), [0, 0, 1]]))       # 뒤 → 앞
            if best is None or cc > best[0]:
                best = (cc, F)
    if best is None:
        return None
    cc, F = best
    sx, sy = float(np.hypot(F[0, 0], F[1, 0])), float(np.hypot(F[0, 1], F[1, 1]))
    tilt = max(abs(F[1, 0]), abs(F[0, 1]))
    if tilt > MAX_TILT:                                     # 기울기·비틀림이 크면 크기·위치만 남긴다
        F = np.array([[F[0, 0], 0, F[0, 2]], [0, F[1, 1], F[1, 2]], [0, 0, 1]])
        sx, sy = abs(F[0, 0]), abs(F[1, 1])
    if abs(sx - 1) > MAX_SCALE or abs(sy - 1) > MAX_SCALE or abs(sx - sy) > MAX_ANISO:
        return None
    cxy = np.array([w / 2, h / 2, 1.0])
    mv = F @ cxy - cxy
    if abs(mv[0]) > MAX_SHIFT * w or abs(mv[1]) > MAX_SHIFT * h:
        return None
    def resid(M):
        return _diff(ga, cv2.warpAffine(gb, M[:2].astype(np.float32), (w, h), flags=cv2.INTER_LINEAR,
                                        borderMode=cv2.BORDER_REPLICATE))
    # 가로·세로 같은 크기(화면이 눌리지 않는 보정)를 먼저: 가로·세로를 따로 맞춰야 확실히 나을 때만 따로
    su = float(np.sqrt(sx * sy))
    Fu = np.array([[su, 0, 0], [0, su, 0], [0, 0, 1.0]])
    Fu[:2, 2] = (F @ cxy)[:2] - su * cxy[:2]
    Fu, zu = _cover(Fu, w, h)
    Fa, za = _cover(F, w, h)
    au = resid(Fu) if Fu is not None else 1e9
    aa = resid(Fa) if Fa is not None else 1e9
    if aa < 0.9 * au:
        F, z, after = Fa, za, aa
    else:
        F, z, after = Fu, zu, au
        sx = sy = su
    if F is None or cc < 0.8 or after > before * 0.85:       # 확실히 나아지지 않으면 건드리지 않는다
        return None
    mv = F @ cxy - cxy
    if max(abs(sx * z - 1), abs(sy * z - 1)) < 0.005 and abs(mv[0]) < 0.003 * w and abs(mv[1]) < 0.003 * h:
        return None                                          # 눈에 안 띌 만큼 작으면 화질만 건드리므로 하지 않는다
    S = np.diag([w, h, 1.0])
    m = (np.linalg.inv(S) @ F @ S)[:2]
    return {"m": [round(float(x), 6) for x in m.ravel()], "sx": round(sx * z, 4), "sy": round(sy * z, 4),
            "dx": round(float(mv[0] / w), 4), "dy": round(float(mv[1] / h), 4), "zoom": round(float(z), 4),
            "cc": round(float(cc), 3), "before": round(before, 2), "after": round(after, 2),
            **({"bars": bars} if bars else {})}


def residual(ga, gb, iters=60):
    """두 화면을 고정 보정으로 맞춘 뒤 남는 차이 (보정이 안 되면 맞추기 전 차이)."""
    f = estimate(ga, gb, iters)
    return (f["after"], f) if f else (_diff(ga, gb), None)


def locate(get_a, a, last_a, fb, back=36, fwd=12, step=4):
    """뒤 영상 프레임 fb(자를 자리)가 앞 영상의 몇 번과 같은 순간인지 — 앞 번호마다 고정 보정으로 맞춰 본 뒤
    남는 차이가 가장 작은 곳 (크기가 다르게 찍혀도 찾도록).

    돌려줌: {"at", "delta": a - at (양수 = 컷 뒤 되감김, 음수 = 건너뜀), "clear", "d", "med"}"""
    gb, _ = _small(fb)
    lo, hi = max(0, a - back), min(last_a, a + fwd)
    memo = {}

    def cost(i):
        if i not in memo:
            memo[i] = residual(_small(get_a(i))[0], gb)[0]
        return memo[i]
    coarse = sorted(set(list(range(lo, hi + 1, step)) + [a, hi]))
    k = min(coarse, key=cost)
    for i in range(max(lo, k - step + 1), min(hi, k + step - 1) + 1):
        cost(i)
    at = min(memo, key=memo.get)
    here, best = memo[a], at
    if (best == lo and lo > 0) or (best == hi and hi < last_a):
        best = a                            # 찾은 범위의 끝에서 나온 것은 믿지 않는다
    if here <= SAME * memo[at] + 0.15:      # 자를 자리도 거의 똑같이 맞으면 되감김·건너뜀이 아니다 (거의 멈춘 장면에서 잡음으로 갈리지 않게, 중간본 57)
        at = a
    ds = np.array([memo[i] for i in coarse])
    med = float(np.median(ds))
    edge = (at == lo and lo > 0) or (at == hi and hi < last_a)
    clear = bool(memo[at] < 0.75 * med and not edge)            # best: 차이가 작아도 가장 잘 맞는 곳 (후보로 더 시험해 본다)
    return {"at": int(at), "delta": int(a - at), "clear": clear, "d": round(memo[at], 2), "med": round(med, 2), "here": round(here, 2), "best": int(best)}


def describe(fit):
    """화면에 보일 짧은 설명."""
    if not fit:
        return ""
    sx, sy = (fit["sx"] - 1) * 100, (fit["sy"] - 1) * 100
    if abs(sx - sy) < 0.3:
        size = f"크기 {sx:+.1f}%"
    else:
        size = f"크기 가로 {sx:+.1f}% · 세로 {sy:+.1f}%"
    mv = (fit["dx"] ** 2 + fit["dy"] ** 2) ** 0.5 * 100
    return size + (f" · 위치 {mv:.1f}%" if mv >= 0.1 else "")

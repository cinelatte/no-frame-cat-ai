"""이어 본 결과 화면이 얼마나 매끄러운지 숫자로 잰다 (낮을수록 매끄러움).

이음매 앞뒤 프레임을 작은 회색 그림으로 받아, 이웃한 프레임 사이마다
  - 툭 튐(pop): 움직임으로 설명되지 않는 변화 — 컷이 튀거나 다른 화면이 끼어든 것
  - 물컹함(wobble): 화면 전체 움직임(이동·확대·회전)으로 설명되지 않는 일그러짐 — 모핑이 모양을 억지로 옮긴 것
  - 움직임 끊김(jerk): 움직임 빠르기·방향이 갑자기 바뀜 — 멈칫하거나 순간 빨라짐
  - 흐려짐(blur): 선명도가 갑자기 떨어짐 — 두 장이 겹쳐 비친 것
  - 밝기 튐(tone): 밝기가 툭 바뀜
을 재고, 같은 영상의 이음매에서 먼 곳(평소 모습)과 견주어 평소보다 튀는 만큼만 벌점으로 더한다.
"""
from __future__ import annotations

import cv2
import numpy as np

from nfc import par

SIZE = (480, 270)
WEIGHTS = {"pop": 1.0, "wobble": 1.0, "jerk": 1.0, "blur": 1.0, "tone": 1.0}


def small(frame, size=SIZE):
    g = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if (g.shape[1], g.shape[0]) != size:
        g = cv2.resize(g, size, interpolation=cv2.INTER_AREA)
    return g


def _flow(a, b):
    return cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 4, 21, 3, 7, 1.5, 0)


def _affine_resid(f):
    """흐름에서 화면 전체 움직임(닮음 변환)을 빼고 남는 일그러짐 크기와 전체 이동 벡터."""
    h, w = f.shape[:2]
    ys, xs = np.mgrid[8:h - 8:8, 8:w - 8:8]
    src = np.stack([xs.ravel(), ys.ravel()], 1).astype(np.float32)
    d = f[ys.ravel(), xs.ravel()]
    dst = src + d
    M, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.LMEDS)
    if M is None:
        return float(np.mean(np.hypot(d[:, 0], d[:, 1]))), np.median(d, 0)
    pred = src @ M[:, :2].T + M[:, 2]
    r = np.hypot(*(dst - pred).T)
    return float(np.mean(r)), np.median(d, 0)


def pair_stats(a, b):
    f = _flow(a, b)
    h, w = a.shape
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    back = cv2.remap(a, gx + f[..., 0], gy + f[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    m = 12
    resid = float(np.mean(np.abs(b[m:-m, m:-m].astype(np.float32) - back[m:-m, m:-m].astype(np.float32))))
    wob, g = _affine_resid(f)
    return {"resid": resid, "wob": wob, "gx": float(g[0]), "gy": float(g[1]),
            "move": float(np.mean(np.hypot(f[..., 0], f[..., 1])))}


def frame_stats(g):
    return {"sharp": float(cv2.Laplacian(g, cv2.CV_32F).var()), "bright": float(g.mean())}


def _base(vals):
    v = np.asarray(vals, np.float64)
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med))) * 1.4826
    return med, max(mad, 1e-6)


def score_v1(frames, z0, z1, base_pad=8):
    """frames: 이음매 앞뒤가 들어 있는 작은 회색 그림들 (타임라인 순서).
    z0..z1: 이음매 처리로 바뀌는 구간(프레임 번호, z1 미포함). 컷만 했으면 z0 == z1 == 컷 자리.
    재는 곳: [z0 - base_pad, z1 + base_pad). 평소 모습: 그 밖의 앞뒤."""
    n = len(frames)
    w0, w1 = max(1, z0 - base_pad), min(n - 1, z1 + base_pad)
    ps = [pair_stats(frames[i - 1], frames[i]) for i in range(1, n)]     # ps[i-1]: i-1 → i
    fs = [frame_stats(g) for g in frames]
    inside = set(range(w0, w1 + 1))
    outside = [i for i in range(1, n) if i not in inside] or list(range(1, n))
    br = {k: _base([ps[i - 1][k] for i in outside]) for k in ("resid", "wob", "move")}
    bs = _base([fs[i]["sharp"] for i in range(n) if i not in inside] or [f["sharp"] for f in fs])
    db = _base([abs(fs[i]["bright"] - fs[i - 1]["bright"]) for i in outside])
    # 움직임 방향·빠르기의 변화 (평소 변화와 견줌)
    acc = [np.hypot(ps[i]["gx"] - ps[i - 1]["gx"], ps[i]["gy"] - ps[i - 1]["gy"]) for i in range(1, len(ps))]
    acc_out = [acc[i - 2] for i in range(2, n) if i not in inside and i - 1 not in inside] or acc
    ba = _base(acc_out)
    mv = max(br["move"][0], 0.5)
    pen = {k: 0.0 for k in WEIGHTS}
    worst = {k: (0.0, -1) for k in WEIGHTS}

    def add(k, i, v):
        if v > 0:
            pen[k] += v
            if v > worst[k][0]:
                worst[k] = (v, i)
    for i in range(w0, w1 + 1):
        p = ps[i - 1]
        add("pop", i, max(0.0, p["resid"] - (br["resid"][0] + 3 * br["resid"][1])) / max(br["resid"][0], 1.0))
        add("wobble", i, max(0.0, p["wob"] - (br["wob"][0] + 3 * br["wob"][1])) / mv)
        add("blur", i, max(0.0, (bs[0] - 3 * bs[1] - fs[i]["sharp"]) / max(bs[0], 1e-6)))
        add("tone", i, max(0.0, abs(fs[i]["bright"] - fs[i - 1]["bright"]) - (db[0] + 3 * db[1])) / 4.0)
        if i >= 2:
            add("jerk", i, max(0.0, acc[i - 2] - (ba[0] + 3 * ba[1])) / mv)
    total = sum(WEIGHTS[k] * pen[k] for k in pen)
    return {"total": round(total, 3), **{k: round(v, 3) for k, v in pen.items()},
            "worst": {k: v[1] for k, v in worst.items() if v[1] >= 0}}


CORE_PRE = 4        # 재는 곳: 처리 구간 시작 4장 앞부터
CORE_POST = 20      # 처리 구간 시작 뒤 20장(+4)까지 — 그 뒤는 속도 맞춤·색감만 이어지는 원래 영상이라 재지 않는다
GHOST_W = 4.0       # 겹쳐 흐려짐 벌점 크기
VALLEY = 6          # 앞뒤 몇 장 안에서 가장 선명한 장과 견줄지


def _thr(vals, k=3.0, q=97):
    """평소 값의 위 끝: 가운데값 + k×흩어짐과 97% 지점 중 큰 쪽 (원래 영상이 흔들려도 그만큼은 벌점이 아님)."""
    med, mad = _base(vals)
    return med, max(med + k * mad, float(np.percentile(np.asarray(vals, np.float64), q)) if len(vals) else med)


def score(frames, z0, z1, base_pad=8):
    """frames: 이음매 앞뒤가 들어 있는 작은 회색 그림들 (타임라인 순서).
    z0..z1: 이음매 처리로 바뀌는 구간(프레임 번호, z1 미포함). 컷만 했으면 z0 == z1 == 컷 자리.
    재는 곳은 이음매가 실제로 바뀌는 부분(처리 구간 시작 앞 4장 ~ 뒤 24장)뿐이고, 평소 모습은 그 밖의 앞뒤에서 잰다.
    → 뒤 영상이 원래 흔들리는 것은 평소 모습에 들어가 벌점이 되지 않는다.
    겹쳐 흐려짐: 앞뒤 가까운 장들보다 갑자기 덜 선명한 장(두 화면이 겹쳐 비침)을, 평소에 그런 정도와 견준다."""
    n = len(frames)
    c0 = max(1, z0 - CORE_PRE)
    c1 = min(n - 1, min(max(z1, z0), z0 + CORE_POST) + 4)
    ps = par.run(lambda i: pair_stats(frames[i - 1], frames[i]), range(1, n))     # ps[i-1]: i-1 → i
    fs = [frame_stats(g) for g in frames]
    inside = set(range(c0, c1 + 1))
    outside = [i for i in range(1, n) if i not in inside] or list(range(1, n))
    br = {k: _thr([ps[i - 1][k] for i in outside]) for k in ("resid", "wob", "move")}
    db = _thr([abs(fs[i]["bright"] - fs[i - 1]["bright"]) for i in outside])
    acc = [np.hypot(ps[i]["gx"] - ps[i - 1]["gx"], ps[i]["gy"] - ps[i - 1]["gy"]) for i in range(1, len(ps))]
    acc_out = [acc[i - 2] for i in range(2, n) if i not in inside and i - 1 not in inside] or acc
    ba = _thr(acc_out)
    sharp = np.array([f["sharp"] for f in fs])
    # 인물(초점 맞은 곳)만 따로 (중간본 34): 디졸브로 얼굴만 살짝 겹쳐 흐려지는 것은 화면 전체 선명도에 묻힌다
    fm = focus_small(frames[max(0, min(n - 1, z0 - 1))])
    sharp_f = np.array([float(cv2.Laplacian(g, cv2.CV_32F)[fm].var()) for g in frames]) if fm is not None else None

    def valley(i, arr=sharp):
        lo, hi = arr[max(0, i - VALLEY):i], arr[i + 1:i + 1 + VALLEY]
        if not len(lo) or not len(hi):
            return 0.0
        ref = min(lo.max(), hi.max())
        return max(0.0, 1.0 - arr[i] / max(ref, 1e-6))
    vd = {i: max(valley(i), valley(i, sharp_f) if sharp_f is not None else 0.0) for i in range(n)}
    v_out = [vd[i] for i in range(n) if i not in inside] or list(vd.values())
    v_thr = max(0.12, float(np.percentile(v_out, 90)) + 0.05)
    mv = max(br["move"][0], 0.5)
    pen = {k: 0.0 for k in WEIGHTS}
    worst = {k: (0.0, -1) for k in WEIGHTS}

    def add(k, i, v):
        if v > 0:
            pen[k] += v
            if v > worst[k][0]:
                worst[k] = (v, i)
    for i in range(c0, c1 + 1):
        p = ps[i - 1]
        add("pop", i, max(0.0, p["resid"] - br["resid"][1]) / max(br["resid"][0], 1.0))
        add("wobble", i, max(0.0, p["wob"] - br["wob"][1]) / mv)
        add("blur", i, GHOST_W * max(0.0, vd[i] - v_thr))
        add("tone", i, max(0.0, abs(fs[i]["bright"] - fs[i - 1]["bright"]) - db[1]) / 4.0)
        if i >= 2:
            add("jerk", i, max(0.0, acc[i - 2] - ba[1]) / mv)
    total = sum(WEIGHTS[k] * pen[k] for k in pen)
    return {"total": round(total, 3), **{k: round(v, 3) for k, v in pen.items()},
            "worst": {k: v[1] for k, v in worst.items() if v[1] >= 0}}


GHOST_D = 18.0          # 겹쳐지는 두 장의 밝기가 이만큼 넘게 다른 자리는 두 겹으로 비친다


def apart(ga, gb, warp=False):
    """겹쳐지는 두 장(작은 회색 그림)에서 눈에 띄게 다른 자리의 넓이 (%). warp: 모핑처럼 움직임으로 맞춘 뒤 섞는 방법."""
    a, b = (cv2.GaussianBlur(x.astype(np.float32), (0, 0), 1.2) for x in (ga, gb))
    b = b - float(b.mean()) + float(a.mean())
    if warp:
        f = _flow(np.clip(a, 0, 255).astype(np.uint8), np.clip(b, 0, 255).astype(np.uint8))
        h, w = a.shape
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        b = cv2.remap(b, gx + f[..., 0], gy + f[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    d = np.abs(a - b)[6:-6, 10:-10]
    return float((d > GHOST_D).mean()) * 100


GHOST_LONG, GHOST_SHORT = 4.0, 6.0      # 그 넓이가 이만큼 넘으면 '두 겹' (8장 이상 섞는 방법 / 짧게 섞는 방법)


def ghosted(g):
    """SeamJob.ghost 결과가 눈에 띄는 두 겹인지 (중간본 57). 재 본 예: 장군 컷 겹치기 10.9(두 겹) · 잘된 겹치기 0.3~0.5 · 디졸브 0~3."""
    return bool(g) and g["area"] > (GHOST_LONG if g["n"] >= 8 else GHOST_SHORT)


def _block(a, b):
    f = lambda x: cv2.GaussianBlur(x.astype(np.float32), (0, 0), .8)      # noqa: E731
    return cv2.blur(np.abs(f(a) - f(b)), (21, 21))[10:-10, 14:-14]


def jump(frames, c, z0, z1):
    """한 군데만 한 장 사이에 튀는 정도 (중간본 58, B 시험에서 찾음). 이음 근처 걸음마다 칸별 변화가 가까운 다른 걸음들보다 얼마나 큰지.
    화면 전체 평균(spike)은 가만히 있는 장면에서 그림이 살짝 움찔하는 것을 놓친다. 아직 고르는 데는 쓰지 않고 기록만 한다."""
    n = len(frames)
    lo, hi = max(1, max(z0, c - 16)), min(n - 1, min(max(z1, c), c + 6) + 1)
    a, b = max(1, lo - 8), min(n - 1, hi + 8)
    st = dict(zip(range(a, b + 1), par.run(lambda d: _block(frames[d - 1], frames[d]), range(a, b + 1))))
    best = 0.0
    for d in range(max(lo, c - 14), min(hi, c + 6) + 1):
        near = [st[x] for x in st if 1 <= abs(x - d) <= 7]
        if len(near) < 4:
            continue
        usual = cv2.dilate(np.percentile(np.stack(near), 85, axis=0).astype(np.float32), np.ones((25, 25)))
        best = max(best, float(((st[d] - usual) / (5 + .55 * usual)).max()))
    return round(best, 3)


DRIFT_FREE, DRIFT_SLOW = 8.0, 0.3        # 생긴 카메라 움직임: 이만큼(가로 1920 기준 픽셀)까지, 한 장에 이만큼까지는 눈에 띄지 않는다


def cam(a, b):
    """화면 a → b 의 카메라 움직임(닮음 변환 3×3, 가로 1920 기준 픽셀). 인물이 아니라 배경의 특징점 다수로 잰다. 못 재면 None."""
    g = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) if x.ndim == 3 else x for x in (a, b)]
    h = int(round(g[0].shape[0] * 960 / g[0].shape[1]))
    g = [cv2.resize(x, (960, h), interpolation=cv2.INTER_AREA) for x in g]
    p = cv2.goodFeaturesToTrack(g[0], 900, .004, 8)
    if p is None or len(p) < 80:
        return None
    lk = dict(winSize=(31, 31), maxLevel=4)
    q, s1, _ = cv2.calcOpticalFlowPyrLK(g[0], g[1], p, None, **lk)
    r, s2, _ = cv2.calcOpticalFlowPyrLK(g[1], g[0], q, None, **lk)
    ok = (s1[:, 0] == 1) & (s2[:, 0] == 1) & (np.linalg.norm(p - r, axis=2)[:, 0] < .7)
    if ok.sum() < 60:
        return None
    M, inl = cv2.estimateAffinePartial2D(p[ok], q[ok], method=cv2.RANSAC, ransacReprojThreshold=1.0, maxIters=4000, confidence=.999)
    if M is None or inl.sum() < max(50, .15 * len(p)):
        return None
    M = np.vstack([M, [0, 0, 1]])
    M[:2, 2] *= 2
    return M


def _shift(M, h=1080):
    """그 움직임으로 화면이 옮겨지는 크기 (가운데와 네 모서리 평균 픽셀)."""
    p = np.array([[960, h / 2, 1], [0, 0, 1], [1920, 0, 1], [0, h, 1], [1920, h, 1]], np.float64).T
    return float(np.linalg.norm((M @ p - p)[:2], axis=0).mean())


def drift(out0, out1, a0, a1, b0, b1, n, quiet):
    """원본에 없던 카메라 움직임 (중간본 58-1): 멈춰 있는 두 영상의 틀 차이를 서서히 옮기면 카메라가 물러나거나 다가가는 것처럼 보인다.
    out0 → out1: 이어 본 화면에서 처리 구간 바로 앞·뒤 장, n: 그 사이 걸음 수. a0 → a1, b0 → b1: 같은 동안 두 원본에서 나온 움직임.
    quiet: 앞뒤 원본의 카메라가 한 장에 움직이는 크기(픽셀, 큰 쪽) — 원래 움직이는 화면이면 묻혀 보이지 않는다.
    → {"px", "per", "pen"} 또는 못 재면 None"""
    T, A, B = cam(out0, out1), cam(a0, a1), cam(b0, b1)
    if T is None or A is None or B is None or n < 4:
        return None
    px = _shift(T @ np.linalg.inv(B @ A))
    per = px / n
    pen = 0.0 if per <= DRIFT_SLOW else min(6.0, max(0.0, px - DRIFT_FREE) / 5.0) * min(1.0, max(0.0, (per - quiet) / per))
    return {"px": round(px, 1), "per": round(per, 2), "pen": round(pen, 3)}


def speed(a, b, n):
    """원본 카메라가 한 장에 움직이는 크기 (픽셀). 못 재면 0."""
    M = cam(a, b)
    return _shift(M) / max(1, n) if M is not None else 0.0


def scene(fa, fb):
    """이음 앞뒤 화면(작은 회색 그림들)의 성격을 숫자로: 움직임·밝기·명암 차이·선명도."""
    fs = [*fa, *fb]
    if not fs:
        return {}
    mv = [pair_stats(x[i - 1], x[i])["move"] for x in (fa, fb) for i in range(1, len(x), 3)]
    return {"move": round(float(np.median(mv)), 3) if mv else 0.0, "bright": round(float(np.mean([f.mean() for f in fs])), 1), "contrast": round(float(np.mean([f.std() for f in fs])), 1),
            "sharp": round(float(np.median([frame_stats(f)["sharp"] for f in fs[::4]])), 2)}


def focus_small(g):
    """작은 회색 그림에서 초점이 가장 잘 맞은 곳 (상위 15%, 가장자리 10% 뺌). 너무 작으면 None."""
    x = g.astype(np.float32)
    d = cv2.GaussianBlur(np.abs(x - cv2.GaussianBlur(x, (0, 0), 1.0)), (0, 0), 6)
    m = d >= np.percentile(d, 85)
    h, w = m.shape
    m[:h // 10], m[h - h // 10:], m[:, :w // 10], m[:, w - w // 10:] = False, False, False, False
    return m if int(m.sum()) >= 400 else None


REASONS = {"pop": "화면이 갑자기 바뀜", "wobble": "모양이 흐물흐물 일그러짐", "jerk": "움직임이 멈칫하거나 빨라짐",
           "blur": "두 화면이 겹쳐 흐려 보임", "tone": "밝기가 갑자기 바뀜", "drift": "카메라가 저절로 움직이는 것처럼 보임"}


def level(v):
    """벌점 크기 → 정도 (0.5 미만 조금 · 1.5 미만 눈에 띔 · 그 이상 심함)."""
    return "조금" if v < 0.5 else "눈에 띔" if v < 1.5 else "심함"


def describe(s):
    """점수 → 사람이 읽는 짧은 말 (숫자는 괄호에 작게)."""
    bad = sorted(((s[k], k) for k in REASONS if s.get(k, 0) > 0.05), reverse=True)
    if not bad:
        return "매끄러움"
    return ", ".join(f"{REASONS[k]} ({level(v)}, {v:.1f})" for v, k in bad[:3])


CHECK_RATIO = 2.2        # 컷(처리 구간) 변화가 그 영상 평소 움직임의 이 배를 넘으면 '눈에 띄는 이음매'
SEAM_W = 8               # 검사: 컷 뒤 몇 걸음까지를 이음매로 보나
NEAR = 6                 # 평소 움직임을 잴 이음매 앞뒤 걸음 수
SPIKE_X = 2.5            # 한 걸음이 앞뒤 걸음 평균의 이 배를 넘고
SPIKE_ABS = 0.8          # 그 차이가 이만큼 넘으면 '툭 튐' (검사 통과 못 함 → 모핑·디졸브도 시험)
SPIKE_FLOOR = 0.3
CHECK_ABS = 2.0          # 그래도 변화 자체가 이만큼 작으면 통과 (거의 멈춘 영상은 평소 움직임이 0에 가까워서)
CUT_MIN, CUT_X = 10.0, 8.0   # 영상 안에 들어 있는 장면 전환(한 클립 안의 컷): 한 걸음 변화가 이만큼·평소의 이 배를 넘음


def _steps(frames):
    g = [cv2.GaussianBlur(f.astype(np.float32), (0, 0), 1.5) for f in frames]
    h, w = g[0].shape
    cy, cx = slice(int(h * .08), int(h * .92)), slice(int(w * .08), int(w * .92))
    return np.array([float(np.abs(g[i][cy, cx] - g[i + 1][cy, cx]).mean()) for i in range(len(g) - 1)])


def trim_cuts(frames, z0, z1, d=None):
    """이어 본 화면에 앞·뒤 영상 자체의 장면 전환(클립 안의 컷)이 있으면 그 너머는 잘라 낸다
    (이음매와 상관없는 전환이 점수·검사에 들어가지 않게). 돌려줌: frames, z0, z1"""
    d = _steps(frames) if d is None else d
    if len(d) < 4:
        return frames, z0, z1
    med = float(np.median(d))
    s0, s1 = max(0, z0 - 2), z0 + 2                    # 이음매 바로 앞뒤 걸음은 빼고 본다
    lo, hi = 0, len(frames)
    for i, x in enumerate(d):
        if s0 <= i <= s1 or x < max(CUT_MIN, CUT_X * med):
            continue
        if i > s1:
            hi = min(hi, i + 1)
        else:
            lo = max(lo, i + 1)
    if lo == 0 and hi == len(frames):
        return frames, z0, z1
    return frames[lo:hi], z0 - lo, min(z1, hi) - lo


def check(frames, z0, z1, pad=16, cut=None):
    """자체 검사: 이음매(처리 구간 포함)에서 화면이 바뀌는 크기를 양쪽 영상의 평소 움직임과 견준다.

    frames: small() 회색 화면들, [z0, z1): 처리 구간 (바로 붙이기면 z0 == z1 이 컷 다음 첫 장).
    cut: 처리 구간 안에서 앞 영상이 끝나는 자리 (없으면 z0 — 앞쪽 처리 구간이 없을 때).
    돌려줌: {"ratio", "peak", "base", "pass"}"""
    d = _steps(frames)
    # d[k]: k → k+1. 재는 곳: 처리 구간 시작 앞 한 걸음 ~ 컷 뒤 SEAM_W걸음 (모핑·디졸브가 넘어가는 부분).
    # 처리 구간의 나머지(선명도·색이 천천히 돌아오는 부분)와 그 뒤 영상 자체의 움직임은 평소 모습으로 본다.
    c = z0 if cut is None else max(z0, min(cut, z1))
    s0, s1 = max(0, z0 - 1), min(len(d), max(c, z0) + SEAM_W)
    seam = d[s0:s1] if s1 > s0 else d[s0:s0 + 1]
    # 평소 움직임은 이음매 바로 앞뒤에서만 잰다 (중간본 33): 컷 뒤에 카메라가 크게 움직이기 시작하는 영상이면
    # 멀리까지 잰 평소 움직임이 커져, 컷에서 얼굴·모양이 툭 바뀌어도 '평소만큼'으로 보고 통과시켰다
    near = min(pad, NEAR)
    before = d[max(0, s0 - near):s0]
    after = d[s1:s1 + near]
    base = max(float(np.median(before)) if len(before) else 0.0, float(np.median(after)) if len(after) else 0.0, 0.4)
    peak = float(seam.max()) if len(seam) else 0.0
    ratio = peak / base
    # 툭 튐 (중간본 33): 한 걸음만 앞뒤 걸음보다 확 큰 곳 — 위치를 맞춘 뒤에도 얼굴·모양이 한 장 사이에 바뀌는 컷.
    # 컷 뒤에 카메라가 움직이기 시작하면 위의 '평소 움직임'이 커져 이런 컷을 놓쳤다. 서서히 빨라지는 움직임은 튐이 아님
    spike, at = 0.0, None
    for k in range(max(1, s0), min(len(d) - 1, s1)):
        nb = float(d[k - 1] + d[k + 1]) / 2
        if float(d[k]) - nb > SPIKE_ABS:
            r = float(d[k]) / max(nb, SPIKE_FLOOR)
            if r > spike:
                spike, at = r, k
    ok = bool((ratio <= CHECK_RATIO or peak <= CHECK_ABS) and spike <= SPIKE_X)
    return {"ratio": round(ratio, 2), "peak": round(peak, 2), "base": round(base, 2), "spike": round(spike, 2),
            "pass": ok}

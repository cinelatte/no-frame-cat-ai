"""이음매 후보 지점 찾기.

앞 영상 끝부분의 프레임 i 와 뒤 영상 앞부분의 프레임 j 를 짝지어,
"앞 영상을 i 에서 끊고 뒤 영상을 j+1 부터 이으면 얼마나 자연스러운가"를 점수로 매긴다.
(B[j] 가 A[i] 와 같은 순간이므로, 실제로 붙는 첫 프레임은 B[j+1] 이다.)

점수는 세 가지를 합친다. 낮을수록 좋다.
  위치 어긋남: A[i] 와 B[j] 사이에서 화면 속 물체가 얼마나 옮겨져 있는가.
              화면 전체를 밀고 키우는 것으로 맞출 수 있는 부분(위치 맞춤이 해결)은 가볍게,
              그것으로도 맞지 않는 부분(가까운 인물과 먼 인물이 따로 어긋남 등)은 무겁게 본다.
  남는 차이  : 위치를 맞춘 뒤에도 남는 모습 차이
  움직임 차이: 이음매 직전(A) 과 직후(B) 의 움직임 방향·속도가 얼마나 다른가

속도를 위해 두 번에 나눠 계산한다.
  1차: 아주 작게 줄인 화면끼리 단순 비교해서, 가능성 있는 짝만 고른다.
  2차: 고른 짝에 대해서만 광학 흐름으로 정밀하게 점수를 매긴다.
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm, warp

SMALL = (320, 180)    # 정밀 분석용 축소 크기
TINY = (80, 45)       # 1차 거르기용 축소 크기
KEEP = 220            # 1차에서 남기는 짝 수
KEEP_LAST_ROW = 15    # "앞 영상을 끝까지 쓰는 후보" 줄에서 따로 남기는 짝 수

WEIGHTS = (1.0, 0.25, 1.5)   # 위치 어긋남, 남는 차이, 움직임 차이의 비중
GOOD, FAIR = 9.0, 13.0       # 점수 등급 경계 (1단계 시험 영상 기준의 잠정값)


def grade(score):
    return "잘 맞음" if score < GOOD else ("보통" if score < FAIR else "어긋남 큼")


ALIGN_COST = 0.3     # 위치 맞춤으로 해결되는 어긋남의 비중 (해결되지 않는 어긋남은 1)


def _fit_cost(fl, gx, gy):
    """흐름을 '화면 전체 밀기+키우기' 로 설명하고, (설명 안 되는 어긋남, 설명되는 어긋남) 을 돌려준다."""
    u, v = fl[..., 0].ravel(), fl[..., 1].ravel()
    x, y = gx, gy                               # 화면 중심 기준 좌표 (평균 0)
    sxx = (x * x + y * y).sum()
    c = (x * u + y * v).sum() / sxx             # 확대 성분 (s-1)
    tx, ty = u.mean(), v.mean()
    ru, rv = u - (c * x + tx), v - (c * y + ty)
    resid = float(np.mean(np.hypot(ru, rv)))
    fitted = float(np.mean(np.hypot(c * x + tx, c * y + ty)))
    return resid, fitted


def _small(f):
    return cv2.resize(f, SMALL, interpolation=cv2.INTER_AREA)


def cost_matrix(A, B, keep=KEEP, progress=None, cancel=None):
    """A: 앞 영상 끝부분 프레임들, B: 뒤 영상 앞부분 프레임들 (축소 BGR).

    돌려주는 값: (위치 어긋남, 남는 차이, 움직임 차이) 세 행렬. 크기는 (len(A), len(B)-1).
    계산하지 않은 짝은 NaN 이다. keep=None 이면 모든 짝을 계산한다.
    """
    ga = [gray_norm(f) for f in A]
    gb = [gray_norm(f) for f in B]
    na, nb = len(ga), len(gb) - 1
    # 1차 거르기
    if keep is None or keep >= (na - 1) * nb:
        pairs = [(i, j) for i in range(1, na) for j in range(nb)]
    else:
        ta = np.stack([cv2.GaussianBlur(cv2.resize(g, TINY, interpolation=cv2.INTER_AREA), (0, 0), 1.2)
                       for g in ga]).astype(np.float32).reshape(na, -1)
        tb = np.stack([cv2.GaussianBlur(cv2.resize(g, TINY, interpolation=cv2.INTER_AREA), (0, 0), 1.2)
                       for g in gb[:nb]]).astype(np.float32).reshape(nb, -1)
        quick = np.abs(ta[:, None, :] - tb[None, :, :]).mean(axis=2)
        quick[0, :] = np.inf
        flat = np.argsort(quick, axis=None)[:keep]
        sel = {tuple(int(x) for x in np.unravel_index(k, quick.shape)) for k in flat}
        sel |= {(na - 1, int(j)) for j in np.argsort(quick[na - 1])[:KEEP_LAST_ROW]}
        pairs = sorted(sel)
    # 각 영상 안에서의 움직임 (직전 프레임 -> 현재 프레임)
    ma = {}
    mb = {}
    h, w = ga[0].shape
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float64) - (w - 1) / 2,
                         np.arange(h, dtype=np.float64) - (h - 1) / 2)
    gx, gy = gx.ravel(), gy.ravel()
    pos = np.full((na, nb), np.nan, np.float32)
    res = np.full((na, nb), np.nan, np.float32)
    mot = np.full((na, nb), np.nan, np.float32)
    for k, (i, j) in enumerate(pairs):
        if i not in ma:
            ma[i] = flow(ga[i - 1], ga[i])
        if j not in mb:
            mb[j] = flow(gb[j], gb[j + 1])
        fl = flow(ga[i], gb[j])
        resid, fitted = _fit_cost(fl, gx, gy)
        pos[i, j] = resid + ALIGN_COST * fitted
        w = warp(gb[j], fl)
        res[i, j] = np.mean(np.abs(w.astype(np.float32) - ga[i]))
        d = ma[i] - mb[j]
        mot[i, j] = np.mean(np.hypot(d[..., 0], d[..., 1]))
        if k % 10 == 0:
            if cancel is not None and cancel.is_set():
                from .io import Cancelled
                raise Cancelled()
            if progress:
                progress(k / len(pairs))
    return pos, res, mot


def pick(pos, res, mot, top=5, min_gap=4):
    """세 점수를 합쳐 가장 좋은 후보를 top 개 고른다.

    서로 너무 가까운 후보는 하나만 남긴다. 그리고 "앞 영상을 끝까지 쓰는 후보"가
    목록에 없으면 그중 가장 좋은 것을 마지막에 하나 넣는다 (앞 영상을 자르기 싫을 때를 위해).

    돌려주는 값: 후보 목록. 각 후보는
      i: 앞 영상 끝부분 안에서의 프레임 위치, j: 뒤 영상 프레임 번호(B[j] 가 A[i] 와 같은 순간)
      score: 합친 점수(낮을수록 좋음), grade: 등급
    """
    total = WEIGHTS[0] * pos + WEIGHTS[1] * res + WEIGHTS[2] * mot
    t = np.where(np.isnan(total), np.inf, total)
    order = np.dstack(np.unravel_index(np.argsort(t, axis=None), t.shape))[0]

    def item(i, j):
        return {"i": int(i), "j": int(j), "score": round(float(t[i, j]), 2),
                "grade": grade(float(t[i, j])), "pos": round(float(pos[i, j]), 2),
                "res": round(float(res[i, j]), 2), "mot": round(float(mot[i, j]), 2)}

    out = []
    for i, j in order:
        if not np.isfinite(t[i, j]) or len(out) == top:
            break
        if out and t[i, j] > 1.8 * out[0]["score"]:   # 1순위보다 훨씬 나쁜 후보는 올리지 않는다
            break
        if all(abs(i - c["i"]) >= min_gap or abs(j - c["j"]) >= min_gap for c in out):
            out.append(item(i, j))
    last = t.shape[0] - 1
    if np.isfinite(t[last]).any() and not any(c["i"] == last for c in out):
        out.append(item(last, int(np.argmin(t[last]))))
        out[-1]["keeps_first_clip"] = True
    return out, total


def find(src_a, src_b, a_lo, a_hi, b_hi, top=5, progress=None, cancel=None):
    """앞 영상 a_lo~a_hi 프레임, 뒤 영상 0~b_hi 프레임 안에서 이음매 후보를 찾는다.

    src_a, src_b: get(n) 으로 프레임을 주는 읽기 도구 (FrameSource 또는 그와 같은 모양)
    돌려주는 후보의 a, b 는 실제 프레임 번호다:
      a: 앞 영상에서 마지막으로 쓰는 프레임, b: 뒤 영상에서 a 와 같은 순간인 프레임
      (결과 영상은 앞 영상 a 번 다음에 뒤 영상 b+1 번이 이어진다)
    """
    A = [_small(src_a.get(n)) for n in range(a_lo - 1, a_hi + 1)]   # i=0 은 움직임 계산용
    B = [_small(src_b.get(n)) for n in range(0, b_hi + 2)]
    pos, res, mot = cost_matrix(A, B, progress=progress, cancel=cancel)
    cands, _ = pick(pos, res, mot, top=top)
    for c in cands:
        c["a"] = a_lo - 1 + c.pop("i")
        c["b"] = c.pop("j")
        c["b"] = _refine(src_a, src_b, c["a"], c["b"], b_hi)
    # 다듬은 뒤 같은 짝이 겹치면 하나만 남긴다
    seen, out = set(), []
    for c in cands:
        if (c["a"], c["b"]) not in seen:
            seen.add((c["a"], c["b"]))
            out.append(c)
    return out


REFINE = (640, 360)


def _refine(src_a, src_b, a, b, b_hi):
    """같은 순간 짝을 한 프레임 단위로 다듬는다: 더 큰 화면에서 b-1, b, b+1 을 비교한다."""
    ga = gray_norm(cv2.resize(src_a.get(a), REFINE, interpolation=cv2.INTER_AREA))
    h, w = ga.shape
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float64) - (w - 1) / 2,
                         np.arange(h, dtype=np.float64) - (h - 1) / 2)
    gx, gy = gx.ravel(), gy.ravel()
    best, best_b = None, b
    for bb in (b - 1, b, b + 1):
        if not 0 <= bb <= b_hi:
            continue
        gb = gray_norm(cv2.resize(src_b.get(bb), REFINE, interpolation=cv2.INTER_AREA))
        resid, fitted = _fit_cost(flow(ga, gb), gx, gy)
        cost = resid + ALIGN_COST * fitted
        if best is None or cost < best:
            best, best_b = cost, bb
    return best_b

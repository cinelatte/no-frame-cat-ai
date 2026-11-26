"""이음매 후보 지점 찾기.

앞 영상 끝부분의 프레임 i 와 뒤 영상 앞부분의 프레임 j 를 짝지어,
"앞 영상을 i 에서 끊고 뒤 영상을 j+1 부터 이으면 얼마나 자연스러운가"를 점수로 매긴다.
(B[j] 가 A[i] 와 같은 순간이므로, 실제로 붙는 첫 프레임은 B[j+1] 이다.)

점수는 세 가지를 합친다. 낮을수록 좋다.
  위치 어긋남: A[i] 와 B[j] 사이에서 화면 속 물체가 얼마나 옮겨져 있는가 (광학 흐름 크기)
  남는 차이  : 위치를 맞춘 뒤에도 남는 모습 차이
  움직임 차이: 이음매 직전(A) 과 직후(B) 의 움직임 방향·속도가 얼마나 다른가
"""
import numpy as np

from .flowutil import flow, gray_norm, warp

SMALL = (320, 180)  # 분석용 축소 크기




def cost_matrix(A, B):
    """A: 앞 영상 끝부분 프레임들, B: 뒤 영상 앞부분 프레임들 (축소 BGR).

    돌려주는 값: (위치 어긋남, 남는 차이, 움직임 차이) 세 행렬. 크기는 (len(A), len(B)-1).
    """
    ga = [gray_norm(f) for f in A]
    gb = [gray_norm(f) for f in B]
    # 각 영상 안에서의 움직임 (직전 프레임 -> 현재 프레임)
    ma = [None] + [flow(ga[k - 1], ga[k]) for k in range(1, len(ga))]
    mb = [flow(gb[k], gb[k + 1]) for k in range(len(gb) - 1)]
    na, nb = len(ga), len(gb) - 1
    pos = np.full((na, nb), np.nan, np.float32)
    res = np.full((na, nb), np.nan, np.float32)
    mot = np.full((na, nb), np.nan, np.float32)
    for i in range(1, na):
        for j in range(nb):
            fl = flow(ga[i], gb[j])
            pos[i, j] = np.mean(np.hypot(fl[..., 0], fl[..., 1]))
            w = warp(gb[j], fl)
            res[i, j] = np.mean(np.abs(w.astype(np.float32) - ga[i]))
            d = ma[i] - mb[j]
            mot[i, j] = np.mean(np.hypot(d[..., 0], d[..., 1]))
    return pos, res, mot


WEIGHTS = (1.0, 0.25, 1.5)   # 위치 어긋남, 남는 차이, 움직임 차이의 비중
GOOD, FAIR = 9.0, 13.0       # 점수 등급 경계 (1단계 시험 영상 기준의 잠정값)


def grade(score):
    return "잘 맞음" if score < GOOD else ("보통" if score < FAIR else "어긋남 큼")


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
    if not any(c["i"] == last for c in out):
        out.append(item(last, int(np.argmin(t[last]))))
        out[-1]["keeps_first_clip"] = True
    return out, total

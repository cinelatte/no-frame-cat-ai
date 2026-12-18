"""컷 연결 가벼운 분석 (작업 전 컷 체크리스트에 쓸 판단).

무거운 방법 시험 없이 몇 초 안에:
- 전환 효과: 앞 영상 끝이나 뒤 영상 시작이 흰 화면/검은 화면에서 급히 밝아지거나 어두워지면 (플래시·페이드)
- 이어짐: 뒤 영상 첫 장이 앞 영상 끝 1.5초 안의 어떤 장과, 크기·위치를 맞추면 거의 같으면 (이어 생성한 영상)
- 다른 숏: 그 밖
- 애매함: 이어짐과 다른 숏 사이 (사용자가 꼭 보도록 표시)
판단은 제안일 뿐이고, 사용자가 컷 체크리스트에서 고친 대로 작업한다.
"""
import subprocess

import cv2
import numpy as np

from . import seamfit
from .prep import NOWIN

KIND_VER = 3         # 2: 밝기 대비에 견준 차이 · 위아래(양옆) 검은 띠는 빼고 봄 · 3: 선명도 비교(seams가 붙임)
W, H = 480, 270
WIN = 1.5            # 앞 끝·뒤 시작에서 볼 길이 (초)
# 맞춘 뒤 남는 차이를 화면의 밝기 대비(표준편차)에 견준 값 (×40): 밝게·어둡게·대비·압축·해상도가 달라도 같은 기준
# (변형본 8벌 × 컷 연결 30곳에서 이어짐은 16 아래, 다른 숏은 24 위 — lab/58·59)
CONT = 10.0          # 이 밑이면 이어짐
AMB = 20.0           # 이 밑이면 애매함 (이어짐일 수도)
CON_MIN = 8.0        # 거의 단색인 화면은 대비를 이만큼으로 본다 (나눗셈이 커지지 않게)
BAR = 24             # 검은 띠: 이 밝기 아래인 줄
BAR_MIN = 0.02       # 한쪽 띠가 화면의 이 비율 이상일 때만 뺌
WHITE, BLACK = 200, 14
RAMP = 60            # 흰 화면 전환: 가장자리 장과 안쪽 장의 밝기 차이
RAMP_BLACK = 20      # 검은 화면 전환 (밤 장면이 많아 더 작게)
RAMP_N = 24          # 전환이 끝나는 데 걸리는 장수 한도 (1초)


def _frames(ff, path, t0, dur):
    cmd = [ff, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t0):.4f}", "-t", f"{dur:.4f}", "-i", path, "-an",
           "-vf", f"fps=24,scale={W}:{H}:flags=area", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, **NOWIN).stdout
    n = len(raw) // (W * H * 3)
    return np.frombuffer(raw[:n * W * H * 3], np.uint8).reshape(n, H, W, 3)


def _ramp(lum):
    """lum: 가장자리부터 안쪽 순서의 밝기. 가장자리가 흰/검은 화면이고 RAMP_N장 안에 RAMP 넘게 바뀌면 그 장수."""
    if len(lum) < 3:
        return 0
    e = lum[0]
    if not (e >= WHITE or e <= BLACK):
        return 0
    inner = lum[min(len(lum) - 1, RAMP_N)]
    if e >= WHITE and e - inner < RAMP:
        return 0
    if e <= BLACK and (inner - e < RAMP_BLACK or inner < 30):
        return 0                        # 처음부터 어두운 장면(밤 등)은 페이드가 아님
    for k in range(1, min(len(lum), RAMP_N + 1)):
        if abs(lum[k] - inner) < 0.15 * abs(e - inner):
            return k
    return RAMP_N


def bars(frames):
    """여러 장에서 늘 검은 위·아래·왼쪽·오른쪽 띠 (레터박스·필러박스). (top, bottom, left, right) 줄 수."""
    mx = np.max(np.stack([f.max(axis=2) if f.ndim == 3 else f for f in frames]), axis=0)   # 장마다 가장 밝은 값
    rows, cols = mx.max(axis=1) < BAR, mx.max(axis=0) < BAR
    h, w = mx.shape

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
    return t, b, l, r


def _crop(frames, cut):
    t, b, l, r = cut
    if not any(cut):
        return frames
    return frames[:, t:frames.shape[1] - b, l:frames.shape[2] - r]


def transition(a_frames, b_frames):
    la = [float(f.mean()) for f in a_frames[::-1]]
    lb = [float(f.mean()) for f in b_frames]
    for side, lum in (("b", lb), ("a", la)):
        k = _ramp(lum)
        if k:
            return {"side": side, "what": "흰 화면" if lum[0] >= WHITE else "검은 화면", "n": k}
    return None


def survey(ff, pa, a_end_s, pb, b_start_s):
    """앞 영상 pa의 a_end_s초(끝)·뒤 영상 pb의 b_start_s초(시작) 컷 연결 판단."""
    A = _frames(ff, pa, a_end_s - WIN, WIN)
    B = _frames(ff, pb, b_start_s, WIN)
    if not len(A) or not len(B):
        raise ValueError("화면을 읽지 못했습니다")
    cut = bars([A[0], A[-1], A[len(A) // 2], B[0], B[-1], B[len(B) // 2]])
    A, B = _crop(A, cut), _crop(B, cut)
    ga = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in A]
    gb = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in B]
    la, lb = float(ga[-1].mean()), float(gb[0].mean())
    dcol = float(np.abs(A[-1].reshape(-1, 3).mean(0) - B[0].reshape(-1, 3).mean(0)).mean())
    out = {"ver": KIND_VER, "lum": [round(la), round(lb)], "dcol": round(dcol, 1)}
    if any(cut):
        out["bars"] = list(cut)
    tr = transition(ga, gb)
    if tr:
        out.update(kind="trans", amb=False, trans=tr, match=None,
                   why=f"{'뒤 영상 시작' if tr['side'] == 'b' else '앞 영상 끝'}이 {tr['what']}으로 넘어가는 전환 효과")
        return out
    g0 = seamfit._small(B[0])[0]
    best, at, gk = 1e9, 0, g0
    for k in range(len(A) - 1, -1, -3):            # 앞 끝에서부터 3장 간격
        g = seamfit._small(A[k])[0]
        r = seamfit.residual(g, g0)[0]
        if r < best:
            best, at, gk = r, len(A) - 1 - k, g
    k0 = len(A) - 1 - at                           # 가장 비슷한 장 앞뒤 2장도 (3장 간격 사이에 더 맞는 장이 있을 수 있음)
    for k in range(max(0, k0 - 2), min(len(A), k0 + 3)):
        if k == k0:
            continue
        g = seamfit._small(A[k])[0]
        r = seamfit.residual(g, g0)[0]
        if r < best:
            best, at, gk = r, len(A) - 1 - k, g
    con = max(CON_MIN, (float(np.std(g0)) + float(np.std(gk))) / 2)
    raw, best = best, best / con * 40
    out["match"], out["match_raw"], out["match_at"] = round(best, 2), round(raw, 2), at
    if best <= CONT:
        out.update(kind="cont", amb=False, why="뒤 영상 시작이 앞 영상 끝과 이어집니다 (이어 생성한 영상)")
    elif best <= AMB:
        out.update(kind="cont", amb=True, why="비슷하지만 확실하지 않습니다 — 이어 생성한 영상인지 확인해 주세요")
    else:
        out.update(kind="shot", amb=False, why="다른 숏입니다")
        if abs(la - lb) > 12:
            out["why"] = f"다른 숏입니다 (밝기 차이 {abs(la - lb):.0f} — 장면이 바뀐 것 같습니다)"
    return out

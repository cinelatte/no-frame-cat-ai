"""이음매 가벼운 분석 (작업 전 확인표에 쓸 판단).

무거운 방법 시험 없이 몇 초 안에:
- 전환 효과: 앞 영상 끝이나 뒤 영상 시작이 흰 화면/검은 화면에서 급히 밝아지거나 어두워지면 (플래시·페이드)
- 이어짐: 뒤 영상 첫 장이 앞 영상 끝 1.5초 안의 어떤 장과, 크기·위치를 맞추면 거의 같으면 (이어 생성한 영상)
- 다른 숏: 그 밖
- 애매함: 이어짐과 다른 숏 사이 (사용자가 꼭 보도록 표시)
판단은 제안일 뿐이고, 사용자가 확인표에서 고친 대로 작업한다.
"""
import subprocess

import cv2
import numpy as np

from . import seamfit
from .prep import NOWIN

KIND_VER = 1
W, H = 480, 270
WIN = 1.5            # 앞 끝·뒤 시작에서 볼 길이 (초)
CONT = 4.0           # 맞춘 뒤 남는 차이가 이 밑이면 이어짐
AMB = 12.0           # 이 밑이면 애매함 (이어짐일 수도)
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


def transition(a_frames, b_frames):
    la = [float(f.mean()) for f in a_frames[::-1]]
    lb = [float(f.mean()) for f in b_frames]
    for side, lum in (("b", lb), ("a", la)):
        k = _ramp(lum)
        if k:
            return {"side": side, "what": "흰 화면" if lum[0] >= WHITE else "검은 화면", "n": k}
    return None


def survey(ff, pa, a_end_s, pb, b_start_s):
    """앞 영상 pa의 a_end_s초(끝)·뒤 영상 pb의 b_start_s초(시작) 이음매 판단."""
    A = _frames(ff, pa, a_end_s - WIN, WIN)
    B = _frames(ff, pb, b_start_s, WIN)
    if not len(A) or not len(B):
        raise ValueError("화면을 읽지 못했습니다")
    ga = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in A]
    gb = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in B]
    la, lb = float(ga[-1].mean()), float(gb[0].mean())
    dcol = float(np.abs(A[-1].reshape(-1, 3).mean(0) - B[0].reshape(-1, 3).mean(0)).mean())
    out = {"ver": KIND_VER, "lum": [round(la), round(lb)], "dcol": round(dcol, 1)}
    tr = transition(ga, gb)
    if tr:
        out.update(kind="trans", amb=False, trans=tr, match=None,
                   why=f"{'뒤 영상 시작' if tr['side'] == 'b' else '앞 영상 끝'}이 {tr['what']}으로 넘어가는 전환 효과")
        return out
    g0 = seamfit._small(B[0])[0]
    best, at = 1e9, 0
    for k in range(len(A) - 1, -1, -3):            # 앞 끝에서부터 3장 간격
        r = seamfit.residual(seamfit._small(A[k])[0], g0)[0]
        if r < best:
            best, at = r, len(A) - 1 - k
    out["match"], out["match_at"] = round(best, 2), at
    if best <= CONT:
        out.update(kind="cont", amb=False, why="뒤 영상 시작이 앞 영상 끝과 이어집니다 (이어 생성한 영상)")
    elif best <= AMB:
        out.update(kind="cont", amb=True, why="비슷하지만 확실하지 않습니다 — 이어 생성한 영상인지 확인해 주세요")
    else:
        out.update(kind="shot", amb=False, why="다른 숏입니다")
        if abs(la - lb) > 12:
            out["why"] = f"다른 숏입니다 (밝기 차이 {abs(la - lb):.0f} — 장면이 바뀐 것 같습니다)"
    return out

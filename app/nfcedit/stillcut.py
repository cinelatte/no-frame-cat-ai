"""클립 끝·시작의 정지 화면 찾기 (가볍게: 160×90 회색 프레임 차이만 잰다).

- '정지'는 완전히 같은 프레임이 아니라 눈으로 보기에 멈춘 수준: AI 영상은 멈춰도 미세하게 떨리므로
  살짝 흐린 작은 화면에서 프레임 사이 차이가 아주 작고, 화면의 어느 칸에서도 움직임이 없을 때.
- 소리도 같이 본다: 화면은 멈췄는데 대사·효과음이 이어지면 그 부분까지는 자르지 않게 한다.
"""
from __future__ import annotations

import subprocess

import numpy as np

W, H = 160, 90
FPS = 24
G_STILL = 0.9      # 화면 전체 평균 차이 (0~255) 이보다 작고
C_STILL = 2.6      # 4×4 칸 중 가장 많이 바뀐 칸의 평균 차이도 이보다 작으면 멈춤
REL = 0.3          # 그리고 이 클립이 보통 움직이던 정도(70% 지점)의 이 비율보다 작을 때
REL_HOLD = 0.6     # '머무는 동작': 자세는 그대로이고 눈·얼굴만 조금 움직임 (평소 움직임의 이 비율보다 작음) → 정지인지 묻는다
HOLD_FRAC = 0.8    # 머무는 구간 안에서 이 비율 이상이 작은 움직임이면 된다 (눈 깜박임 같은 짧은 움직임은 넘어감)
MIN_HOLD = 12      # 머무는 동작은 0.5초 이상일 때만 묻는다
MIN_STILL = 7      # 이만큼(프레임) 이상 멈춰야 알린다 (약 0.3초)
KEEP = 4           # 줄일 때 남기는 정지 프레임 (0.15초 ≈ 3.6 → 4)
A_WIN = 4.0        # 앞 클립 끝에서 볼 길이 (초)
B_WIN = 3.0        # 뒤 클립 시작에서 볼 길이 (초)


def _gray(ff, path, t0, n):
    t0 = max(0.0, t0 - 0.25 / FPS)        # -ss t는 한 프레임 뒤를 줄 때가 있어 조금 앞에서 연다
    cmd = [ff, "-v", "error", "-nostdin", "-ss", f"{t0:.4f}", "-i", path, "-frames:v", str(n), "-an",
           "-vf", f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, **_quiet()).stdout
    k = len(raw) // (W * H)
    return np.frombuffer(raw[:k * W * H], np.uint8).reshape(k, H, W)


def _quiet():
    from nfcore.proc import KW
    return KW


def motion(frames):
    """프레임 i-1 → i 차이: (전체 평균, 가장 많이 바뀐 칸 평균). 길이 = 프레임 수 - 1."""
    import cv2
    f = [cv2.GaussianBlur(x, (5, 5), 0).astype(np.int16) for x in frames]
    g, c = [], []
    for p, q in zip(f, f[1:]):
        d = np.abs(q - p).astype(np.float32)
        g.append(float(d.mean()))
        h4 = H // 4 * 4
        c.append(float(d[:h4].reshape(4, h4 // 4, 4, W // 4).mean(axis=(1, 3)).max()))
    return np.array(g), np.array(c)


def _still_mask(g, c):
    """멈춘 프레임 차이들. 기준은 두 가지를 함께 본다:
    - 눈으로 보기에 멈춘 수준 (G_STILL·C_STILL보다 작음)
    - 이 클립이 평소 움직이던 것보다 확실히 작음 (원래 느린 장면 전체를 멈춤으로 보지 않게)"""
    if not len(g):
        return np.zeros(0, bool)
    rg, rc = float(np.percentile(g, 70)), float(np.percentile(c, 70))
    tg = min(G_STILL, max(0.12, REL * rg))
    tc = min(C_STILL, max(0.4, REL * rc))
    s = (g < tg) & (c < tc)
    # 압축 때문에 한 프레임만 튀는 것은 멈춤으로 본다 (앞뒤가 모두 멈춤일 때)
    s2 = s.copy()
    for i in range(1, len(s) - 1):
        if not s[i] and s[i - 1] and s[i + 1] and g[i] < 2 * tg:
            s2[i] = True
    return s2


def _sm3(x):
    y = np.concatenate([[x[0]], x, [x[-1]]])
    return np.array([np.median(y[i:i + 3]) for i in range(len(x))])


def _hold_run(g, c, from_end):
    """머무는 동작이 이어진 프레임 차이 수 (이음매 쪽에서부터). 창 거의 전체면 -1."""
    if len(g) < 4:
        return 0
    gs, cs = _sm3(g), _sm3(c)
    tg = min(G_STILL, max(0.12, REL_HOLD * float(np.percentile(gs, 70))))
    tc = min(C_STILL, max(0.4, REL_HOLD * float(np.percentile(cs, 70))))
    m = (gs < tg) & (cs < tc)
    if from_end:
        m = m[::-1]
    if m[:4].sum() < 2:              # 이음매 바로 옆이 움직이고 있으면 머무는 동작이 아니다
        return 0
    best = n = 0
    for k in range(1, len(m) + 1):
        n += m[k - 1]
        if m[k - 1] and n >= HOLD_FRAC * k:
            best = k
    return -1 if best >= len(m) - 2 else best


def _info(frames, from_end):
    """(같은 화면 장수, 'still' 확실한 정지 | 'hold' 머무는 동작) 또는 None."""
    g, c = motion(frames)
    k = tail_still(frames, g, c) if from_end else head_still(frames, g, c)
    if k is None:
        return None
    if k >= MIN_STILL:
        return k, "still"
    h = _hold_run(g, c, from_end)
    if h < 0:
        return None                  # 볼 수 있는 구간 내내 작은 움직임: 원래 그런 장면
    if h + 1 >= MIN_HOLD:
        return h + 1, "hold"
    return None


def tail_still(frames, g=None, c=None):
    """끝에서 거슬러 올라가며 멈춘 프레임 수 (마지막으로 움직인 뒤의 프레임 포함). 창 전체가 멈춤이면 None."""
    if g is None:
        g, c = motion(frames)
    s = _still_mask(g, c)
    k = 0
    for v in s[::-1]:
        if not v:
            break
        k += 1
    if k == len(s):
        return None                 # 볼 수 있는 구간 내내 멈춤: 일부러 멈춘 장면일 수 있다
    return k + 1 if k else 0      # 차이 k개가 멈춤 → 같은 화면 k+1장


def head_still(frames, g=None, c=None):
    if g is None:
        g, c = motion(frames)
    s = _still_mask(g, c)
    k = 0
    for v in s:
        if not v:
            break
        k += 1
    if k == len(s):
        return None
    return k + 1 if k else 0


def _audio(ff, path, t0, dur, sr=8000):
    cmd = [ff, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t0):.4f}", "-t", f"{dur:.4f}", "-i", path,
           "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    r = subprocess.run(cmd, capture_output=True, **_quiet())
    if r.returncode or not r.stdout:
        return None
    return np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], np.int16).astype(np.float32) / 32768


def loud(x, sr=8000, win=0.04):
    """40ms마다 소리 크기 (dBFS)."""
    n = int(sr * win)
    k = len(x) // n
    if k == 0:
        return np.array([])
    e = (x[:k * n].reshape(k, n) ** 2).mean(axis=1)
    return 10 * np.log10(e + 1e-10)


def active(db, floor):
    """작은 배경 소리(바람·잡음)보다 확실히 큰 소리 (대사·효과음)."""
    return (db > max(floor + 12, -50)) & (db > -42)


def check_tail(ff, vpath, a_end_s, avail_s, apath=None, a_end_audio_s=None):
    """앞 클립 끝 정지. 돌려주는 값(프레임 단위)과 소리 상태:
    {"still": 정지 프레임 수, "cut": 줄일 프레임 수, "sound": "none"|"partial"|"full"}"""
    win = min(A_WIN, avail_s)
    n = int(round(win * FPS))
    if n < MIN_STILL + 2:
        return None
    fr = _gray(ff, vpath, a_end_s - n / FPS, n)
    if len(fr) < n - 1:
        return None
    r = _info(fr, True)
    if not r:
        return None
    k, level = r
    cut = k - KEEP
    out = {"still": k, "cut": cut, "sound": "none", "level": level}
    if apath:
        t_end = a_end_audio_s if a_end_audio_s is not None else a_end_s
        x = _audio(ff, apath, t_end - win, win)
        if x is not None and len(x):
            db = loud(x)
            if len(db):
                act = active(db, float(np.percentile(db, 10)))
                step = 0.04
                cut_from = len(db) * step - cut / FPS          # 자를 구간이 시작하는 곳 (창 안 시간)
                i0 = int(cut_from / step)
                tail = act[i0:]
                if tail.any():
                    last = i0 + int(np.nonzero(tail)[0][-1])
                    keep_s = (last + 1) * step + 0.1 - cut_from   # 소리가 끝난 뒤 0.1초까지 남긴다
                    keep_f = int(np.ceil(keep_s * FPS))
                    if cut - keep_f < 3:
                        out.update(sound="full", cut_free=cut)
                    else:
                        out.update(sound="partial", cut=cut - keep_f, cut_free=cut)
    if out["sound"] != "full" and out["cut"] < 3:
        return None
    return out


def check_head(ff, vpath, b_start_s, avail_s, apath=None, b_start_audio_s=None):
    """뒤 클립 시작 정지 (check_tail과 같은 모양, cut = 앞에서 줄일 프레임 수)."""
    win = min(B_WIN, avail_s)
    n = int(round(win * FPS))
    if n < MIN_STILL + 2:
        return None
    fr = _gray(ff, vpath, b_start_s, n)
    if len(fr) < n - 1:
        return None
    r = _info(fr, False)
    if not r:
        return None
    k, level = r
    cut = k - KEEP
    out = {"still": k, "cut": cut, "sound": "none", "level": level}
    if apath:
        t0 = b_start_audio_s if b_start_audio_s is not None else b_start_s
        x = _audio(ff, apath, t0, win)
        if x is not None and len(x):
            db = loud(x)
            if len(db):
                act = active(db, float(np.percentile(db, 10)))
                step = 0.04
                i1 = int(np.ceil(cut / FPS / step))
                head = act[:i1]
                if head.any():
                    first = int(np.nonzero(head)[0][0])
                    ok_s = first * step - 0.1                 # 소리가 시작되기 0.1초 전까지만 자른다
                    ok_f = int(np.floor(max(0.0, ok_s) * FPS))
                    if ok_f < 3:
                        out.update(sound="full", cut_free=cut)
                    else:
                        out.update(sound="partial", cut=ok_f, cut_free=cut)
    if out["sound"] != "full" and out["cut"] < 3:
        return None
    return out


_env = {}


def spoken(ff, path, t0, t1):
    """t0~t1초에 말소리처럼 뚜렷한 소리가 0.1초 넘게 있는지 (잘라 내면 말이 잘리는 자리). 못 재면 False."""
    if t1 - t0 < 0.1:
        return False
    if path not in _env:
        x = _audio(ff, path, 0, 120)
        db = loud(x, win=0.05) if x is not None and len(x) else np.array([])
        _env[path] = (db, float(np.percentile(db, 20)) if len(db) else 0.0)
        while len(_env) > 40:
            _env.pop(next(iter(_env)))
    db, floor = _env[path]
    q = db[int(round(t0 * 20)):int(t1 * 20 + 1e-6)]
    return bool(len(q) and int((q > max(floor + 12, -32)).sum()) >= 2)

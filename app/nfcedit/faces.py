"""얼굴 자리 찾기와 '새로 만드는 프레임이 얼굴을 번지게 할 위험' 재기.

두 실제 프레임 사이를 새로 만들 때(보간·모핑), 얼굴 자리에서 두 프레임 사이 움직임을 믿을 수 없으면
(앞뒤로 따라가 본 움직임이 서로 맞지 않거나, 한 장 사이 움직임으로는 너무 크면) 만든 프레임의 얼굴이 번지거나 떨린다.
얼굴 찾기는 OpenCV 기본 얼굴 모양(정면·옆얼굴, assets/faces)을 쓴다. 파일이 없으면 검사하지 않는다.
"""
import os
import threading

import cv2
import numpy as np

W = 480                 # 계산 크기 (너비)
RISK = 0.15             # 얼굴 자리에서 믿을 수 없는 움직임이 이 비율을 넘으면 위험
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "faces")
_lock = threading.Lock()
_cas = None


def _load():
    global _cas
    with _lock:
        if _cas is None:
            out = []
            for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
                for d in (_DIR, getattr(getattr(cv2, "data", None), "haarcascades", "") or ""):
                    p = os.path.join(d, name)
                    if d and os.path.exists(p):
                        c = cv2.CascadeClassifier(p)
                        if not c.empty():
                            out.append(c)
                            break
            _cas = out
        return _cas


def ready():
    return len(_load()) == 2


def small(frame):
    """계산용 회색 화면 (너비 W)."""
    g = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    if w != W:
        g = cv2.resize(g, (W, int(round(h * W / w))), interpolation=cv2.INTER_AREA)
    return g


def find(g):
    """얼굴 자리들 [(x, y, w, h)] (g: small() 화면). 정면·옆얼굴(양쪽)을 찾아 겹치는 것은 합친다."""
    cs = _load()
    if len(cs) < 2:
        return []
    front, prof = cs
    eq = cv2.equalizeHist(g)
    h, w = g.shape
    mn = (max(20, w // 24),) * 2
    boxes = [tuple(b) for b in front.detectMultiScale(eq, 1.1, 5, minSize=mn)]
    boxes += [tuple(b) for b in prof.detectMultiScale(eq, 1.1, 4, minSize=mn)]
    boxes += [(w - x - bw, y, bw, bh) for x, y, bw, bh in prof.detectMultiScale(cv2.flip(eq, 1), 1.1, 4, minSize=mn)]
    out = []
    for b in sorted(boxes, key=lambda b: -b[2] * b[3]):
        x, y, bw, bh = b
        for i, (X, Y, BW, BH) in enumerate(out):
            if x < X + BW and X < x + bw and y < Y + BH and Y < y + bh:
                x0, y0 = min(x, X), min(y, Y)
                out[i] = (x0, y0, max(x + bw, X + BW) - x0, max(y + bh, Y + BH) - y0)
                break
        else:
            out.append((int(x), int(y), int(bw), int(bh)))
    return out


_dis = threading.local()


def risk(ga, gb, boxes):
    """두 실제 프레임(small 화면) 사이를 새로 만들 때 얼굴 자리의 위험 (0~1, 믿을 수 없는 움직임의 비율 중 가장 큰 값)."""
    if not boxes:
        return 0.0
    if not hasattr(_dis, "d"):
        _dis.d = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    d = _dis.d
    ff = d.calc(ga, gb, None)
    fb = d.calc(gb, ga, None)
    h, w = ga.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    bx = np.dstack([cv2.remap(fb[..., k], xx + ff[..., 0], yy + ff[..., 1], cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REPLICATE) for k in range(2)])
    cons = np.hypot(ff[..., 0] + bx[..., 0], ff[..., 1] + bx[..., 1])
    mag = np.hypot(ff[..., 0], ff[..., 1])
    bad = (cons > 1.0) | (mag > max(6.0, 0.05 * w))
    worst = 0.0
    for x, y, bw, bh in boxes:
        ex, ey = int(bw * 0.2), int(bh * 0.2)
        x0, y0, x1, y1 = max(0, x - ex), max(0, y - ey), min(w, x + bw + ex), min(h, y + bh + ey)
        if x1 > x0 and y1 > y0:
            worst = max(worst, float(bad[y0:y1, x0:x1].mean()))
    return worst


SMEAR = 0.6             # 얼굴 자리 선명도가 앞뒤 실제 프레임의 이 비율 밑으로 떨어지면 번짐
SHAKE_PX = 1.5          # 얼굴 자리가 이만큼 넘게 왔다 갔다 하면 떨림으로 셈


def _sharp(r):
    return float(cv2.Laplacian(cv2.GaussianBlur(r, (0, 0), 0.8), cv2.CV_32F).var())


def zone_check(frames, z0, z1):
    """이어 본 화면(small 회색)의 처리 구간 [z0, z1)에서 얼굴 자리가 번지거나 떨리는지.
    돌려줌: None(얼굴 없음/처리 구간 없음) 또는 {"smear": 가장 낮은 선명도 비율, "shake": 왔다 갔다 한 횟수, "pass"}"""
    if z1 <= z0 or z0 < 1 or z1 >= len(frames):
        return None
    ref0, ref1 = frames[z0 - 1], frames[z1]
    boxes = find(small(ref0)) + find(small(ref1))
    if not boxes:
        return None
    h, w = frames[0].shape[:2]
    s = W / w if w != W else 1.0
    x, y, bw, bh = max(boxes, key=lambda b: b[2] * b[3])
    x0, y0 = int(max(0, (x - bw * 0.2) / s)), int(max(0, (y - bh * 0.2) / s))
    x1, y1 = int(min(w, (x + bw * 1.2) / s)), int(min(h, (y + bh * 1.2) / s))
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    roi = [f[y0:y1, x0:x1].astype(np.float32) for f in frames[z0 - 1:z1 + 1]]
    base = min(_sharp(roi[0]), _sharp(roi[-1])) or 1e-6
    smear = min(_sharp(r) for r in roi[1:-1]) / base
    win = cv2.createHanningWindow((x1 - x0, y1 - y0), cv2.CV_32F)
    mv = [cv2.phaseCorrelate(roi[i], roi[i + 1], win)[0] for i in range(len(roi) - 1)]
    shake = 0
    for (ax, ay), (bx2, by2) in zip(mv, mv[1:]):
        for p, q in ((ax, bx2), (ay, by2)):
            if p * q < 0 and min(abs(p), abs(q)) > SHAKE_PX:
                shake += 1
    return {"smear": round(smear, 2), "shake": shake, "pass": bool(smear >= SMEAR and shake < 2)}

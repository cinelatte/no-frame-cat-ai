"""옷 색만 맞추기 — 고른 옷의 색만 기준 옷 색으로 바꾼다 (얼굴·목·배경·가죽은 그대로).

순서
  1) scan  : 소재를 한 번 훑어 얼굴 자리와 색 분포를 재 둔다 (어떤 옷을 고르든 다시 쓸 수 있다)
  2) Plan  : 고른 옷 색 → 장면마다 옷 색의 가운데값(색상각·진하기 비)을 고르게, 바꿀 만큼을 정한다
  3) apply : 프레임마다 옷 자리를 찾아 색을 바꾼다.

색 옮기기 (중간본 44): 기준 옷을 어두운 곳~밝은 곳 차례(밝기 순위)로 나눠 재고, 바꿀 옷의 같은 순위에 그 색을 준다.
그래서 '그늘은 올리브, 빛 받는 곳은 갈색'처럼 옷 안에 섞인 색이 함께 옮겨진다. 여기에 원본 색을 조금 남기고(keep),
옷 밝기를 기준 쪽으로 조금 옮긴다(bright). 기준에 curve가 없는 예전 값(중간본 43)은 예전 계산 그대로 — 밝기는 손대지 않는다.

옷 찾기: 살짝 흐린 Lab의 색상각과 '진하기 ÷ 밝기'(그늘에서도 같은 비율) → 밝기를 따라가는 필터로 경계를 맞춘다.
얼굴 빼기: 윤곽점으로 얼굴·목을 덮는다. 챙 있는 모자는 챙 아래선을 따로 재어 챙까지 옷으로 친다.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

VER = 2
OV = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234,
      127, 162, 21, 54, 103, 67, 109]
BROW = [70, 63, 105, 66, 107, 336, 296, 334, 293, 300]
JAW = [132, 58, 172, 136, 150, 149, 176, 148, 152, 377, 400, 378, 379, 365, 397, 288, 361]
CHEEK = [50, 101, 118, 205, 280, 330, 347, 425]
NS = 48                       # 챙 선을 재는 세로줄 수
SW = 1920.0                   # 재는 크기: 가로를 이만큼으로 본다 (자리는 모두 이 크기의 화소로 적는다)
HB, RB, RMAX, HSTEP = 180, 48, 1.44, 2.0        # 색 분포 칸: 색상각 2도, 진하기 비 0.03
LSTEP, LB = 1.5, 67           # 색 분포의 밝기 칸
Q = np.linspace(1, 99, 15)    # 옷 안의 밝기 순위 (%)
KEEP, BRIGHT = 0.0, .30       # 처음 값: 원본 색 남기기 · 옷 밝기(0=원래, 1=기준만큼)
MIN_RATIO = 0.10              # 이보다 색이 옅은 옷(검정·흰색·회색)은 색으로 고를 수 없다
SMALL = 0.0012                # 옷이 화면의 이만큼도 안 되면 '아주 작음'


def ss(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def hdiff(h, c):
    """색상각 차이 -180~180."""
    return (h - c + 180.0) % 360.0 - 180.0


def gauss1(x, s):
    """시간 방향으로 고르게 (끝은 끝값으로)."""
    x = np.asarray(x, np.float64)
    if len(x) < 2 or s <= 0:
        return x
    r = max(1, int(4 * s + .5))
    k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2)
    k /= k.sum()
    y = np.pad(x, [(r, r)] + [(0, 0)] * (x.ndim - 1), mode="edge")
    return np.stack([np.convolve(c, k, "valid") for c in y.reshape(len(y), -1).T], 1).reshape(x.shape)


def med1(x, n):
    x = np.asarray(x, np.float64)
    if len(x) < 2:
        return x
    r = n // 2
    y = np.pad(x, [(r, r)] + [(0, 0)] * (x.ndim - 1), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(y, 2 * r + 1, axis=0), -1)


def lab_of(bgr):
    return cv2.cvtColor(bgr.astype(np.float32) * (1 / 255.0), cv2.COLOR_BGR2LAB)


def feats(lab, sig):
    """(색상각 0~360, 진하기 비, 밝기) — 살짝 흐린 Lab에서."""
    s = cv2.GaussianBlur(lab, (0, 0), sig) if sig > .25 else lab
    l, a, b = cv2.split(s)
    m, h = cv2.cartToPolar(a, b, angleInDegrees=True)
    return h, cv2.divide(m, cv2.max(l, 3.0)), l


# ── 얼굴 자리 ─────────────────────────────────────────────

def brim(Ls, L):
    """모자챙 아래선: 얼굴 위쪽(윤곽 꼭대기 ~ 눈썹)에서 밝은 챙 → 어두운 그늘로 바뀌는 선 (0=윤곽 위, 1=눈썹)."""
    br, ov = L[BROW], L[OV]
    x0, x1, top, fh = ov[:, 0].min(), ov[:, 0].max(), ov[:, 1].min(), np.ptp(ov[:, 1])
    xs = np.linspace(x0, x1, NS)
    o = np.argsort(br[:, 0])
    by = np.interp(xs, br[o, 0], br[o, 1]) - .015 * fh
    ty = np.full(NS, top - .05 * fh)
    T = 40
    ys = ty + (by - ty) * np.linspace(0, 1, T)[:, None]
    P = cv2.remap(Ls, np.repeat(xs[None], T, 0).astype(np.float32), ys.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    P = cv2.GaussianBlur(P, (3, 3), 0)
    g = np.zeros_like(P)
    g[2:-2] = P[:-4] - P[4:]
    c = -g / (P.mean() + 2)
    D, bk, ii = c.copy(), np.zeros(c.shape, int), np.arange(T)
    for j in range(1, NS):
        q = np.stack([np.where((ii + d >= 0) & (ii + d < T), D[np.clip(ii + d, 0, T - 1), j - 1] + .06 * abs(d), 1e9) for d in range(-2, 3)])
        k = q.argmin(0)
        D[:, j] += q[k, ii]
        bk[:, j] = np.clip(ii + k - 2, 0, T - 1)
    i = int(np.argmin(D[:, -1]))
    r = [i]
    for j in range(NS - 1, 0, -1):
        i = bk[i, j]
        r.append(i)
    return np.array(r[::-1]) / (T - 1)


def brim_line(L, bl, more=.024):
    br, ov = L[BROW], L[OV]
    x0, x1, top, fh = ov[:, 0].min(), ov[:, 0].max(), ov[:, 1].min(), np.ptp(ov[:, 1])
    xs = np.linspace(x0, x1, NS)
    o = np.argsort(br[:, 0])
    by = np.interp(xs, br[o, 0], br[o, 1]) - .015 * fh
    ty = top - .05 * fh
    return np.stack([xs, ty + (by - ty) * bl + more * fh], 1)


def face_zone(L, bl, size, cap=True):
    """얼굴·목 자리 (1 = 바꾸지 않음) → (x0, y0, 조각). size: 화면 (가로, 세로)."""
    ov = L[OV]
    x0, x1 = ov[:, 0].min(), ov[:, 0].max()
    fh, fw = np.ptp(ov[:, 1]), x1 - x0
    bx0, by0 = int(max(0, x0 - .25 * fw - 4)), int(max(0, ov[:, 1].min() - .3 * fh - 4))
    bx1, by1 = int(min(size[0], x1 + .25 * fw + 5)), int(min(size[1], ov[:, 1].max() + .4 * fh + 5))
    if bx1 - bx0 < 2 or by1 - by0 < 2:
        return None
    k = 8
    Z = np.zeros((by1 - by0, bx1 - bx0), np.uint8)
    q = lambda p: np.round((np.asarray(p, np.float64) - [bx0, by0]) * k).astype(np.int32)      # noqa: E731
    c = ov.mean(0)
    if cap:
        cv2.fillPoly(Z, [q(c + (ov - c) * [1.02, 1.0])], 255, cv2.LINE_AA, 3)
        line = brim_line(L, bl)
        cut = np.concatenate([line, [[x1 + fw, line[-1, 1]], [x1 + fw, -4000], [x0 - fw, -4000], [x0 - fw, line[0, 1]]]])
        cv2.fillPoly(Z, [q(cut)], 0, cv2.LINE_AA, 3)
    else:                                                   # 모자가 없으면 이마 위까지 넉넉히
        e = ov.copy()
        up = e[:, 1] < c[1]
        e[up, 1] = c[1] + (e[up, 1] - c[1]) * 1.12
        cv2.fillPoly(Z, [q(c + (e - c) * [1.05, 1.0])], 255, cv2.LINE_AA, 3)
    jw = L[JAW]
    cx = jw[:, 0].mean()
    r = (L[1, 0] - L[234, 0]) / max(1, L[454, 0] - L[234, 0])                    # 고개를 돌린 쪽은 귀덮개가 턱에 붙고, 반대쪽은 목
    kl, kr = np.clip(.95 + 2 * (r - .5), .76, 1.0), np.clip(.95 - 2 * (r - .5), .76, 1.0)
    wd = np.where(jw[:, 0] < cx, kl, kr)
    lo, a = jw.copy(), jw.copy()
    lo[:, 0] = cx + (jw[:, 0] - cx) * wd
    lo[:, 1] += .24 * fh
    a[:, 0] = cx + (jw[:, 0] - cx) * np.where(wd > .93, 1.03, .99)
    a[:, 1] -= 2
    cv2.fillPoly(Z, [q(np.concatenate([a[1:-1], lo[1:-1][::-1]]))], 255, cv2.LINE_AA, 3)
    return bx0, by0, cv2.GaussianBlur(Z.astype(np.float32) * (1 / 255), (0, 0), max(.6, fw * .006))


# ── 1. 훑기 ───────────────────────────────────────────────

def _fit(frame):
    """재는 크기로 (가로 1920을 넘으면 줄인다) → (화면, 재는 화소 / 화면 화소)."""
    h, w = frame.shape[:2]
    if w > SW:
        k = SW / w
        return cv2.resize(frame, (int(SW), int(round(h * k))), interpolation=cv2.INTER_AREA)
    return frame


def _hist(frame, faces, fine):
    """얼굴을 뺀 화면의 색 분포 → (색상각 칸, 진하기 비 칸, 밝기 칸, 화면에서 차지하는 비율). 있는 칸만."""
    H, W = frame.shape[:2]
    k = 1.0 if fine else .5
    im = frame if fine else cv2.resize(frame, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    h, r, l = feats(lab_of(im), 1.0)
    m = np.ones(h.shape, np.uint8)
    for L in faces:
        cv2.fillPoly(m, [np.round(L[OV] * k).astype(np.int32)], 0)
    q = (m > 0) & (l > 6) & (r > .06)
    i = np.minimum((h[q] / HSTEP).astype(np.int32), HB - 1) * RB + np.minimum(r[q] / (RMAX / RB), RB - 1).astype(np.int32)
    c = np.bincount(i * LB + np.minimum(l[q] / LSTEP, LB - 1).astype(np.int32), minlength=1)
    z = np.nonzero(c >= (1 if fine else 2))[0]                # 화소 하나뿐인 칸은 버려 가볍게
    return (z // (RB * LB)).astype(np.uint8), (z // LB % RB).astype(np.uint8), (z % LB).astype(np.uint8), (c[z] / (k * k * H * W)).astype(np.float32)


def _less(h, bags):
    """색 분포 h에서 배낭의 것을 뺀다."""
    for g in bags:
        k, q = [(x[0].astype(np.int64) * RB + x[1]) * LB + x[2] for x in (h, g)]
        if not len(k) or not len(q):
            continue
        j = np.minimum(np.searchsorted(k, q), len(k) - 1)
        on = k[j] == q
        v = h[3].copy()
        np.subtract.at(v, j[on], g[3][on])
        h = (*h[:3], np.maximum(v, 0))
    return h


def _patch(lab, pts):
    """점들 둘레 색의 가운데값 (색상각, 진하기 비, 밝기)."""
    H, W = lab.shape[:2]
    v = [lab[int(y), int(x)] for x, y in pts if 0 <= x < W and 0 <= y < H]
    if not v:
        return None
    m = np.median(np.float32(v), 0)
    return float(np.degrees(np.arctan2(m[2], m[1])) % 360), float(np.hypot(m[1], m[2]) / max(3.0, m[0])), float(m[0])


def face_info(frame, L, lab=None):
    """얼굴 하나의 챙 선과, 챙 자리 색·볼 색 (모자를 썼는지 나중에 옷 색과 견준다)."""
    fh = np.ptp(L[OV][:, 1])
    x0, y0 = np.maximum(0, (L.min(0) - .5 * fh)).astype(int)
    x1, y1 = (L.max(0) + .5 * fh).astype(int)
    q = frame[y0:y1, x0:x1]
    if q.shape[0] < 8 or q.shape[1] < 8:
        return np.zeros(NS), None, None
    P = L - [x0, y0]
    g = cv2.GaussianBlur(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), max(.8, fh * .006))
    bl = brim(g, P)
    lb = cv2.GaussianBlur(lab_of(q), (0, 0), max(1.0, fh * .01))
    line = brim_line(P, bl, 0)
    up = [(x, y - d * fh) for x, y in line[8:-8:3] for d in (.03, .06, .09)]
    return bl, _patch(lb, up), _patch(lb, P[CHEEK])


class Scan:
    """소재 하나의 얼굴 자리와 색 분포. 화면 자리는 모두 재는 크기의 화소."""

    def __init__(self, n, size):
        self.ver, self.n, self.size = VER, int(n), (int(size[0]), int(size[1]))
        self.hist = {}               # 프레임 → 색 분포
        self.tracks = []             # [(처음, 끝, 윤곽점 [n,468,2], 챙 선 [n,NS], 챙 색, 볼 색)]
        self.still = False
        self.cuts = [0]              # 소재 안에서 화면이 바뀌는 자리
        self._F = {}

    def add(self, i, frame, faces):
        self.put(i, faces, self.measure(frame, faces))

    @staticmethod
    def measure(frame, faces):
        """화면 하나의 색 분포와 얼굴마다의 챙 선 (여러 코어에서 나눠 잰다)."""
        h = _hist(frame, faces, sum(np.ptp(L, 0).prod() for L in faces) < 40 * 40 * max(1, len(faces)))
        return h, [face_info(frame, L) for L in faces]

    def put(self, i, faces, got):
        self.hist[i], self._F[i] = got[0], list(zip(faces, got[1]))

    def finish(self, still=False):
        """얼굴마다 이어 붙이고, 빠진 프레임은 채우고, 흔들림을 줄인다."""
        self.still = still
        tr = []
        cut = np.array(self.cuts)
        for i in sorted(self._F):
            for L, inf in self._F[i]:
                c, s = L.mean(0), np.ptp(L, 0).max()
                b = None
                if not still:
                    b = next((t for t in tr if 0 < i - t["i"][-1] <= 6 and np.hypot(*(t["L"][-1].mean(0) - c)) < .5 * s
                              and not ((cut > t["i"][-1]) & (cut <= i)).any()), None)
                if b is None:
                    b = {"i": [], "L": [], "f": []}
                    tr.append(b)
                b["i"].append(i)
                b["L"].append(L)
                b["f"].append(inf)
        self.tracks = []
        for t in tr:
            i, m = np.array(t["i"]), len(t["i"])
            if m < 5 and not still:
                continue
            X = np.stack(t["L"]).reshape(m, -1)
            B = np.stack([f[0] for f in t["f"]])
            if still:
                self.tracks.append((int(i[0]), int(i[0]), X.reshape(m, 468, 2), B, *self._cols(t["f"])))
                continue
            a = np.arange(i[0], i[-1] + 1)
            X = np.stack([np.interp(a, i, X[:, k]) for k in range(X.shape[1])], 1)
            B = np.stack([np.interp(a, i, B[:, k]) for k in range(NS)], 1)
            X = gauss1(med1(X, 5), 1.2)
            B = gauss1(gauss1(med1(med1(B, 9).T, 5).T, 1.5).T, 1.0).T
            s0 = int(cut[cut <= i[0]].max())                                   # 화면 첫머리·끝에서 몇 장 못 찾은 것은 그 자리로 채운다
            s1 = int(min([c for c in cut if c > i[-1]], default=self.n)) - 1
            lo, hi = s0 if i[0] - s0 <= 6 else int(i[0]), s1 if s1 - i[-1] <= 6 else int(i[-1])
            pad = ((i[0] - lo, hi - i[-1]), (0, 0))
            X, B = np.pad(X, pad, mode="edge"), np.pad(B, pad, mode="edge")
            self.tracks.append((lo, hi, X.reshape(len(X), 468, 2).astype(np.float32), B.astype(np.float32), *self._cols(t["f"])))
        self._F = {}
        return self

    @staticmethod
    def _cols(f):
        u, c = [x[1] for x in f if x[1]], [x[2] for x in f if x[2]]
        md = lambda v: tuple(float(x) for x in np.median(np.float64(v), 0)) if v else None      # noqa: E731
        return md(u), md(c)

    def smooth(self, ix, v):
        """잰 값들(프레임 ix) → 모든 프레임의 값. 소재 안 화면 전환을 넘지 않게 토막마다 고르게."""
        v = np.asarray(v, np.float64)
        one = v.ndim == 1
        v = v[:, None] if one else v
        ix, out, e = np.asarray(ix), np.zeros((self.n, v.shape[1])), list(self.cuts) + [self.n]
        for a, b in zip(e, e[1:]):
            m = (ix >= a) & (ix < b)
            i, x = (ix[m], v[m]) if m.any() else (ix, v)
            y = np.stack([np.interp(np.arange(a, b), i, x[:, k]) for k in range(v.shape[1])], 1)
            out[a:b] = y if self.still else gauss1(med1(y, 9), 1.5)
        return out[:, 0] if one else out


def _follow(g0, g1, L, size):
    """화면 옆으로 나가 더 찾지 못하는 얼굴: 둘레의 움직임으로 이어 옮긴다."""
    W, H = size
    x0, y0 = L.min(0)
    fw, fh = np.ptp(L, 0)
    a0, a1, b0, b1 = int(max(0, x0 - .45 * fw)), int(min(W, x0 + 1.45 * fw)), int(max(0, y0 - .6 * fh)), int(min(H, y0 + 1.3 * fh))
    if x0 > W - 2 or x0 + fw < 2 or y0 > H - 2 or y0 + fh < 2 or a1 - a0 < 8 or b1 - b0 < 8:
        return None
    m = np.zeros((H, W), np.uint8)
    m[b0:b1, a0:a1] = 255
    p = cv2.goodFeaturesToTrack(g0, 200, .01, 6, mask=m)
    if p is None or len(p) < 9:
        return None
    n, st, _ = cv2.calcOpticalFlowPyrLK(g0, g1, p, None, winSize=(31, 31), maxLevel=4)
    ok = st[:, 0] == 1
    if ok.sum() < 6:
        return None
    M, _ = cv2.estimateAffinePartial2D(p[ok], n[ok], ransacReprojThreshold=3)
    return None if M is None else (L @ M[:, :2].T + M[:, 2]).astype(np.float32)


def _bright(frame):
    return cv2.convertScaleAbs(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), alpha=2.2)


def _changed(a, b):
    """다른 장면으로 바뀌었나. 번쩍임·밝아짐은 모양이 그대로라 바뀐 것으로 치지 않는다."""
    if float(np.abs(a - b).mean()) < 4:
        return False
    z = [(x - x.mean()) / (x.std() + 2) for x in (a, b)]
    return float((z[0] * z[1]).mean()) < .72


def scan(get, n, finder, tick=None):
    """소재 전체를 차례로 훑는다. get(i) → BGR 화면, finder: nfc.face.Faces."""
    from concurrent.futures import ThreadPoolExecutor
    s, prev, tiny, gone, g0, wait = None, [], None, [], None, []
    ex = ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1)))
    try:
        for i in range(n):
            if tick:
                tick(i / max(1, n))
            f = _fit(get(i))
            if s is None:
                s = Scan(n, (f.shape[1], f.shape[0]))
            W, H = s.size
            t = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (48, 27), interpolation=cv2.INTER_AREA).astype(np.float32)
            new = tiny is not None and _changed(tiny, t)
            tiny = t
            if new:
                s.cuts.append(i)
                prev, gone = [], []
            old = prev
            faces = finder.find(f, prev, search=i % 6 == 0 or new or i - s.cuts[-1] < 3)
            gray = _bright(f)
            far = lambda L, o: np.hypot(*(L.mean(0) - o.mean(0))) > .35 * np.ptp(L, 0).max()        # noqa: E731
            gone = [L for L in gone + [o for o in old if o[:, 0].max() > W - 60 or o[:, 0].min() < 60 or o[:, 1].max() > H - 30]
                    if all(far(L, q) for q in faces)]
            moved = [_follow(g0, gray, L, s.size) for L in gone] if gone else []
            gone = [m for m in moved if m is not None]
            g0 = gray
            allf = faces + gone
            wait.append((i, allf, ex.submit(s.measure, f, allf)))
            while len(wait) > 8 or (wait and wait[0][2].done()):          # 화면을 너무 많이 쥐고 있지 않게
                j, L, w = wait.pop(0)
                s.put(j, L, w.result())
            prev = faces
        for j, L, w in wait:
            s.put(j, L, w.result())
    finally:
        ex.shutdown(cancel_futures=True)
    return s.finish()


def scan_still(frames, at, finder):
    """미리보기용: 고르게 뽑은 몇 장의 색 분포 + 보여 줄 화면(at)의 얼굴. frames: {프레임: 화면}."""
    s = None
    for i, f in frames.items():
        f = _fit(f)
        s = s or Scan(max(frames) + 1, (f.shape[1], f.shape[0]))
        faces = finder.find(f, search=True) if i in at else []
        s.add(i, f, faces)
    return s.finish(still=True)


# ── 옷 고르기 (클릭) ──────────────────────────────────────

def _show(m):
    """화면의 색 조각에 보일 색 (BGR 0~1). 어두운 장면의 옷은 색을 알아보게 밝기만 올린다."""
    m = np.float32(m) * max(1.0, 42.0 / max(float(m[0]), 3.0))
    return cv2.cvtColor(m.reshape(1, 1, 3), cv2.COLOR_LAB2BGR)[0, 0]


def pick(frame, x, y):
    """클릭한 자리(0~1)의 옷 색 → {"hue","ratio","l","rgb"}. 바탕 무늬에 흔들리지 않게 둘레에서 비슷한 색만 모은다."""
    f = _fit(frame)
    H, W = f.shape[:2]
    lab = cv2.GaussianBlur(lab_of(f), (0, 0), 1.5)
    px, py = int(np.clip(x * W, 0, W - 1)), int(np.clip(y * H, 0, H - 1))
    c = np.median(lab[max(0, py - 3):py + 4, max(0, px - 3):px + 4].reshape(-1, 3), 0)
    R = int(W * .05)                                     # 누른 자리와 이어진, 비슷한 색의 천에서 가운데값을 낸다
    x0, y0 = max(0, px - R), max(0, py - R)
    q = lab[y0:py + R + 1, x0:px + R + 1]
    n = lambda v: v[..., 1:] / np.maximum(v[..., :1], 3)      # noqa: E731
    ok = (np.linalg.norm(n(q) - n(c), axis=2) < .13) & (np.abs(q[..., 0] - c[0]) < 16)
    ok[py - y0, px - x0] = True
    _, lb = cv2.connectedComponents(ok.astype(np.uint8))
    m = np.median(q[lb == lb[py - y0, px - x0]], 0)
    bgr = _show(m)
    return {"hue": round(float(np.degrees(np.arctan2(m[2], m[1])) % 360), 2), "ratio": round(float(np.hypot(m[1], m[2]) / max(3.0, m[0])), 4),
            "l": round(float(m[0]), 1), "rgb": [int(round(float(np.clip(v, 0, 1)) * 255)) for v in bgr[::-1]]}


def _one_cloth(w, x, y):
    """누른 옷 한 벌 (이어진 자리). 끈·주름에 끊긴 곳은 이어서 본다."""
    H, W = w.shape
    m = (w > .6).astype(np.uint8)
    g = max(3, int(W * .012)) | 1
    _, lb = cv2.connectedComponents(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((g, g), np.uint8)))
    px, py = int(np.clip(x * W, 0, W - 1)), int(np.clip(y * H, 0, H - 1))
    R = max(2, int(W * .01))
    near = lb[max(0, py - R):py + R + 1, max(0, px - R):px + R + 1]
    near = near[near > 0]
    if not len(near):
        return np.zeros_like(m)
    return ((lb == np.bincount(near).argmax()) & (m > 0)).astype(np.uint8)


# ── 옷에 붙은 다른 천 (배낭·끈) 가려내기 (중간본 51) ─────────
# 옷과 색이 비슷한 배낭은 옷 자리에 함께 잡혀, 기준 옷 색이 배낭 쪽으로 밀렸다 (scene4: 옷 72도 · 배낭 91도 → 86도로 잼).
# 빛은 색상각을 조금밖에 못 바꾸므로 색상각이 다른 큰 한 덩어리를 '다른 천'으로 보고, 경계는 실제 윤곽에 맞춘다.
PW = 640                      # 가려낼 때 보는 크기 (가로)
OTHER = {"dh": 10.0, "dp": 1.6, "solid": .8, "tan": .045, "light": 1.7, "touch": .45, "share": (.08, .75)}
# 색상각 차이 · 두 무리가 갈라진 정도 · 한 덩어리로 모인 정도 · 색 차이의 크기 · 밝기 비(넘으면 햇빛과 그늘) · 둘레가 옷에 닿은 비율 · 차지하는 몫


def _soft(frame, m):
    """옷 자리 안에서만 흐린 색 (바깥 색이 섞이지 않게) → (작은 Lab, 작은 옷 자리, 색 비, 밝기)."""
    H, W = frame.shape[:2]
    h = int(round(H * PW / W))
    L = lab_of(cv2.resize(frame, (PW, h), interpolation=cv2.INTER_AREA))
    m = cv2.resize(m.astype(np.uint8), (PW, h), interpolation=cv2.INTER_NEAREST) > 0
    f = m.astype(np.float32)
    z = np.maximum(cv2.GaussianBlur(f, (0, 0), 3.5), 1e-3)
    g = [cv2.GaussianBlur(L[..., i] * f, (0, 0), 3.5) / z for i in range(3)]
    return L, m, np.dstack([g[1], g[2]]) / np.maximum(g[0], 3)[..., None], g[0]


def _contour(L, m, z, sure=None):
    """다른 천 자리 z의 경계를 실제 윤곽에 맞춘다 (색은 많이, 밝기는 덜 본다). sure: 틀림없이 다른 천인 화소만."""
    G = np.dstack([L[..., 0] * 1.2, 128 + L[..., 1] * 6, 128 + L[..., 2] * 6]).clip(0, 255).astype(np.uint8)
    u = z.astype(np.uint8)
    B = np.full(m.shape, cv2.GC_BGD, np.uint8)
    B[m & (cv2.dilate(u, np.ones((13, 13), np.uint8)) > 0)] = cv2.GC_PR_BGD
    B[m & z] = cv2.GC_PR_FGD
    B[m & (cv2.erode(u, np.ones((9, 9), np.uint8)) > 0) & (sure if sure is not None else True)] = cv2.GC_FGD
    if not (B == cv2.GC_FGD).any() or not (m & (B == cv2.GC_BGD)).any():
        return z
    cv2.setRNGSeed(5)
    try:
        cv2.grabCut(G, B, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return z
    return ((B == cv2.GC_FGD) | (B == cv2.GC_PR_FGD)) & m


def _lump(z, at=None):
    """가장 큰(또는 at을 품은) 한 덩어리 → (자리, 전체에서 차지하는 몫)."""
    z = cv2.morphologyEx(z.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    k, lb, st, _ = cv2.connectedComponentsWithStats(z)
    if k < 2:
        return None, 0.0
    if at is not None:
        q = lb[max(0, at[1] - 6):at[1] + 7, max(0, at[0] - 6):at[0] + 7]
        q = q[q > 0]
        if not len(q):
            return None, 0.0
        j = int(np.bincount(q).argmax())
    else:
        j = 1 + int(np.argmax(st[1:, 4]))
    return lb == j, st[j, 4] / max(1, int(z.sum()))


def _up(z, shape):
    return cv2.resize(z.astype(np.float32), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR) > .5


def _split(q, n, lm):
    """옷 자리 q를 색상각으로 두 무리로 나눠, 한 덩어리로 모인 쪽을 찾는다 → (자리, 색상각 차이, 갈라진 정도, 모인 정도, 틀림없는 화소) 또는 None."""
    core = (cv2.erode(q.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (lm > 5)
    if core.sum() < 1200:
        return None
    c = np.median(n[core], 0)
    r = float(np.hypot(*c))
    if r < .03:
        return None
    u = c / r
    ang = np.degrees(np.arctan2(n @ np.array([-u[1], u[0]]), n @ u)).astype(np.float32)
    X = ang[core]
    X = np.clip(X, *np.percentile(X, [2, 98])).astype(np.float32).reshape(-1, 1)
    cv2.setRNGSeed(5)
    _, _, C = cv2.kmeans(X, 2, None, (3, 60, 1e-3), 4, cv2.KMEANS_PP_CENTERS)
    C = np.sort(C[:, 0])
    f = q.astype(np.float32)
    t = np.clip((ang - C[0]) / max(float(C[1] - C[0]), 1e-3), -1, 2) * f
    t = cv2.GaussianBlur(t, (0, 0), 4) / np.maximum(cv2.GaussianBlur(f, (0, 0), 4), 1e-3)
    best = None
    hi = q & (t > .55)
    for z in (hi, q & (t < .45)):
        a, solid = _lump(z)
        if a is None or (q & ~a).sum() < 600:
            continue
        b = q & ~a
        dh = abs(float(np.median(ang[a]) - np.median(ang[b])))
        dp = dh / max(1e-3, float(np.hypot(np.std(ang[a]), np.std(ang[b]))))
        if best is None or dp * solid > best[0]:
            best = (dp * solid, a, dh, dp, solid, t > .8 if z is hi else t < .2)
    if best is None:
        return None
    return best[1:]


def other_cloth(frame, m):
    """옷 한 벌로 잡힌 자리 m에 섞인 다른 천(배낭) 자리. 확실하지 않으면 None (옷을 잘못 빼느니 두고, 사용자가 클릭해서 뺀다)."""
    L, q, n, lm = _soft(frame, m)
    got = _split(q, n, lm)
    if got is None:
        return None
    a, dh, dp, solid, sure = got
    T = OTHER
    share = float(a.sum()) / max(1, int(q.sum()))
    if dh < T["dh"] or dp < T["dp"] or solid < T["solid"] or not T["share"][0] < share < T["share"][1]:
        return None
    if float(np.median(np.hypot(n[..., 0], n[..., 1])[q])) * np.sin(np.radians(min(dh, 90))) < T["tan"]:
        return None
    a, _ = _lump(_contour(L, q, a, sure))
    if a is None:
        return None
    b = q & ~a
    if a.sum() < 300 or b.sum() < 600:
        return None
    k = float(np.median(L[a][:, 0]) / max(1.0, np.median(L[b][:, 0])))
    d = cv2.distanceTransform(1 - a.astype(np.uint8), cv2.DIST_L2, 5)
    rim = (d > 0) & (d < 4)
    if not 1 / T["light"] < k < T["light"] or (rim & b).sum() < T["touch"] * rim.sum():
        return None
    return _up(a, frame.shape)


def piece(frame, m, x, y, cloth):
    """사용자가 뺄 곳으로 누른 (x, y)의 천 한 장 (배낭 등). 가를 수 없으면 None.
    먼저 색상각으로 갈라지는 큰 덩어리를 찾아 그 안을 눌렀으면 그것 전체 (사용자가 짚었으니 기준은 느슨하게),
    아니면 누른 곳의 색과 옷 색(cloth: 색상각·비) 가운데 누른 곳에 가까운, 가까이 이어진 자리."""
    L, q, n, lm = _soft(frame, m)
    h = q.shape[0]
    px, py = int(np.clip(x * PW, 0, PW - 1)), int(np.clip(y * h, 0, h - 1))
    got = _split(q, n, lm)
    if got is not None:
        z, dh, dp, solid, sure = got
        if (dh >= 4 and dp >= .9 or dh >= 2 and dp >= 3) and solid >= .65 and z.sum() < .75 * q.sum():
            c, _ = cv2.findContours(z.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            hull = cv2.convexHull(max(c, key=cv2.contourArea))
            if cv2.pointPolygonTest(hull, (float(px), float(py)), True) > -4:
                k, _ = _lump(_contour(L, q, z, sure))
                if k is not None:
                    return _fill(k, frame.shape)
    S = (slice(max(0, py - 9), py + 10), slice(max(0, px - 9), px + 10))
    if q[S].sum() < 40:
        return None
    a = np.median(n[S][q[S]], 0)
    th = np.radians(cloth["hue"])
    b = cloth["ratio"] * np.array([np.cos(th), np.sin(th)])
    v = a - b
    D = float(np.hypot(*v))
    if D < .02:
        return None
    f = q.astype(np.float32)
    t = np.clip((n - b) @ (v / D) / D, -1, 2).astype(np.float32) * f
    t = cv2.GaussianBlur(t, (0, 0), 3) / np.maximum(cv2.GaussianBlur(f, (0, 0), 3), 1e-3)
    yy, xx = np.mgrid[:h, :PW]
    z, _ = _lump(q & (t > .5) & (np.hypot(xx - px, yy - py) < .11 * PW), (px, py))
    if z is None or z.sum() < 120 or z.sum() > .8 * q.sum():
        return None
    k, lb = cv2.connectedComponents(_contour(L, q, z).astype(np.uint8))             # 누른 곳과 이어진 것만
    g = lb[S][lb[S] > 0]
    return _fill(lb == np.bincount(g).argmax(), frame.shape) if len(g) else None


def _fill(z, shape):
    """버클·끈 구멍을 메우고 원래 크기로."""
    z = cv2.morphologyEx(z.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    c, _ = cv2.findContours(z, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(z, c, -1, 1, -1)
    return _up(z > 0, shape)


def _tint(lab, z):
    """자리 z의 색 (색상각, 진하기 비)."""
    X = np.median(lab[z], 0)
    return float(np.degrees(np.arctan2(X[2], X[1]))), float(np.hypot(X[1], X[2]) / max(float(X[0]), 3))


def _kin(lab, w, m, c, off):
    """총·끈에 끊긴 같은 옷의 다른 조각(반대쪽 소매 등): 가깝고, 옷 색 c와 비슷한 곳이 많은 것만 → 조각들."""
    H, W = m.shape
    k, lb, st, _ = cv2.connectedComponentsWithStats((w > .4).astype(np.uint8))
    if k < 3 or not m.any():
        return []
    near = np.abs(hdiff(np.degrees(np.arctan2(lab[..., 2], lab[..., 1])), c["hue"])) < 13
    near &= np.abs(np.log(np.maximum(np.hypot(lab[..., 1], lab[..., 2]) / np.maximum(lab[..., 0], 3), 1e-3) / max(c["ratio"], 1e-3))) < .55
    veto = _tint(lab, off)[0] if off.any() else None         # 이미 뺀 천(배낭)에 더 가까운 조각은 넣지 않는다
    n0, seen, out, left = int(m.sum()), m.copy(), [], set(range(1, k))
    while True:                                              # 붙인 조각에서 다시 가까운 조각으로
        d, add = cv2.distanceTransform(1 - seen, cv2.DIST_L2, 5), False
        for j in sorted(left):
            z = lb == j
            if st[j, 4] < max(400, .03 * n0) or (m[z] > 0).mean() > .5 or near[z].mean() < .35:
                left.discard(j)
            elif d[z].min() < .07 * W:
                left.discard(j)
                h = _tint(lab, z)[0]
                if veto is None or abs(hdiff(h, c["hue"])) < abs(hdiff(h, veto)):
                    seen[z], add = 1, True
                    out.append(z)
        if not add:
            return out


def garment(frame, find, x, y, outs=(), auto=True):
    """기준 화면에서 누른 옷 한 벌과 그 색 (중간본 51): 배낭처럼 색이 다른 천은 빼고 잰다.
    find(색) → 그 색의 옷 자리(0~1). outs: 사용자가 뺀 곳 [(x, y), …]. auto: 다른 천을 스스로 빼기.
    → (색(curve까지), 옷 자리 0/1, 뺀 자리 0/1, 스스로 뺀 것이 있는지)"""
    f = _fit(frame)
    H, W = f.shape[:2]
    c = pick(f, x, y)
    px, py = int(np.clip(x * W, 0, W - 1)), int(np.clip(y * H, 0, H - 1))
    lab = cv2.GaussianBlur(lab_of(f), (0, 0), 3.0)
    off, found = np.zeros((H, W), bool), False
    grow = lambda z: cv2.dilate(z.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0       # noqa: E731
    for turn in range(2):                                    # 두 번째는 옷만 잰 색으로 (처음엔 누른 자리 색이라 반대쪽 소매가 빠지기도 한다)
        w = find(c)
        if w.shape[:2] != (H, W):
            w = cv2.resize(w, (W, H), interpolation=cv2.INTER_AREA)
        w = w * (1 - off)
        m = _one_cloth(w, x, y)
        z = other_cloth(f, m) if auto and m.any() else None
        if z is not None:
            if z[max(0, py - 4):py + 5, max(0, px - 4):px + 5].mean() > .5:              # 배낭을 누른 것: 배낭이 고른 천
                z = (m > 0) & ~z
            off, found = off | grow(z), True
            m = ((m > 0) & ~off).astype(np.uint8)
        if not m.any():
            break
        c = refine(f, w, x, y, c, m)
    if not m.any():
        c = pick(f, x, y)
        w = find(c)
        m = _one_cloth(cv2.resize(w, (W, H), interpolation=cv2.INTER_AREA) if w.shape[:2] != (H, W) else w, x, y)
        return refine(f, w, x, y, c), m, np.zeros((H, W), np.uint8), False
    if auto:
        for q in _kin(lab, w * (1 - off), m, c, off):        # 다른 조각에도 배낭이 섞여 있을 수 있어 조각마다 가려낸다
            z = other_cloth(f, q.astype(np.uint8))
            if z is not None:
                r = q & ~z
                if abs(hdiff(_tint(lab, z)[0], c["hue"])) < abs(hdiff(_tint(lab, r)[0], c["hue"])):
                    z, r = r, z
                off, q, found = off | grow(z), r, True
            m[q & ~off] = 1
        m[off] = 0
    for ox, oy in outs:
        z = piece(f, m, ox, oy, c)
        if z is None:                                        # 색으로 못 가르면 누른 둘레만
            z = np.zeros((H, W), np.uint8)
            cv2.circle(z, (int(ox * W), int(oy * H)), int(W * .03), 1, -1)
        off |= grow(z)
        k = (m > 0) & ~off
        if k.sum() < 300:
            raise ValueError("이곳을 빼면 색을 잴 옷이 남지 않습니다")
        m = k.astype(np.uint8)
    return refine(f, w, x, y, c, m), m, off.astype(np.uint8), found


def refine(frame, w, x, y, c, m=None):
    """클릭한 색을 그 옷 전체에서 다시 잰다 (누른 자리의 밝기·주름에 따라 색이 달라지지 않게).
    curve: 옷 안의 밝기 순위(Q)마다 [밝기, a, b] — 그늘과 빛 받는 곳의 색이 다른 것까지. m: 잴 자리를 이미 알면 그것."""
    f = _fit(frame)
    H, W = f.shape[:2]
    if w.shape[:2] != (H, W):
        w = cv2.resize(w, (W, H), interpolation=cv2.INTER_AREA)
    lab = cv2.GaussianBlur(lab_of(f), (0, 0), 1.2)
    m = _one_cloth(w, x, y) if m is None else m
    e = cv2.erode(m, np.ones((5, 5), np.uint8))
    m = e if e.sum() > 1500 else m
    X = lab[m > 0]
    X = X[X[:, 0] > 4]
    if len(X) < 300:
        L = np.linspace(.6, 1.5, len(Q)) * max(c["l"], 4)
        ab = c["ratio"] * L[:, None] * np.array([np.cos(np.radians(c["hue"])), np.sin(np.radians(c["hue"]))])
        return dict(c, curve=np.round(np.c_[L, ab], 2).tolist())
    Lq = np.percentile(X[:, 0], Q)
    ab = np.array([np.median(X[np.abs(X[:, 0] - v) < max(.8, .05 * v)][:, 1:], 0) for v in Lq])
    ab = gauss1(ab, 1.2)
    ll, (ma, mb) = float(np.median(X[:, 0])), np.median(X[:, 1:], 0)
    bgr = _show([ll, ma, mb])
    return {"hue": round(float(np.degrees(np.arctan2(mb, ma)) % 360), 2), "ratio": round(float(np.hypot(ma, mb) / max(ll, 3)), 4), "l": round(ll, 1),
            "rgb": [int(round(float(np.clip(v, 0, 1)) * 255)) for v in bgr[::-1]], "curve": np.round(np.c_[Lq, ab], 2).tolist()}


def gauge(frame, w, dst):
    """바꾼 화면의 옷(w)을 기준 옷(dst)과 견주어 잰다 (중간본 51) →
    {"hue": 색상각 차이(도), "k": 진하기 몇 배, "light": 밝기 몇 배, "d": 색 거리(같은 밝기로 맞춘 a·b)} 또는 None.
    밝기 순위마다 견주므로 그늘은 그늘끼리, 빛 받는 곳은 빛 받는 곳끼리 본다."""
    f = _fit(frame)
    H, W = f.shape[:2]
    if w is None:
        return None
    if w.shape[:2] != (H, W):
        w = cv2.resize(w, (W, H), interpolation=cv2.INTER_AREA)
    m = cv2.erode((w > .75).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if m.sum() < 400:
        m = w > .6
    X = cv2.GaussianBlur(lab_of(f), (0, 0), 1.2)[m]
    X = X[X[:, 0] > 4]
    if len(X) < 200:
        return None
    if dst.get("curve"):
        R = np.array(dst["curve"], np.float64)
    else:
        R = np.linspace(.6, 1.5, len(Q)) * max(dst["l"], 4)
        R = np.c_[R, dst["ratio"] * R * np.cos(np.radians(dst["hue"])), dst["ratio"] * R * np.sin(np.radians(dst["hue"]))]
    Lq = np.percentile(X[:, 0], Q)
    ab = np.array([np.median(X[np.abs(X[:, 0] - v) < max(.8, .05 * v)][:, 1:], 0) for v in Lq])
    j = slice(2, -2)                                         # 맨 어두운·밝은 끝은 잡음이 많다
    A, B = ab[j] / Lq[j, None], R[j, 1:] / np.maximum(R[j, :1], 1)
    za, zb = (A[:, 0] + 1j * A[:, 1]), (B[:, 0] + 1j * B[:, 1])
    rot = np.angle(np.sum(za * np.conj(zb)))
    return {"hue": round(float(np.degrees(rot)), 1), "k": round(float(np.abs(za).mean() / max(1e-3, np.abs(zb).mean())), 3),
            "light": round(float(np.median(Lq) / max(1.0, np.median(R[:, 0]))), 3), "d": round(float(np.mean(np.abs(za - zb) * R[j, 0])), 2)}


COLOR_NAMES = ((20, "붉은색"), (45, "붉은 갈색"), (68, "갈색"), (88, "누런 카키"), (112, "올리브"), (165, "녹색"), (215, "청록"), (290, "파란색"), (330, "보라색"), (361, "붉은색"))


def color_name(c):
    if c["ratio"] < MIN_RATIO:
        return "검은색" if c["l"] < 18 else "흰색" if c["l"] > 75 else "회색"
    n = next(t for h, t in COLOR_NAMES if c["hue"] < h)
    if 45 <= c["hue"] < 112 and c["ratio"] < .30:
        n = "회갈색" if c["hue"] < 75 else "회색 올리브"
    return n


# ── 2. 바꿀 만큼 정하기 ───────────────────────────────────

class Plan:
    """고른 옷 색(src)과 바꿀 색(dst)으로 프레임마다 쓸 값을 정한다. skips: 빼기 자리 (Skip들), adds: 더 넣은 색 (add_of),
    bags: 옷과 따로 칠할 배낭 (Bag들, 중간본 52)."""

    def __init__(self, sc, src, dst, skips=(), adds=(), bags=()):
        self.sc, self.src, self.dst, self.skips, self.adds, self.bags = sc, dict(src), dict(dst), list(skips), list(adds), list(bags)
        ix = np.array(sorted(sc.hist))
        D = [_less(sc.hist[i], [b.H[i] for b in self.bags if int(i) in b.H]) for i in ix]          # 배낭을 따로 맞추면 옷 색을 잴 때 배낭을 뺀다
        hc, rc = float(src["hue"]), float(src["ratio"])
        hb = (np.arange(HB) + .5) * HSTEP
        rb = (np.arange(RB) + .5) * RMAX / RB
        hh, rr, A, ok, sel = [np.zeros(len(D)) for _ in range(3)] + [np.zeros(len(D), bool), None]
        for _ in range(6 if self.bags else 2):                       # 고른 색 둘레 → 이 영상의 옷 색 둘레로 한 번 더 (배낭을 뺐으면 섞여 밀린 만큼 돌아올 때까지)
            dh = hdiff(hb, hc)
            wh, wr = (dh > -17) & (dh < 26), (rb > .55 * rc) & (rb < 2.0 * rc)
            od = np.argsort(dh)
            now = []
            for j, (a, b, l, v) in enumerate(D):
                m = wh[a] & wr[b]
                now.append((a[m], b[m], l[m], v[m]))
                A[j] = v[m].sum()
                ok[j] = A[j] > 7e-5
                if ok[j]:
                    hh[j] = self._med(dh[od], np.bincount(a[m], v[m], HB)[od]) + hc
                    rr[j] = self._med(rb, np.bincount(b[m], v[m], RB))
            sel = now
            if not ok.any():
                break
            top = np.argsort(np.where(ok, A, -1))[::-1][:max(1, int(np.ceil(ok.sum() * .35)))]   # 옷이 크게 보이는 장면을 기준으로
            hc2, rc2 = float(np.median(hh[top])), float(np.median(rr[top]))
            if abs(hdiff(hc2, src["hue"])) > 14 or not .5 < rc2 / src["ratio"] < 1.9:
                break
            hc, rc = hc2, rc2
        self.found = bool(ok.any())
        if self.found:
            self.hm, self.rm = sc.smooth(ix[ok], hh[ok]), sc.smooth(ix[ok], rr[ok])
            self.area = sc.smooth(ix, A)
        else:
            self.hm, self.rm, self.area = np.full(sc.n, hc), np.full(sc.n, rc), np.zeros(sc.n)
        self.hc, self.rc = hc, rc
        self.big = float(np.median(np.sort(A)[-max(1, len(A) // 2):])) if len(A) else 0.0          # 옷이 차지하는 넓이 (화면 비율)
        px = sc.size[0] * sc.size[1]
        self.sig = np.clip(np.sqrt(np.maximum(self.area * px, 1)) / 200, .7, 2.2)
        self.caps = [self._cap(t) for t in sc.tracks]
        self.curve = np.array(dst["curve"], np.float64) if self.found and dst.get("curve") else None
        if self.curve is not None:
            self._ranks(ix, sel, ok, top, hb, rb)

    def _ranks(self, ix, sel, ok, top, hb, rb):
        """바꿀 옷도 밝기 순위마다 잰다: 프레임마다의 순위별 밝기(rk)와, 옷이 크게 보이는 장면의 순위별 색(own)."""
        lb = (np.arange(LB) + .5) * LSTEP

        def quant(l, v):
            c = np.cumsum(np.bincount(l, v, LB))
            return np.interp(Q / 100 * c[-1], np.concatenate([[0], c]) + np.arange(LB + 1) * 1e-12, np.arange(LB + 1) * LSTEP)
        self.rk = self.sc.smooth(ix[ok], [quant(sel[j][2], sel[j][3]) for j in np.nonzero(ok)[0]])
        a, b, l, v = [np.concatenate([sel[j][k] for j in top]) for k in range(4)]
        lq = quant(l, v)
        C = rb[b] * lb[l]
        x, y = C * np.cos(np.radians(hb[a])), C * np.sin(np.radians(hb[a]))
        own = []
        for q in lq:
            w = v * np.exp(-.5 * ((lb[l] - q) / max(1.2, .06 * q)) ** 2)
            own.append((q, np.average(x, weights=w), np.average(y, weights=w)))
        self.own = np.array(own)
        self.own[:, 1:] = gauss1(self.own[:, 1:], 1.2)
        self.Lt, self.L0 = float(np.interp(50, Q, lq)), float(np.interp(50, Q, self.curve[:, 0]))

    def darken(self, bright):
        """옷 밝기를 몇 배로 (bright 0=원래 그대로, 1=기준만큼)."""
        return float(np.clip((self.L0 / max(self.Lt, 1)) ** float(bright), .4, 1.8))

    @staticmethod
    def _med(v, w):
        c = np.cumsum(w)
        if c[-1] <= 0:
            return np.nan
        i = int(np.searchsorted(c, c[-1] / 2))
        p = c[i - 1] if i else 0.0
        st = v[1] - v[0]
        return v[i] + st * ((c[-1] / 2 - p) / max(w[i], 1e-9) - .5)

    def _cap(self, t):
        """챙 자리가 볼보다 옷에 가까운 색이면 모자를 쓴 것."""
        u, c = t[4], t[5]
        if not u or not c:
            return False
        d = lambda h, r: np.hypot(hdiff(u[0], h) / 14, (u[1] - r) / .16)      # noqa: E731
        return bool(d(self.hc, self.rc) < d(c[0], c[1]))

    def scale(self, mult=1.0):
        return float(self.dst["ratio"]) * mult / max(self.rc, 1e-3)

    # ── 3. 입히기 ──
    def _weight(self, h, r, l, hm, rm):
        dh = hdiff(h, hm)
        e = min(22.0, max(0.0, float(np.degrees(.035 / max(rm, .02))) - 4.5))               # 옅은 색일수록 색상각이 흔들리므로 넓게
        lo, hi = ((-17, -9), (26, 42)) if 20 < hm < 120 else ((-34, -20), (20, 34))       # 살색 쪽은 좁게
        w = ss(dh, lo[0] - e, lo[1] - e) * (1 - ss(dh, hi[0] + e, hi[1] + e)) * ss(r, rm * .30, rm * .55)
        if rm < .30:                                          # 회색에 가까운 옷: 색상각 말고 색 자체의 거리로도
            t = np.radians(dh)
            d = np.hypot(r * np.cos(t) - rm, r * np.sin(t))
            w = np.maximum(w * (1 - ss(d, .11, .18)), 1 - ss(d, max(.03, rm * .45), max(.05, rm * .85)))
        for x in self.adds:                                   # 더 넣은 색 (그늘진 소매처럼 같은 옷인데 색이 많이 다른 곳)
            d2, r2 = hdiff(h, hm + x["dh"]), rm * x["k"]
            w = np.maximum(w, ss(d2, -20, -11) * (1 - ss(d2, 11, 20)) * ss(r, r2 * .5, r2 * .7) * (1 - ss(r, r2 * 1.35, r2 * 1.7)))
        return (w * ss(l, 2, 5)).astype(np.float32)

    def add_of(self, c, f):
        """더 넣을 색(클릭한 자리의 색) → 이 옷 색과의 차이로 적는다."""
        f = int(np.clip(f, 0, self.sc.n - 1))
        return {"dh": round(float(hdiff(c["hue"], self.hm[f])), 2), "k": round(float(c["ratio"]) / max(float(self.rm[f]), 1e-3), 3)}

    def mask(self, bgr, f, lab=None):
        """옷 자리 0~1 (화면 크기 그대로). lab: 화면의 Lab (있으면 다시 계산하지 않음)."""
        f = int(np.clip(f, 0, self.sc.n - 1))
        H, W = bgr.shape[:2]
        k = W / self.sc.size[0]                               # 화면 화소 / 재는 화소
        sg, hm, rm = float(self.sig[f]) * k, float(self.hm[f]), float(self.rm[f])
        lab = lab_of(bgr) if lab is None else lab
        q = 2 if sg > 1.15 else 1                              # 옷이 크면 반 크기로 찾고 경계만 원래 크기로 맞춘다
        sm = cv2.resize(lab, (W // q, H // q), interpolation=cv2.INTER_AREA) if q > 1 else lab
        dim = float(np.clip(.34 / max(rm, .02), 1.0, 2.6))       # 회색에 가까운 옷은 색 알갱이에 흔들리므로 더 흐리게 해서 본다
        h, r, l = feats(sm, sg / q * dim)
        w = self._weight(h, r, l, hm, rm)
        el = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))      # noqa: E731
        if sg / k > 1.2:
            w = cv2.morphologyEx(w, cv2.MORPH_OPEN, np.ones((3, 3) if q > 1 else (5, 5)))
            w = cv2.morphologyEx(w, cv2.MORPH_CLOSE, el(7 if q > 1 else 15))
        w = cv2.dilate(w, np.ones((3, 3))) if q == 1 else w
        # 밝기를 따라가는 필터 (계수를 작은 크기에서 구해 키운다)
        R = max(1, int(round(max(2, sg * 3) / q)))
        I = sm[..., 0] * .01
        bx = lambda x: cv2.boxFilter(x, -1, (2 * R + 1,) * 2)      # noqa: E731
        mi, mp = bx(I), bx(w)
        a = (bx(I * w) - mi * mp) / (bx(I * I) - mi * mi + 1e-4)
        A, B = bx(a), bx(mp - a * mi)
        if q > 1:
            A, B = [cv2.resize(x, (W, H), interpolation=cv2.INTER_LINEAR) for x in (A, B)]
        w = cv2.min(cv2.max(cv2.multiply(A, lab[..., 0], scale=.01) + B, 0.0), 1.0)
        if abs(hdiff(self.dst["hue"], hm)) > 28:              # 색을 많이 돌릴 때: 옷 위의 가는 장식 줄(빨간 파이핑 등)이 엉뚱한 색이 되지 않게
            h1, r1, _ = feats(lab, .6 * k)
            w *= (1 - ss(np.abs(hdiff(h1, hm)), 42, 62) * ss(r1, .10, .17)).astype(np.float32)
        for (a0, a1, X, bl, *_), cap in zip(self.sc.tracks, self.caps):
            if a0 <= f <= a1:
                self._face(w, X[f - a0] * k, bl[f - a0], cap, (W, H), h, r, hm, rm, q, k)
        for s in self.skips:
            s.cut(w, f, k, bgr)
        return w

    def _face(self, w, L, bl, cap, size, h, r, hm, rm, q, k):
        z = face_zone(L, bl, size, cap)
        if z is None:
            return
        x0, y0, Z = z
        H, W = Z.shape
        ov = L[OV]
        fx0, fw, out = ov[:, 0].min(), np.ptp(ov[:, 0]), L[:, 0].max() > size[0] or L[:, 0].min() < 0
        if cap and (fw < 300 * k or out):                      # 작은 옆얼굴: 윤곽이 귀덮개까지 덮으므로 양옆에서는 천 색이면 옷으로
            s = (slice(y0 // q, (y0 + H + q - 1) // q), slice(x0 // q, (x0 + W + q - 1) // q))
            cl = (ss(hdiff(h[s], hm), -9, -3) * ss(r[s], rm * .72, rm * .86)).astype(np.float32)
            cl = cv2.resize(cv2.GaussianBlur(cl, (0, 0), .8), (W, H), interpolation=cv2.INTER_LINEAR)
            if out:
                cl = cv2.morphologyEx(cl, cv2.MORPH_CLOSE, np.ones((max(3, int(17 * k)),) * 2))
            xx = (np.arange(W, dtype=np.float32) + x0 - fx0) / fw
            yy = (np.arange(H, dtype=np.float32) + y0 - L[BROW][:, 1].mean()) / np.ptp(ov[:, 1])
            side = np.maximum(1 - ss(xx, .2, .32), ss(xx, .68, .8))[None]
            cl = (cl * np.maximum(side, (1 - ss(yy, .08, .16))[:, None])).astype(np.float32)
            Z = Z * (1 - cl * self._joined(cl, Z, w[y0:y0 + H, x0:x0 + W]))
        w[y0:y0 + H, x0:x0 + W] *= 1 - Z

    def _settle(self, f, c, s, k, after):
        """뒤에 걸리는 색감 맞춤(after)이 옷 색을 미는 만큼 미리 반대로: 다 걸린 뒤의 색상·진하기가 원하는 옷 색이 되게.
        (컷 연결의 색감 맞춤은 갈색 옷끼리 맞춘 것이라, 이미 색을 맞춘 옷에 또 걸리면 한쪽으로 밀린다)"""
        L = np.maximum(self.rk[f], 1.0)
        z = (self.own[:, 1] + 1j * self.own[:, 2]) * np.exp(1j * np.radians(self.hm[f] - self.hc))
        want = z * (c + 1j * s)
        now, lo = want.copy(), L * k
        n = len(Q)
        for _ in range(5):
            P = np.repeat(np.stack([lo, now.real, now.imag], 1)[None], 48, 0).astype(np.float32)
            im = np.repeat(cv2.cvtColor(P, cv2.COLOR_LAB2BGR), 24, 1) * 255 + _noise((48, 24 * n), 0)[..., :3] * 3
            im = after(np.clip(np.round(im), 0, 255).astype(np.uint8), f)
            g = lab_of(im).reshape(48, n, 24, 3)[8:40, :, 6:18].mean((0, 2))
            now += .9 * (want * g[:, 0] / np.maximum(lo, 1) - (g[:, 1] + 1j * g[:, 2]))
        q = now / np.where(np.abs(want) < .3, 1, want)
        q = np.where(np.abs(want) < .3, 1, np.clip(np.abs(q), .55, 1.8) * np.exp(1j * np.clip(np.angle(q), -.7, .7)))
        q = gauss1(np.stack([q.real, q.imag], 1), 1.0)
        m = (c + 1j * s) * (q[:, 0] + 1j * q[:, 1])
        return m.real, m.imag

    def _table(self, f, mult, keep, bright, after=None, tone=0.0):
        """밝기(0~100을 1024칸으로) → 색을 돌리고 늘릴 값 (c, s): 새 a = a·c − b·s, 새 b = a·s + b·c."""
        k = self.darken(bright)
        t, o = self.curve, self.own
        turn = np.radians(hdiff(np.degrees(np.arctan2(t[:, 2], t[:, 1])), np.degrees(np.arctan2(o[:, 2], o[:, 1]))) - (self.hm[f] - self.hc))
        up = (max(self.Lt * k, 1) / max(self.L0, 1)) ** .2             # 기준보다 밝게 보이는 옷은 색도 조금 더 있어야 같은 색으로 보인다
        big = np.hypot(t[:, 1], t[:, 2]) * up / np.maximum(np.hypot(o[:, 1], o[:, 2]), .5)
        c = ((1 - keep) * big * np.cos(turn) + keep * k) * mult
        s = (1 - keep) * big * np.sin(turn) * mult
        if tone:                                                       # 색 기울기: 갈색 쪽(-) · 초록 쪽(+)
            q = (c + 1j * s) * np.exp(1j * np.radians(tone))
            c, s = q.real, q.imag
        if after is not None:
            c, s = self._settle(f, c, s, k, after)
        g = np.arange(1024) * (100 / 1023.0)
        r = np.maximum.accumulate(self.rk[f] + np.arange(len(Q)) * 1e-6)
        return np.interp(g, r, c).astype(np.float32), np.interp(g, r, s).astype(np.float32), k

    @staticmethod
    def _joined(cl, Z, w):
        """얼굴 자리 안에서 옷 색인 곳 가운데 바깥 옷과 이어진 것만 (빛 받은 이마·관자놀이 살은 떨어져 있다)."""
        n, lb = cv2.connectedComponents((cl > .3).astype(np.uint8))
        if n < 2:
            return np.zeros_like(cl)
        out = cv2.dilate(((Z < .35) & (w > .6)).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        hit = np.zeros(n, bool)
        hit[np.unique(lb[out])] = True
        hit[0] = False
        return cv2.GaussianBlur(hit[lb].astype(np.float32), (0, 0), .8)

    def bagged(self, f, shape):
        """이 화면에서 배낭이 차지하는 자리 0~1 (없으면 None)."""
        z = [q for q in (b.region(f, shape) for b in self.bags) if q is not None]
        return None if not z else z[0] if len(z) == 1 else np.maximum.reduce(z)

    def cloth(self, w, f):
        """옷 자리 w에서 배낭을 뺀 것 (옷 색을 잴 때 쓴다)."""
        z = self.bagged(f, w.shape) if w is not None else None
        return w if z is None else w * (1 - z)

    def apply(self, bgr, f, mult=1.0, w=None, keep=0.0, bright=0.0, after=None, tone=0.0, bag=1.0):
        """화면 하나(8비트 BGR)의 옷 색을 바꾼다. 옷이 아닌 화소는 한 값도 바뀌지 않는다. bag: 배낭 색 진하기 (1 = 기준 배낭만큼).
        after(화면, 번호): 이 뒤에 걸릴 색감 맞춤 — 그것까지 걸린 뒤 옷이 기준 색이 되게 한다."""
        f = int(np.clip(f, 0, self.sc.n - 1))
        if not self.found:
            return bgr
        lab = lab_of(bgr)
        w = self.mask(bgr, f, lab) if w is None else w
        packs = []
        if self.curve is not None:
            for b in self.bags:
                z = b.region(f, w.shape)
                if z is not None:                                  # 배낭 자리에서는 배낭 색에 맞춘 자리를 함께 본다
                    w = cv2.max(w, cv2.multiply(b.mask(bgr, f, lab), z))
                    packs.append((b, z))
        on = cv2.reduce(w, 0, cv2.REDUCE_MAX)[0] > .004, cv2.reduce(w, 1, cv2.REDUCE_MAX)[:, 0] > .004
        if not on[0].any():
            return bgr
        xs, ys = np.nonzero(on[0])[0], np.nonzero(on[1])[0]
        S = (slice(int(ys[0]), int(ys[-1]) + 1), slice(int(xs[0]), int(xs[-1]) + 1))
        l, a, b = cv2.split(lab[S])
        v = w[S]
        mix = lambda p, q: cv2.add(p, cv2.multiply(cv2.subtract(q, p), v))      # noqa: E731
        if self.curve is None:                                     # 중간본 43에서 적용한 값: 그때 계산 그대로
            th, sc = np.radians(hdiff(self.dst["hue"], self.hm[f])), self.scale(mult)
            c, s = float(np.cos(th)) * sc, float(np.sin(th)) * sc
            A, B = mix(a, cv2.addWeighted(a, c, b, -s, 0)), mix(b, cv2.addWeighted(a, s, b, c, 0))
        else:
            tc, ts, k = self._table(f, mult, keep, bright, after, tone)
            i = cv2.convertScaleAbs(cv2.GaussianBlur(l, (0, 0), max(.6, 1.2 * bgr.shape[1] / self.sc.size[0])), alpha=2.55)
            j = np.arange(256) * (1023 / 255.0)                    # 밝기 256칸이면 넉넉하다 (표가 부드러움)
            lut = lambda t: cv2.LUT(i, np.interp(j, np.arange(1024), t).astype(np.float32))      # noqa: E731
            c, s = lut(tc), lut(ts)
            for q, z in packs:                                     # 배낭은 기준 배낭 색으로: 색을 돌리고 늘릴 값과 밝기만 자리만큼 섞는다
                z = z[S]
                bc, bs, bk = q._table(f, bag * q.m, 0.0, bright, after)
                c, s = [cv2.add(x, cv2.multiply(cv2.subtract(lut(t), x), z)) for x, t in ((c, bc), (s, bs))]
                k = k + (bk - k) * z
            A = mix(a, cv2.subtract(cv2.multiply(a, c), cv2.multiply(b, s)))
            B = mix(b, cv2.add(cv2.multiply(a, s), cv2.multiply(b, c)))
            l = cv2.multiply(l, cv2.addWeighted(v, k - 1.0, v, 0, 1.0) if not packs else cv2.add(cv2.multiply(v, k.astype(np.float32) - 1), 1.0))
        d = cv2.cvtColor(cv2.merge([l, A, B]), cv2.COLOR_LAB2BGR)
        d = cv2.scaleAdd(d, 255.0, _noise(d.shape[:2], f))                     # 고운 알갱이로 색 계단을 없앤다
        o = bgr.copy()
        o[S] = cv2.copyTo(cv2.convertScaleAbs(cv2.max(d, 0.0)), cv2.compare(v, .004, cv2.CMP_GE), bgr[S].copy())
        return o


_NZ = cv2.merge([np.random.default_rng(7).random((1112, 2016), np.float32) * .99 - .495] * 3)


def _noise(shape, f):
    """프레임마다 다른 고운 알갱이 (세 색에 같은 값, ±0.5)."""
    h, w = shape
    n = _NZ
    if h > n.shape[0] - 16 or w > n.shape[1] - 48:
        n = np.tile(n, (h // n.shape[0] + 2, w // n.shape[1] + 2, 1))
    y, x = (f * 7) % 16, (f * 29) % 48
    return np.ascontiguousarray(n[y:y + h, x:x + w])


# ── 배낭 따로 맞추기 (중간본 52) ──────────────────────────
# 사용자가 배낭을 네모로 감싸면 그 안에서 배낭을 가르고, 화소마다의 움직임(광학 흐름)으로 앞뒤를 따라간다.
# 돌아서면 자리도 옆모습만큼 좁아지다가 사라진다. 옷 자리 전체는 어차피 칠하므로, 경계가 몇 화소 어긋나도 옷 색이냐 배낭 색이냐만 갈린다.

BAG_VER = 1
CLEAR = .065                   # 배낭과 옷의 색 차이가 이보다 크면 색으로도 가른다 (작으면 네모와 윤곽을 믿는다)


def _el(n):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))


def _tidy(z, close, op):
    """구멍·총 자국을 메우고 (화면 끝에서도) 작은 조각을 버린다."""
    m = 20 + close
    z = cv2.morphologyEx(cv2.copyMakeBorder(z.astype(np.uint8), m, m, m, m, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE, _el(close))[m:-m, m:-m]
    z = cv2.morphologyEx(z, cv2.MORPH_OPEN, _el(op))
    c, _ = cv2.findContours(z, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    o, big = np.zeros_like(z), max([cv2.contourArea(k) for k in c], default=0)
    cv2.drawContours(o, [k for k in c if cv2.contourArea(k) > .05 * big], -1, 1, -1)
    return o


def _look(L, gain):
    """윤곽을 가를 때 보는 색 (색은 많이, 밝기는 어두운 장면이면 키워서)."""
    return np.dstack([L[..., 0] * 1.2 * gain, 128 + L[..., 1] * 6, 128 + L[..., 2] * 6]).clip(0, 255).astype(np.uint8)


def _cut(G, B, n):
    cv2.setRNGSeed(5)
    try:
        cv2.grabCut(G, B, None, np.zeros((1, 65)), np.zeros((1, 65)), n, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    return (B == cv2.GC_FGD) | (B == cv2.GC_PR_FGD)


def boxed(small, w, box):
    """네모(0~1: x0, y0, x1, y1) 안의 배낭 → (자리 0/1, 옷과의 색 차이). small: 가로 PW로 줄인 화면, w: 그 크기의 옷 자리."""
    H, W = small.shape[:2]
    a, b, p, q = [int(round(v * k)) for v, k in zip(box, (W, H, W, H))]
    L = lab_of(small)
    yy, xx = np.mgrid[:H, :W]
    u, v = (xx - (a + p) / 2) / max(1, (p - a) / 2), (yy - (b + q) / 2) / max(1, (q - b) / 2)
    for lo, hi, x in ((box[0] < .015, box[2] > .985, u), (box[1] < .015, box[3] > .985, v)):       # 화면 끝에서 잘린 쪽은 모서리를 둥글리지 않는다
        if lo:
            x[x < 0] *= .6
        if hi:
            x[x > 0] *= .6
    R = (np.abs(u) ** 4 + np.abs(v) ** 4) ** .25
    inn = (xx >= a) & (xx < p) & (yy >= b) & (yy < q)
    S = cv2.GaussianBlur(L, (0, 0), 2.5)
    n = S[..., 1:] / np.maximum(S[..., :1], 3)
    core = (np.hypot(u, v) < .6) & inn
    if core.sum() < 30:
        raise ValueError("네모가 너무 작습니다. 배낭 전체를 감싸 주세요")
    mid = np.median(n[core], 0)
    near = np.hypot(*np.moveaxis(n - mid, 2, 0))
    mid = np.median(n[core & (near <= np.percentile(near[core], 60))], 0)                         # 총처럼 다른 것은 빼고 배낭 색만
    ring = (np.abs(u) < 1.9) & (np.abs(v) < 1.6) & ~((np.abs(u) < 1.08) & (np.abs(v) < 1.08)) & (w > .6)
    D, t = 0.0, np.full(u.shape, .7)
    if ring.sum() > 200:
        d = mid - np.median(n[ring], 0)
        D = float(np.hypot(*d))
        t = (n - mid + d) @ (d / max(D, 1e-3)) / max(D, 1e-3)
    clear = D > CLEAR
    cloth = inn & (w > .6) & (t < .3) & clear
    B = np.full(u.shape, cv2.GC_BGD, np.uint8)
    B[inn] = cv2.GC_PR_BGD
    B[inn & (R < .97)] = cv2.GC_PR_FGD
    B[cloth] = cv2.GC_PR_BGD
    B[cloth & (t < .12)] = cv2.GC_BGD
    B[(R < .5) & inn & ~cloth] = cv2.GC_FGD
    z = np.zeros(u.shape, bool)
    if (B == cv2.GC_FGD).any() and (B == cv2.GC_BGD).any():
        g = _cut(_look(L, float(np.clip(60 / max(8, np.percentile(L[..., 0][inn], 90)), 1, 3))), B, 6)
        z = g if g is not None else z
    z |= inn & (R < (.7 if clear else .84)) & ~cloth
    z = cv2.GaussianBlur(z.astype(np.float32), (0, 0), 2.0) > .5
    return _tidy(z, max(9, int(.16 * min(p - a, q - b))) | 1, 9), D


def bag_color(frame, off):
    """기준 화면에서 뺀 자리(배낭)의 색 → 옷 색과 같은 모양의 값. 잴 만큼 없으면 None."""
    f = _fit(frame)
    if off is None or not off.any():
        return None
    m = cv2.erode((off > 0).astype(np.uint8), np.ones((13, 13), np.uint8))
    S = cv2.GaussianBlur(lab_of(f), (0, 0), 2.0)
    n = S[..., 1:] / np.maximum(S[..., :1], 3)
    q = (m > 0) & (S[..., 0] > 4)
    if q.sum() < 300:
        return None
    c = np.median(n[q], 0)
    q &= np.hypot(*np.moveaxis(n - c, 2, 0)) < .45 * float(np.hypot(*c)) + .03                    # 버클·총 자국은 빼고
    if q.sum() < 300:
        return None
    l = float(np.median(S[..., 0][q]))
    return refine(f, q.astype(np.float32), .5, .5, {"hue": float(np.degrees(np.arctan2(c[1], c[0])) % 360), "ratio": float(np.hypot(*c)), "l": l}, q.astype(np.uint8))


class Bag(Plan):
    """배낭 하나: 프레임마다의 자리와 그 색. 색을 바꾸는 계산은 옷(Plan)과 같은 것을 쓴다."""

    def __init__(self, plan, frame, f, box):
        f = int(np.clip(f, 0, plan.sc.n - 1))
        self.ver, self.n, self.f, self.whole = BAG_VER, plan.sc.n, f, False
        fr = _fit(frame)
        s = self._small(fr)
        w = cv2.resize(plan.mask(fr, f), (s.shape[1], s.shape[0]), interpolation=cv2.INTER_AREA)
        z, self.D = boxed(s, w, box)
        if z.sum() < 60:
            raise ValueError("네모 안에서 배낭을 가려내지 못했습니다. 배낭 전체를 감싸 주세요")
        P = cv2.GaussianBlur(z.astype(np.float32), (0, 0), 1.0)
        L = lab_of(s)
        q = (cv2.erode(z, np.ones((5, 5), np.uint8)) > 0) & (L[..., 0] > 4)
        q = q if q.sum() > 40 else z > 0
        S = cv2.GaussianBlur(L, (0, 0), 1.5)
        n = S[..., 1:] / np.maximum(S[..., :1], 3)
        c = np.median(n[q], 0)
        near = np.hypot(*np.moveaxis(n - c, 2, 0))
        c = np.median(n[q & (near <= np.percentile(near[q], 60))], 0)
        self.c0 = float(np.degrees(np.arctan2(c[1], c[0])) % 360), float(max(.02, np.hypot(*c)))
        self.adds, self.P, self.got, self.H = (), {f: P}, {}, {}
        self._read(f, s, P, cv2.resize(fr, (fr.shape[1] // 2, fr.shape[0] // 2), interpolation=cv2.INTER_AREA))
        if f not in self.got:
            raise ValueError("네모 안에서 배낭 색을 재지 못했습니다. 배낭 전체를 감싸 주세요")
        self._settle_all()

    # 소재·기준 색·빼기 자리는 쓸 때 붙인다 (파일에는 적지 않음)
    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k not in ("sc", "caps", "skips", "dst", "curve", "L0", "m")}

    def bind(self, plan, dst, m=1.0):
        import copy
        b = copy.copy(self)
        b.sc, b.caps, b.skips, b.dst, b.m = plan.sc, plan.caps, plan.skips, dict(dst), float(m)
        b.curve = np.array(dst["curve"], np.float64)
        b.L0 = float(np.interp(50, Q, b.curve[:, 0]))
        b.sig = np.clip(np.sqrt(np.maximum(self.area * plan.sc.size[0] * plan.sc.size[1], 1)) / 200, .7, 2.2)
        return b

    @staticmethod
    def _small(fr):
        return cv2.resize(fr, (PW, int(round(fr.shape[0] * PW / fr.shape[1]))), interpolation=cv2.INTER_AREA)

    def _read(self, f, s, P, fr):
        """이 화면의 배낭 색: 밝기 순위마다의 밝기와 색. 옷 색을 잴 때 뺄 색 분포(H)도 함께."""
        self.H[f] = self._bins(fr, P)
        ys, xs = np.nonzero(P > .5)
        if len(xs) < 40:
            return
        S = (slice(max(0, ys[0] - 6), ys[-1] + 7), slice(max(0, xs.min() - 6), xs.max() + 7))
        lab = cv2.GaussianBlur(lab_of(s[S]), (0, 0), .7)
        h, r, l = feats(lab, .8)
        z = (P[S] > .5).astype(np.uint8)
        e = cv2.erode(z, np.ones((3, 3), np.uint8))
        q = (e if e.sum() > 150 else z) > 0
        q &= (Plan._weight(self, h, r, l, *self.c0) > .5) & (l > 4)
        X = lab[q]
        if len(X) < 40:
            return
        lq = np.percentile(X[:, 0], Q)
        ab = gauss1(np.array([np.median(X[np.abs(X[:, 0] - v) < max(.8, .06 * v)][:, 1:], 0) for v in lq]), 1.2)
        c = np.median(X[:, 1:] / np.maximum(X[:, :1], 3), 0)
        self.got[f] = (float(np.degrees(np.arctan2(c[1], c[0])) % 360), float(np.hypot(*c)), len(X) / P.size, lq, ab)

    @staticmethod
    def _bins(fr, P):
        """배낭 자리의 색 분포 (훑기의 _hist와 같은 칸·같은 단위). fr: 반으로 줄인 화면."""
        H, W = fr.shape[:2]
        z = cv2.resize(P, (W, H), interpolation=cv2.INTER_LINEAR) > .5
        ys, xs = np.nonzero(z.any(1))[0], np.nonzero(z.any(0))[0]
        e = np.zeros(0, np.uint8)
        if not len(xs):
            return e, e, e, np.zeros(0, np.float32)
        S = (slice(ys[0], ys[-1] + 1), slice(xs[0], xs[-1] + 1))
        h, r, l = feats(lab_of(fr[S]), 1.0)
        q = z[S] & (l > 6) & (r > .06)
        i = np.minimum((h[q] / HSTEP).astype(np.int32), HB - 1) * RB + np.minimum(r[q] / (RMAX / RB), RB - 1).astype(np.int32)
        c = np.bincount(i * LB + np.minimum(l[q] / LSTEP, LB - 1).astype(np.int32), minlength=1)
        k = np.nonzero(c)[0]
        return (k // (RB * LB)).astype(np.uint8), (k // LB % RB).astype(np.uint8), (k % LB).astype(np.uint8), (c[k] / (H * W)).astype(np.float32)

    def _settle_all(self):
        """잰 것들을 모든 프레임의 값으로 고르게."""
        ix = np.array(sorted(self.got))
        g = [self.got[i] for i in ix]
        area = np.array([x[2] for x in g])
        top = np.argsort(area)[::-1][:max(1, int(np.ceil(len(g) * .35)))]                         # 배낭이 크게 보이는 화면을 기준으로
        h0 = self.c0[0]
        dh = np.array([hdiff(x[0], h0) for x in g])
        full = lambda v: gauss1(med1(np.stack([np.interp(np.arange(self.n), ix, c) for c in np.asarray(v, np.float64).reshape(len(ix), -1).T], 1), 9), 2.0)      # noqa: E731
        self.hm, self.rm, self.area = full(dh)[:, 0] + h0, full([x[1] for x in g])[:, 0], np.maximum(full(area)[:, 0], 1e-6)
        self.hc, self.rc = float(np.median(dh[top]) + h0), float(np.median([g[i][1] for i in top]))
        self.rk = full([x[3] for x in g])
        lq = np.median([g[i][3] for i in top], 0)
        self.own = np.c_[lq, np.median([g[i][4] for i in top], 0)]
        self.Lt, self.found = float(np.interp(50, Q, lq)), True

    def region(self, f, shape):
        """프레임 f의 배낭 자리 0~1 (화면 크기로). 안 보이면 None."""
        P = self.P.get(int(f))
        if P is None:
            return None
        if isinstance(P, tuple):
            x, y, z = P
            P = np.zeros(self.hw, np.float32)
            P[y:y + z.shape[0], x:x + z.shape[1]] = z.astype(np.float32) / 255
        return np.clip(cv2.resize(P, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC), 0, 1)

    def track(self, get, tick=None):
        """앞뒤로 따라간다: 화소마다의 움직임으로 옮기고, 가장자리만 그 화면의 윤곽에 다시 맞춘다. 장면이 바뀌거나 안 보이게 되면 멈춘다."""
        dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        P0 = self.P[self.f]
        H, W = self.hw = P0.shape
        yy, xx = np.mgrid[:H, :W].astype(np.float32)
        tiny = lambda s: cv2.resize(cv2.cvtColor(s, cv2.COLOR_BGR2GRAY), (48, 27), interpolation=cv2.INTER_AREA).astype(np.float32)      # noqa: E731
        half = lambda i: (lambda fr: (self._small(fr), cv2.resize(fr, (fr.shape[1] // 2, fr.shape[0] // 2), interpolation=cv2.INTER_AREA)))(_fit(get(i)))      # noqa: E731
        block = {}

        def back(i):
            """거꾸로 갈 때: 영상은 앞으로 읽어야 빠르므로 48장씩 앞에서부터 읽어 둔다."""
            if i not in block:
                block.clear()
                for j in range(max(0, i - 47), i + 1):
                    if tick:
                        tick(done / max(1, self.n))
                    block[j] = half(j)
            return block[i]
        s0, done = self._small(_fit(get(self.f))), 1
        for st in (-1, 1):
            P, g, t, i = P0, _bright(s0), tiny(s0), self.f
            while 0 <= i + st < self.n:
                i += st
                if tick:
                    tick(done / max(1, self.n))
                done += 1
                s, fr = back(i) if st < 0 else half(i)
                g1, t1 = _bright(s), tiny(s)
                if _changed(t, t1):
                    break
                fl = dis.calc(g1, g, None)
                P = cv2.remap(P, xx + fl[..., 0], yy + fl[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                P, g, t = self._snap(s, P), g1, t1
                if P.sum() < max(40, .03 * P0.sum()):
                    break
                self.P[i] = P
                self._read(i, s, P, fr)
        ks, soft = sorted(self.P), {}
        for i in ks:                                                  # 이웃 프레임과 조금 섞어 가장자리가 떨지 않게
            a, b = self.P.get(i - 1, self.P[i]), self.P.get(i + 1, self.P[i])
            soft[i] = .5 * self.P[i] + .25 * (a + b)
        for i, P in soft.items():
            z = np.clip(P * 255 + .5, 0, 255).astype(np.uint8)
            ys, xs = np.nonzero(z > 2)
            if len(xs):
                x, y = int(xs.min()), int(ys.min())
                self.P[i] = (x, y, z[y:ys.max() + 1, x:xs.max() + 1].copy())
            else:
                self.P.pop(i)
        self._settle_all()
        self.whole = True
        return self

    def _snap(self, s, P):
        """옮겨 온 자리의 가장자리만 이 화면의 윤곽에 맞춘다."""
        u = (P > .5).astype(np.uint8)
        if u.sum() < 150:
            return P
        ys, xs = np.nonzero(u)
        m = 26
        S = (slice(max(0, ys.min() - m), ys.max() + m), slice(max(0, xs.min() - m), xs.max() + m))
        u, k = u[S], np.ones((11, 11), np.uint8)
        B = np.full(u.shape, cv2.GC_BGD, np.uint8)
        B[cv2.dilate(u, k) > 0] = cv2.GC_PR_BGD
        B[u > 0] = cv2.GC_PR_FGD
        B[cv2.erode(u, k) > 0] = cv2.GC_FGD
        if not (B == cv2.GC_FGD).any() or not (B == cv2.GC_BGD).any():
            return P
        z = _cut(_look(lab_of(s[S]), 1.0), B, 1)
        if z is None:
            return P
        z = cv2.GaussianBlur(_tidy(z, 9, 7).astype(np.float32), (0, 0), 1.0)
        v = .4 if self.D > CLEAR else .25                             # 옷과 색이 비슷하면 윤곽을 덜 믿는다 (조금씩 번지지 않게)
        P = P.copy()
        P[S] = (1 - v) * P[S] + v * z
        return P


# ── 빼기 (잘못 칠해진 곳) ─────────────────────────────────

AREA = .02                     # 누른 자리와 이어진 비슷한 색이 화면의 이만큼을 넘으면 '넓은 배경'으로 본다 (하늘·벽)


def _spread(lab, seeds, room):
    """씨앗 자리에서 색이 부드럽게 이어지는 데까지 (하늘처럼 서서히 변하는 배경). lab: 8비트로 옮긴 작은 화면."""
    m = np.zeros((lab.shape[0] + 2, lab.shape[1] + 2), np.uint8)
    m[1:-1, 1:-1][room == 0] = 1
    for x, y in seeds:
        if m[y + 1, x + 1] == 0:
            cv2.floodFill(lab, m, (int(x), int(y)), 0, (3, 3, 3), (3, 3, 3), 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    return (m[1:-1, 1:-1] == 255).astype(np.uint8)


def _small_lab(bgr, w):
    """넓이를 볼 작은 화면 (가로 640)의 흐린 Lab, 8비트로 넓혀서."""
    s = cv2.resize(bgr, (640, int(round(bgr.shape[0] * 640 / bgr.shape[1]))), interpolation=cv2.INTER_AREA)
    l = cv2.GaussianBlur(lab_of(s), (0, 0), 1.0)
    q = np.clip(l * np.float32([2.0, 1.6, 1.6]) + np.float32([0, 128, 128]), 0, 255).astype(np.uint8)
    return q, (cv2.resize(w, (s.shape[1], s.shape[0]), interpolation=cv2.INTER_AREA) > .12).astype(np.uint8)


class Skip:
    """클릭한 자리의 한 덩어리를 영상 내내 따라가며 뺀다. 자리는 재는 크기의 화소.
    넓은 배경(하늘·벽)이면 자리 대신 씨앗 점들을 따라가며 프레임마다 다시 번지게 해서, 인물이 그 앞을 지나가도 옷은 빼지 않는다."""
    seeds = None                                                     # [[x, y, L, a, b], …] (넓은 배경일 때, 작은 화면 자리)

    def __init__(self, mask, x0, y0, f):
        self.m, self.x0, self.y0, self.f = mask, int(x0), int(y0), int(f)
        self.M = {int(f): np.float64([[1, 0, 0], [0, 1, 0]])}        # 프레임 → 고른 화면에서 그 화면으로

    @classmethod
    def at(cls, plan, frame, f, x, y, cloth=False):
        """화면의 (x, y: 0~1)에서 색이 바뀌는 자리 가운데 누른 곳과 비슷한 한 덩어리.
        cloth: 옷에 붙은 다른 천(배낭)을 누른 것이면 그 천 전체 (중간본 51부터, 그 전에 뺀 자리는 예전 그대로)."""
        fr = _fit(frame)
        H, W = fr.shape[:2]
        w = plan.mask(fr, f)
        px, py = int(np.clip(x * W, 0, W - 1)), int(np.clip(y * H, 0, H - 1))
        q, room = _small_lab(fr, w)
        sx, sy = min(639, int(px * 640 / W)), min(q.shape[0] - 1, int(py * 640 / W))
        z = None
        if cloth and w[max(0, py - 14):py + 15, max(0, px - 14):px + 15].max() > .3:
            z = piece(fr, _one_cloth(w, x, y), x, y, {"hue": float(plan.hm[f]), "ratio": float(plan.rm[f])})
            if z is not None and (z.sum() < .004 * W * H or z[:3].any() or z[:, :3].any() or z[:, -3:].any()):
                z = None                                             # 작은 얼룩이거나, 화면 위·옆까지 닿은 넓은 배경
        area = _spread(q.copy(), [(sx, sy)], room)
        if z is None and area.mean() > AREA:
            inner = cv2.erode(area, np.ones((7, 7), np.uint8))
            ys, xs = np.nonzero(inner if inner.any() else area)
            t = np.random.default_rng(3).permutation(len(xs))[:60]
            k = cls(np.zeros((2, 2), np.float32), px, py, f)
            k.seeds = [[int(xs[j]), int(ys[j]), *[int(v) for v in q[ys[j], xs[j]]]] for j in t] + [[sx, sy, *[int(v) for v in q[sy, sx]]]]
            return k
        R = int(W * .09)
        a, b, c, d = max(0, px - R), max(0, py - R), min(W, px + R), min(H, py + R)
        lab = cv2.GaussianBlur(lab_of(fr[b:d, a:c]), (0, 0), 1.6)
        q = lab * np.float32([.55, 1, 1])                           # 밝기 차이는 덜, 색 차이는 다
        e = np.linalg.norm(q - np.median(q[max(0, py - b - 2):py - b + 3, max(0, px - a - 2):px - a + 3].reshape(-1, 3), 0), axis=2)
        yy, xx = np.mgrid[b:d, a:c]
        near = np.hypot(xx - px, yy - py)
        m = ((e < 5.0) & (near < R) & (w[b:d, a:c] > .05)) | (near < max(5, W * .006))
        _, lb = cv2.connectedComponents(m.astype(np.uint8))
        m = (lb == lb[py - b, px - a]).astype(np.uint8)
        g = max(3, int(W * .004)) | 1
        m = cv2.dilate(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((g * 2 + 1,) * 2, np.uint8)), np.ones((g, g), np.uint8))
        if z is not None:
            z = cv2.dilate(z.astype(np.uint8), np.ones((g, g), np.uint8))
            xs, ys = np.nonzero(z.any(0))[0], np.nonzero(z.any(1))[0]
            a, b = int(xs[0]), int(ys[0])
            m = z[b:ys[-1] + 1, a:xs[-1] + 1]
        m = cv2.copyMakeBorder(m, 8, 8, 8, 8, cv2.BORDER_CONSTANT)
        return cls(cv2.GaussianBlur(m.astype(np.float32), (0, 0), 2.0), a - 8, b - 8, f)

    def face(self, sc):
        """얼굴에 붙은 자리면 얼굴을 따라간다."""
        if self.seeds:
            return False
        c = np.array([self.x0 + self.m.shape[1] / 2, self.y0 + self.m.shape[0] / 2])
        for a0, a1, X, *_ in sc.tracks:
            if a0 <= self.f <= a1:
                L = X[self.f - a0]
                if np.hypot(*(c - L.mean(0))) < .85 * np.ptp(L, 0).max():
                    for i in range(a0, a1 + 1):
                        M, _ = cv2.estimateAffinePartial2D(L, X[i - a0])
                        if M is not None:
                            self.M[i] = M
                    return True
        return False

    def track(self, get, sc, tick=None):
        """얼굴이 아니면 그 자리 둘레의 움직임으로 앞뒤를 따라간다 (소재 안에서 화면이 바뀌면 멈춤)."""
        lo = max(c for c in sc.cuts if c <= self.f)
        hi = min([c for c in sc.cuts if c > self.f], default=sc.n)
        g = [cv2.resize(_bright(_fit(get(i))), None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA) for i in range(lo, hi)]
        H, W = g[0].shape
        bx = np.array([[self.x0 - 20, self.y0 - 20], [self.x0 + self.m.shape[1] + 20, self.y0 + self.m.shape[0] + 20]]) / 2
        if self.seeds:                                       # 넓은 배경: 그 배경이 차지한 자리 전체의 움직임
            P = np.array(self.seeds)[:, :2] * sc.size[0] / 640 / 2
            bx = np.array([P.min(0) - 10, P.max(0) + 10])
        for st in (1, -1):
            M, i = np.eye(3), self.f
            while lo <= i + st < hi:
                if tick:
                    tick()
                D = None
                for pad in (0, 40, 120):                          # 밋밋한 자리면 둘레를 넓혀 다시
                    q = bx + [[-pad, -pad], [pad, pad]]
                    c = np.array([[q[a, 0], q[b, 1], 1] for a in (0, 1) for b in (0, 1)]) @ M.T
                    a, b = np.maximum(c[:, :2].min(0), 0).astype(int), np.minimum(c[:, :2].max(0), [W, H]).astype(int)
                    if (b - a).min() < 4:
                        break
                    mk = np.zeros((H, W), np.uint8)
                    mk[a[1]:b[1], a[0]:b[0]] = 255
                    p = cv2.goodFeaturesToTrack(g[i - lo], 120, .01, 4, mask=mk)
                    if p is None or len(p) < 6:
                        continue
                    n, ok, _ = cv2.calcOpticalFlowPyrLK(g[i - lo], g[i + st - lo], p, None, winSize=(21, 21), maxLevel=3)
                    ok = ok[:, 0] == 1
                    if ok.sum() >= 5:
                        D, _ = cv2.estimateAffinePartial2D(p[ok], n[ok], ransacReprojThreshold=2)
                    if D is not None:
                        break
                if (b - a).min() < 4:                             # 화면 밖으로 나감
                    break
                if D is None:
                    D = np.float64([[1, 0, 0], [0, 1, 0]])
                M = np.vstack([D, [0, 0, 1]]) @ M
                i += st
                F = M[:2].copy()
                F[:, 2] *= 2
                self.M[i] = F

    def cut(self, w, f, k, bgr=None):
        M = self.M.get(int(f))
        if M is None:
            return
        if self.seeds:
            if bgr is None:
                return
            q, room = _small_lab(bgr, w)
            h, r = q.shape[:2], 640 / (w.shape[1] / k)
            P = np.array(self.seeds, np.float64)
            xy = np.round((P[:, :2] / r @ M[:, :2].T + M[:, 2]) * r).astype(int)
            on = [(x, y) for (x, y), c in zip(xy, P[:, 2:]) if 0 <= x < h[1] and 0 <= y < h[0] and np.abs(q[y, x].astype(float) - c).max() < 14]
            z = cv2.dilate(_spread(q, on, room), np.ones((5, 5), np.uint8))
            z = cv2.GaussianBlur(cv2.resize(z.astype(np.float32), (w.shape[1], w.shape[0]), interpolation=cv2.INTER_LINEAR), (0, 0), 1.5 * k)
            w *= 1 - np.minimum(z, 1)
            return
        H, W = w.shape
        T = np.vstack([M, [0, 0, 1]]) @ np.float64([[1, 0, self.x0], [0, 1, self.y0], [0, 0, 1]])
        T = (np.diag([k, k, 1]) @ T)[:2]
        w *= 1 - cv2.warpAffine(self.m, T, (W, H), flags=cv2.INTER_LINEAR)

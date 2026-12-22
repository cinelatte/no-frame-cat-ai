"""옷 색만 맞추기 — 고른 옷의 색만 기준 옷 색으로 바꾼다 (얼굴·목·배경·가죽은 그대로).

순서
  1) scan  : 소재를 한 번 훑어 얼굴 자리와 색 분포를 재 둔다 (어떤 옷을 고르든 다시 쓸 수 있다)
  2) Plan  : 고른 옷 색 → 장면마다 옷 색의 가운데값(색상각·진하기 비)을 고르게, 바꿀 만큼을 정한다
  3) apply : 프레임마다 옷 자리를 찾아 색상각을 돌리고 진하기를 맞춘다. 밝기는 손대지 않는다.

옷 찾기: 살짝 흐린 Lab의 색상각과 '진하기 ÷ 밝기'(그늘에서도 같은 비율) → 밝기를 따라가는 필터로 경계를 맞춘다.
얼굴 빼기: 윤곽점으로 얼굴·목을 덮는다. 챙 있는 모자는 챙 아래선을 따로 재어 챙까지 옷으로 친다.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

VER = 1
OV = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234,
      127, 162, 21, 54, 103, 67, 109]
BROW = [70, 63, 105, 66, 107, 336, 296, 334, 293, 300]
JAW = [132, 58, 172, 136, 150, 149, 176, 148, 152, 377, 400, 378, 379, 365, 397, 288, 361]
CHEEK = [50, 101, 118, 205, 280, 330, 347, 425]
NS = 48                       # 챙 선을 재는 세로줄 수
SW = 1920.0                   # 재는 크기: 가로를 이만큼으로 본다 (자리는 모두 이 크기의 화소로 적는다)
HB, RB, RMAX, HSTEP = 180, 48, 1.44, 2.0        # 색 분포 칸: 색상각 2도, 진하기 비 0.03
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
    """얼굴을 뺀 화면의 색 분포 (색상각 × 진하기 비). 넓이는 재는 화면 화소 수로."""
    H, W = frame.shape[:2]
    k = 1.0 if fine else .5
    im = frame if fine else cv2.resize(frame, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    h, r, l = feats(lab_of(im), 1.0)
    m = np.ones(h.shape, np.uint8)
    for L in faces:
        cv2.fillPoly(m, [np.round(L[OV] * k).astype(np.int32)], 0)
    q = (m > 0) & (l > 8) & (r > .06)
    o = np.zeros((HB, RB), np.float32)
    if q.any():
        i = np.minimum((h[q] / HSTEP).astype(np.int32), HB - 1) * RB + np.minimum(r[q] / (RMAX / RB), RB - 1).astype(np.int32)
        o = np.bincount(i, minlength=HB * RB).reshape(HB, RB).astype(np.float32)
    return o / (k * k * H * W)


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
        self.cuts = [0]              # 소재 안에서 화면이 바뀌는 자리
        self._F = {}

    def add(self, i, frame, faces):
        self.put(i, faces, self.measure(frame, faces))

    @staticmethod
    def measure(frame, faces):
        """화면 하나의 색 분포와 얼굴마다의 챙 선 (여러 코어에서 나눠 잰다)."""
        h = _hist(frame, faces, sum(np.ptp(L, 0).prod() for L in faces) < 40 * 40 * max(1, len(faces)))
        nz = np.nonzero(h)
        return (nz[0].astype(np.uint8), nz[1].astype(np.uint8), h[nz]), [face_info(frame, L) for L in faces]

    def put(self, i, faces, got):
        self.hist[i], self._F[i] = got[0], list(zip(faces, got[1]))

    def finish(self, still=False):
        """얼굴마다 이어 붙이고, 빠진 프레임은 채우고, 흔들림을 줄인다."""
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

    def hists(self):
        """프레임 차례의 색 분포 → (프레임 번호들, [m, HB, RB])."""
        ix = sorted(self.hist)
        o = np.zeros((len(ix), HB, RB), np.float32)
        for j, i in enumerate(ix):
            a, b, v = self.hist[i]
            o[j, a, b] = v
        return np.array(ix), o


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


def refine(frame, w, x, y, c):
    """클릭한 색을 둘레의 같은 옷 전체에서 다시 잰다 (누른 자리의 밝기·주름에 따라 색이 달라지지 않게)."""
    f = _fit(frame)
    H, W = f.shape[:2]
    if w.shape[:2] != (H, W):
        w = cv2.resize(w, (W, H), interpolation=cv2.INTER_AREA)
    yy, xx = np.ogrid[:H, :W]
    h, r, l = feats(lab_of(f), 1.0)
    q = (w > .6) & (np.hypot(xx - x * W, yy - y * H) < .15 * W) & (l > 5)
    if q.sum() < 300:
        return c
    dh, rr, ll = float(np.median(hdiff(h[q], c["hue"]))), float(np.median(r[q])), float(np.median(l[q]))
    hh = (c["hue"] + float(np.clip(dh, -12, 12))) % 360
    bgr = _show([ll, rr * ll * np.cos(np.radians(hh)), rr * ll * np.sin(np.radians(hh))])
    return {"hue": round(hh, 2), "ratio": round(rr, 4), "l": round(ll, 1), "rgb": [int(round(float(np.clip(v, 0, 1)) * 255)) for v in bgr[::-1]]}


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
    """고른 옷 색(src)과 바꿀 색(dst)으로 프레임마다 쓸 값을 정한다. skips: 빼기 자리 (Skip들), adds: 더 넣은 색 (add_of)."""

    def __init__(self, sc, src, dst, skips=(), adds=()):
        self.sc, self.src, self.dst, self.skips, self.adds = sc, dict(src), dict(dst), list(skips), list(adds)
        ix, H = sc.hists()
        hc, rc = float(src["hue"]), float(src["ratio"])
        hb = (np.arange(HB) + .5) * HSTEP
        rb = (np.arange(RB) + .5) * RMAX / RB
        for _ in range(2):                                          # 고른 색 둘레 → 이 영상의 옷 색 둘레로 한 번 더
            dh = hdiff(hb, hc)
            wh, wr = (dh > -17) & (dh < 26), (rb > .55 * rc) & (rb < 2.0 * rc)
            Q = H * wh[None, :, None] * wr[None, None]
            A = Q.sum((1, 2))
            ok = A > 7e-5
            if not ok.any():
                break
            hh = np.array([self._med(dh, q.sum(1)) + hc if o else np.nan for q, o in zip(Q, ok)])
            rr = np.array([self._med(rb, q.sum(0)) if o else np.nan for q, o in zip(Q, ok)])
            top = np.argsort(np.where(ok, A, -1))[::-1][:max(1, int(np.ceil(ok.sum() * .35)))]   # 옷이 크게 보이는 장면을 기준으로
            hc2, rc2 = float(np.median(hh[top])), float(np.median(rr[top]))
            if abs(hdiff(hc2, src["hue"])) > 14 or not .5 < rc2 / src["ratio"] < 1.9:
                break
            hc, rc = hc2, rc2
        self.found = bool(ok.any())
        fr = np.arange(sc.n)
        if self.found:
            f1 = lambda v: gauss1(med1(np.interp(fr, ix[ok], v[ok]), 9), 1.5)       # noqa: E731
            self.hm, self.rm, self.area = f1(hh), f1(rr), gauss1(np.interp(fr, ix, A), 2)
        else:
            self.hm, self.rm, self.area = np.full(sc.n, hc), np.full(sc.n, rc), np.zeros(sc.n)
        self.hc, self.rc = hc, rc
        self.big = float(np.median(np.sort(A)[-max(1, len(A) // 2):])) if len(A) else 0.0          # 옷이 차지하는 넓이 (화면 비율)
        px = sc.size[0] * sc.size[1]
        self.sig = np.clip(np.sqrt(np.maximum(self.area * px, 1)) / 200, .7, 2.2)
        self.caps = [self._cap(t) for t in sc.tracks]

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
            s.cut(w, f, k)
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
            Z = Z * (1 - cl * np.maximum(side, (1 - ss(yy, .08, .16))[:, None])).astype(np.float32)
        w[y0:y0 + H, x0:x0 + W] *= 1 - Z

    def apply(self, bgr, f, mult=1.0, w=None):
        """화면 하나(8비트 BGR)의 옷 색을 바꾼다. 옷이 아닌 화소는 한 값도 바뀌지 않는다."""
        f = int(np.clip(f, 0, self.sc.n - 1))
        if not self.found:
            return bgr
        lab = lab_of(bgr)
        w = self.mask(bgr, f, lab) if w is None else w
        on = cv2.reduce(w, 0, cv2.REDUCE_MAX)[0] > .004, cv2.reduce(w, 1, cv2.REDUCE_MAX)[:, 0] > .004
        if not on[0].any():
            return bgr
        xs, ys = np.nonzero(on[0])[0], np.nonzero(on[1])[0]
        S = (slice(int(ys[0]), int(ys[-1]) + 1), slice(int(xs[0]), int(xs[-1]) + 1))
        th, sc = np.radians(hdiff(self.dst["hue"], self.hm[f])), self.scale(mult)
        l, a, b = cv2.split(lab[S])
        v = w[S]
        c, s = float(np.cos(th)) * sc, float(np.sin(th)) * sc
        mix = lambda p, q: cv2.add(p, cv2.multiply(cv2.subtract(q, p), v))      # noqa: E731
        d = cv2.cvtColor(cv2.merge([l, mix(a, cv2.addWeighted(a, c, b, -s, 0)), mix(b, cv2.addWeighted(a, s, b, c, 0))]), cv2.COLOR_LAB2BGR)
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


# ── 빼기 (잘못 칠해진 곳) ─────────────────────────────────

class Skip:
    """클릭한 자리의 한 덩어리를 영상 내내 따라가며 뺀다. 자리는 재는 크기의 화소."""

    def __init__(self, mask, x0, y0, f):
        self.m, self.x0, self.y0, self.f = mask, int(x0), int(y0), int(f)
        self.M = {int(f): np.float64([[1, 0, 0], [0, 1, 0]])}        # 프레임 → 고른 화면에서 그 화면으로

    @classmethod
    def at(cls, plan, frame, f, x, y):
        """화면의 (x, y: 0~1)에서 색이 바뀌는 자리 가운데 누른 곳과 비슷한 한 덩어리."""
        fr = _fit(frame)
        H, W = fr.shape[:2]
        w = plan.mask(fr, f)
        px, py = int(np.clip(x * W, 0, W - 1)), int(np.clip(y * H, 0, H - 1))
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
        m = cv2.copyMakeBorder(m, 8, 8, 8, 8, cv2.BORDER_CONSTANT)
        return cls(cv2.GaussianBlur(m.astype(np.float32), (0, 0), 2.0), a - 8, b - 8, f)

    def face(self, sc):
        """얼굴에 붙은 자리면 얼굴을 따라간다."""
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

    def cut(self, w, f, k):
        M = self.M.get(int(f))
        if M is None:
            return
        H, W = w.shape
        T = np.vstack([M, [0, 0, 1]]) @ np.float64([[1, 0, self.x0], [0, 1, self.y0], [0, 0, 1]])
        T = (np.diag([k, k, 1]) @ T)[:2]
        w *= 1 - cv2.warpAffine(self.m, T, (W, H), flags=cv2.INTER_LINEAR)

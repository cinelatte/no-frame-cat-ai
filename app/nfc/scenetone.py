"""장면이 다른 두 영상의 색감 맞추기 (같은 물체를 찾지 못할 때).

같은 지점을 짝지을 수 없으니, '같은 밝기의 곳'끼리 비교한다.

1. 두 영상에서 고르게 뽑은 장면을 Lab 색공간으로 바꾸고, 밝기를 20 구간으로 나눈다.
2. 구간마다 맞출 영상과 기준 영상의 평균 색 기울기(붉은-초록 a, 노랑-파랑 b)를 비교해 옮길 양을 정한다.
   옮기는 양은 붉은 기 ±1.2, 푸른 기 ±2.6 을 넘지 않는다 (가로등 같은 한쪽에만 있는 것에 끌려가지 않게).
3. 피부(따뜻한 색이면서 채도가 있고 어느 정도 밝은 곳)는 절반 이하만 옮긴다 — 같은 양을 옮기면 잿빛으로 창백해 보인다.
4. 밝기·대비는 기준 영상의 밝기 분포 쪽으로 60% 만 옮기고, 어느 밝기에서도 4 를 넘게 바꾸지 않는다
   (어두운 장면이 연출일 수 있어서). 채도는 0.95~1.08 배 안에서만 맞춘다.
5. 이 규칙을 모든 색에 대해 계산해 색 변환표로 만들어 프레임마다 같은 변환을 적용한다 (깜빡임 없음).
"""
import cv2
import numpy as np

NB = 20
MAX_DA = 1.2           # 붉은-초록 기울기를 옮기는 한도 (Lab)
MAX_DB = 2.6           # 노랑-파랑 기울기를 옮기는 한도
SKIN_DA = 0.5          # 피부는 이만큼까지만
SKIN_DB = 1.6
L_AMOUNT = 0.6         # 밝기 분포를 옮기는 비율
MAX_DL = 4.0           # 밝기를 바꾸는 한도
CHROMA_K = (0.95, 1.08)
MIN_PX = 50

_edges = np.linspace(0, 100, NB + 1)
_ctr = (_edges[:-1] + _edges[1:]) / 2


def _lab(frames):
    x = np.concatenate([cv2.cvtColor(f.astype(np.float32) / 255, cv2.COLOR_BGR2LAB).reshape(-1, 3) for f in frames])
    return x[:, 0], x[:, 1], x[:, 2]


def _fill(v):
    ok = ~np.isnan(v)
    if not ok.any():
        return np.zeros_like(v)
    return np.interp(_ctr, _ctr[ok], v[ok])


def _smooth(v, w=1.2):
    k = np.exp(-0.5 * (np.arange(-3, 4) / w) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(v, 3, mode="edge"), k, mode="valid")


def _stats(frames):
    L, a, b = _lab(frames)
    idx = np.clip(np.digitize(L, _edges) - 1, 0, NB - 1)
    cnt = np.bincount(idx, minlength=NB)
    med = lambda v: np.array([np.median(v[idx == k]) if cnt[k] > MIN_PX else np.nan for k in range(NB)])
    ma, mb = _smooth(_fill(med(a))), _smooth(_fill(med(b)))
    c = np.hypot(a - np.interp(L, _ctr, ma), b - np.interp(L, _ctr, mb))
    sc = _smooth(_fill(np.array([np.mean(c[idx == k]) if cnt[k] > MIN_PX else np.nan for k in range(NB)])))
    q = np.percentile(L, np.linspace(0, 100, 101))
    return dict(ma=ma, mb=mb, sc=sc, q=np.maximum.accumulate(q + np.arange(101) * 1e-6), cnt=cnt)


def skin_weight(L, a, b):
    """따뜻한 색(색상각 5~75°) · 채도 3.5 이상 · 밝기 26 이상인 곳일수록 1 에 가깝다."""
    hue = np.degrees(np.arctan2(b, a))
    ch = np.hypot(a, b)
    wh = np.clip(1 - np.maximum(np.abs(hue - 40) - 25, 0) / 15, 0, 1)
    wc = np.clip((ch - 3.5) / 2.0, 0, 1)
    wl = np.clip((L - 26) / 6, 0, 1) * np.clip((92 - L) / 10, 0, 1)
    return wh * wc * wl


class SceneTone:
    def __init__(self, ref_frames, tgt_frames):
        s1, s2 = _stats(tgt_frames), _stats(ref_frames)
        self.s1, self.s2 = s1, s2
        self.da = np.clip(s2["ma"] - s1["ma"], -MAX_DA, MAX_DA)
        self.db = np.clip(s2["mb"] - s1["mb"], -MAX_DB, MAX_DB)
        self.k = np.clip(s2["sc"] / np.maximum(s1["sc"], 1e-3), *CHROMA_K)
        w = s1["cnt"] / max(s1["cnt"].sum(), 1)
        self.info = {"tone_before": round(float(np.sum(w * np.hypot(s2["ma"] - s1["ma"], s2["mb"] - s1["mb"]))), 2),
                     "tone_after": round(float(np.sum(w * np.hypot(s2["ma"] - s1["ma"] - self.da,
                                                                   s2["mb"] - s1["mb"] - self.db))), 2)}

    def lab(self, L, a, b):
        s1, s2 = self.s1, self.s2
        Lm = np.interp(L, s1["q"], s2["q"])
        L2 = L + np.clip(L_AMOUNT * (Lm - L), -MAX_DL, MAX_DL)
        k = np.interp(L, _ctr, self.k)
        ma, mb = np.interp(L, _ctr, s1["ma"]), np.interp(L, _ctr, s1["mb"])
        da, db = np.interp(L, _ctr, self.da), np.interp(L, _ctr, self.db)
        ws = skin_weight(L, a, b)
        da = da * (1 - ws) + np.clip(da, -SKIN_DA, SKIN_DA) * ws
        db = db * (1 - ws) + np.clip(db, -SKIN_DB, SKIN_DB) * ws
        return L2, (a - ma) * k + ma + da, (b - mb) * k + mb + db

    def bgr(self, bgr):
        """(N,3) BGR 0~255 float -> 변환된 BGR float."""
        x = cv2.cvtColor((bgr / 255).astype(np.float32).reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3)
        L2, a2, b2 = self.lab(x[:, 0], x[:, 1], x[:, 2])
        y = cv2.cvtColor(np.stack([L2, a2, b2], -1).astype(np.float32).reshape(-1, 1, 3), cv2.COLOR_LAB2BGR)
        return np.clip(y.reshape(-1, 3) * 255, 0, 255)

    def table(self, Q):
        """ColorMatch 의 적용표 형식 (Q^3, 3) int16: 칸 중심 색에 더할 값."""
        c = (np.arange(Q) * (256 / Q) + (256 / Q - 1) / 2).astype(np.float32)
        g0, g1, g2 = np.meshgrid(c, c, c, indexing="ij")
        src = np.stack([g0, g1, g2], -1).reshape(-1, 3)
        return np.round(self.bgr(src) - src).astype(np.int16)

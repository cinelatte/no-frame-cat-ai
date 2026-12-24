"""색감 맞춤 (3D 색 지도).

이음매에서 같은 순간인 앞 영상 프레임과 뒤 영상 프레임을 받아, 같은 내용끼리 짝지은 점들의 색으로
"뒤 영상 색 -> 앞 영상 색" 변환을 만들고, 뒤 영상 전체에 계속 적용한다.

변환은 두 단계다.
  1. 색 곡선: 채널(파랑·초록·빨강)마다 어두운 곳~밝은 곳을 따로 맞추는 곡선 (밝기, 대비, 감마, 색 기울기)
  2. 색별 보정: 곡선을 거친 뒤에도 남는 차이를 색 공간 17x17x17 격자로 맞춤 (특정 색만 틀어진 것)
     자료가 적은 색은 보정을 거의 하지 않고(0 쪽으로 당김), 한 칸에서 최대 ±LIMIT 만 움직인다.

뒤 영상은 처음 0.5~1초 동안 스스로 밝기·색이 바뀌는 경우가 있어서(Seedance), 그 변화를 재서
(drift) 같은 시간 동안 상쇄한다. 그 뒤로는 마지막 상쇄 값을 그대로 쓴다.

적용은 빠르게: 곡선은 프레임마다 256칸 표(cv2.LUT), 색별 보정은 128x128x128 표 조회로 한다.
"""
import cv2
import numpy as np

from .flowutil import flow, gray_norm, valid_mask, warp

SIZE = (640, 360)       # 짝짓기용 축소 크기
BINS = 32               # 곡선을 만들 때 나누는 구간 수
MIN_N = 40              # 구간마다 필요한 최소 점 수
from . import par

N3 = 17                 # 색별 보정 격자 크기
LAM = 30.0              # 자료가 적은 칸을 0 쪽으로 당기는 세기
LIMIT = 20.0            # 색별 보정 한도 (0~255 단위)
Q = 128                 # 적용용 표 해상도 (채널마다)
MIN_VALID = 0.03        # 짝지을 수 있는 화면 비율이 이보다 적으면 맞추지 않음


def matched(a, b):
    """a, b 에서 같은 내용인 점들의 색: (b 값들, a 값들, 짝지어진 화면 비율). BGR float32."""
    ra = cv2.resize(a, SIZE, interpolation=cv2.INTER_AREA)
    rb = cv2.resize(b, SIZE, interpolation=cv2.INTER_AREA)
    ga, gb = gray_norm(ra), gray_norm(rb)
    fab, fba = flow(ga, gb), flow(gb, ga)
    ok = valid_mask(fab, fba, tol=1.0)
    bw = warp(rb, fab)
    return bw[ok].astype(np.float32), ra[ok].astype(np.float32), float(ok.mean())


def _fit_curves(bv, av, bins=BINS, min_n=MIN_N):
    luts = []
    edges = np.linspace(0, 256, bins + 1)
    for c in range(3):
        x, y = bv[:, c], av[:, c]
        cx, cy, cw = [], [], []
        for i in range(bins):
            m = (x >= edges[i]) & (x < edges[i + 1])
            if m.sum() >= min_n:
                cx.append(np.median(x[m]))
                cy.append(np.median(y[m]))
                cw.append(float(m.sum()))
        if len(cx) < 2:                          # 자료가 너무 적으면 전체 비율만
            g = y.mean() / max(x.mean(), 1e-3)
            luts.append(np.clip(np.arange(256) * g, 0, 255).astype(np.float32))
            continue
        # 단조 증가로 만들기 (가중 평균으로 뒤집힌 구간을 합침)
        ys, ws, xs = list(map(float, cy)), list(cw), [[v] for v in cx]
        i = 0
        while i < len(ys) - 1:
            if ys[i] > ys[i + 1]:
                w = ws[i] + ws[i + 1]
                ys[i] = (ys[i] * ws[i] + ys[i + 1] * ws[i + 1]) / w
                ws[i] = w
                xs[i] += xs[i + 1]
                del ys[i + 1], ws[i + 1], xs[i + 1]
                i = max(i - 1, 0)
            else:
                i += 1
        px = np.array([np.mean(v) for v in xs])
        py = np.array(ys)
        g = y.mean() / max(x.mean(), 1e-3)
        v = np.arange(256, dtype=np.float64)
        lut = np.interp(v, px, py)
        lut[v < px[0]] = py[0] + (v[v < px[0]] - px[0]) * g          # 자료 없는 끝은 전체 비율로 잇기
        lut[v > px[-1]] = py[-1] + (v[v > px[-1]] - px[-1]) * g
        lut = cv2.GaussianBlur(lut.reshape(1, -1).astype(np.float32), (0, 0), 4).ravel()
        lut = np.clip(lut, v * 0.65 - 8, v * 1.45 + 8)                 # 무리한 보정 방지
        lut = np.maximum.accumulate(np.clip(lut, 0, 255))
        luts.append(lut.astype(np.float32))
    return np.stack(luts)


def _tri(vals):
    p = np.clip(vals, 0, 255) / 255.0 * (N3 - 1)
    i0 = np.minimum(np.floor(p).astype(np.int64), N3 - 2)
    return i0, p - i0


def _apply_curves_f(vals, luts):
    out = np.empty_like(vals, dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(vals[..., c], np.arange(256), luts[c])
    return out


def _gauss3(a, sigma=1.0):
    """3차원 배열 가우시안 흐림 (scipy.ndimage.gaussian_filter 와 같은 결과, 가장자리는 거울 반사)."""
    r = int(4.0 * sigma + 0.5)
    x = np.arange(-r, r + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    out = np.asarray(a, np.float64)
    for ax in range(3):
        pad = [(0, 0)] * 3
        pad[ax] = (r, r)
        p = np.pad(out, pad, mode="symmetric")
        n = out.shape[ax]
        acc = np.zeros_like(out)
        for j, w in enumerate(k):
            acc += w * np.take(p, np.arange(j, j + n), axis=ax)
        out = acc
    return out


def _fit_grid(bv, av, luts, lam=LAM):
    gaussian_filter = _gauss3
    cb = _apply_curves_f(bv, luts)
    r = av - cb
    i0, t = _tri(cb)
    acc = np.zeros((N3, N3, N3, 3))
    wsum = np.zeros((N3, N3, N3))
    for dz in (0, 1):
        for dy in (0, 1):
            for dx in (0, 1):
                w = (t[:, 0] if dz else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * \
                    (t[:, 2] if dx else 1 - t[:, 2])
                idx = (i0[:, 0] + dz, i0[:, 1] + dy, i0[:, 2] + dx)
                np.add.at(wsum, idx, w)
                for c in range(3):
                    np.add.at(acc[..., c], idx, w * r[:, c])
    ws = gaussian_filter(wsum, 1.0)
    grid = np.stack([gaussian_filter(acc[..., c], 1.0) for c in range(3)], -1) / (ws[..., None] + lam)
    return np.clip(grid, -LIMIT, LIMIT).astype(np.float32)


def _grid_table(grid):
    """17^3 격자 -> 128^3 표 (int16). 표의 칸 k 는 곡선을 거친 값 2k~2k+1 에 해당한다 (삼선형 보간)."""
    centers = np.clip((np.arange(Q) * (256 / Q) + (256 / Q - 1) / 2) / 255.0 * (N3 - 1), 0, N3 - 1)
    i0 = np.minimum(np.floor(centers).astype(np.int64), N3 - 2)
    t = centers - i0
    tab = np.zeros((Q, Q, Q, 3), np.float64)
    for dz in (0, 1):
        wz = (t if dz else 1 - t)[:, None, None, None]
        for dy in (0, 1):
            wy = (t if dy else 1 - t)[None, :, None, None]
            for dx in (0, 1):
                wx = (t if dx else 1 - t)[None, None, :, None]
                tab += wz * wy * wx * grid[np.ix_(i0 + dz, i0 + dy, i0 + dx)]
    return np.round(tab).astype(np.int16).reshape(Q * Q * Q, 3)


def delta_e(x, y):
    """평균 ΔE (CIE76, Lab)."""
    lab = lambda v: cv2.cvtColor((np.clip(v, 0, 255).astype(np.float32) / 255.0).reshape(-1, 1, 3),
                                 cv2.COLOR_BGR2Lab).reshape(-1, 3)
    return float(np.linalg.norm(lab(x) - lab(y), axis=1).mean())


class Grade:
    """뒤 영상에 적용할 색감 맞춤. 만들 수 없으면 ok=False 이고 apply 는 원본을 그대로 돌려준다."""

    def __init__(self, a_frames, b_frames):
        pairs = [matched(a, b) for a, b in zip(a_frames, b_frames)]
        valid = [p for p in pairs if p[2] >= MIN_VALID]
        self.ok = bool(valid)
        self.info = {"valid": round(max(p[2] for p in pairs), 3) if pairs else 0.0}
        self.drift_luts = None
        if not self.ok:
            return
        bv = np.concatenate([p[0] for p in valid])
        av = np.concatenate([p[1] for p in valid])
        self.luts = _fit_curves(bv, av)
        self.grid = _fit_grid(bv, av, self.luts)
        self.table = _grid_table(self.grid)
        # 맞추기 전후의 색 차이 (이음매 짝 기준)
        sel = np.random.default_rng(0).choice(len(bv), min(len(bv), 20000), replace=False)
        after = self._apply_vals(bv[sel])
        self.info.update(samples=int(len(bv)), de_before=round(delta_e(bv[sel], av[sel]), 2),
                         de_after=round(delta_e(after, av[sel]), 2))

    def _apply_vals(self, vals):
        cb = np.clip(np.round(_apply_curves_f(vals, self.luts)), 0, 255).astype(np.int64)
        q = cb // (256 // Q)
        res = self.table[(q[:, 0] * Q + q[:, 1]) * Q + q[:, 2]]
        return np.clip(cb + res, 0, 255).astype(np.float32)

    def set_drift(self, gains):
        """gains[k]: 뒤 영상 b+k 번에 곱하면 b 번의 색 수준이 되는 채널별 비율. 프레임별 곡선 표를 미리 만든다."""
        v = np.arange(256, dtype=np.float32)
        self.drift_luts = []
        for g in gains:
            lut = np.stack([np.interp(np.clip(v * g[c], 0, 255), v, self.luts[c]) for c in range(3)])
            self.drift_luts.append(np.clip(np.round(lut), 0, 255).astype(np.uint8))
        self._base_lut = self.drift_luts[0] if self.drift_luts else \
            np.clip(np.round(self.luts), 0, 255).astype(np.uint8)

    def apply(self, frame, k=0):
        """뒤 영상 b+k 번 프레임(BGR uint8)에 색감 맞춤을 적용한다."""
        if not self.ok:
            return frame
        if self.drift_luts is None:
            self.set_drift([np.ones(3)])
        luts = self.drift_luts[min(max(k, 0), len(self.drift_luts) - 1)]
        lut = np.stack([luts[c] for c in range(3)], 1).reshape(1, 256, 3).astype(np.uint8)
        out = np.empty_like(frame)

        def band(y):                                                 # 가로 띠로 나눠 여러 코어로 (화소마다 따로 하는 계산이라 결과는 같다)
            for y0 in range(y.start, y.stop, 16):                    # 작은 덩이로: 큰 표를 찾는 동안 기억 장치를 덜 오간다
                z = slice(y0, min(y.stop, y0 + 16))
                cb = cv2.LUT(frame[z], lut)
                q = (cb >> 1).astype(np.intp)                        # Q=128: 0~255 -> 0~127
                res = np.take(self.table, (q[..., 0] * Q + q[..., 1]) * Q + q[..., 2], axis=0, mode="clip")
                res += cb
                out[z] = np.clip(res, 0, 255, out=res)
        par.rows(band, frame.shape[0])
        return out

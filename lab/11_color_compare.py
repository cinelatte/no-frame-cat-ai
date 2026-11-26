"""색감 맞춤 방식 비교 시험 (프로그램 코드는 바꾸지 않음).

  0 보정 안 함
  지금 방식 : 빨강·초록·파랑 비율(3개 숫자)을 이음매에서 맞추고 1초에 걸쳐 풀어 원래 색으로 돌아감
  ① 색 곡선 : 채널마다 어두운 곳~밝은 곳을 따로 맞추는 곡선, 뒤 영상 전체에 계속 적용
  ② 3D 색 지도 : ① 위에 색마다 남는 차이를 3차원 표(17x17x17)로 더 맞춤, 뒤 영상 전체에 계속 적용

곡선과 색 지도는 이음매 한 순간(같은 순간인 앞·뒤 프레임 한 쌍)에서만 만들고, 나머지 프레임으로 평가한다.
색 차이는 같은 내용끼리 짝지은 점들의 평균 ΔE(CIE Lab, 1 이하면 눈으로 구분 어려움, 2~3 이상이면 보임).
"""
import sys, json
import numpy as np, cv2
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc.io import FrameSource
from nfc.flowutil import flow, gray_norm, warp, valid_mask, smoothstep

S = (640, 360)


def small(f):
    return cv2.resize(f, S, interpolation=cv2.INTER_AREA)


def matched(a, b):
    """a, b 에서 같은 내용인 점들의 색 (b 값들, a 값들) — BGR float."""
    ra, rb = small(a), small(b)
    ga, gb = gray_norm(ra), gray_norm(rb)
    fab, fba = flow(ga, gb), flow(gb, ga)
    ok = valid_mask(fab, fba, tol=1.0)
    bw = warp(rb, fab)
    return bw[ok].astype(np.float32), ra[ok].astype(np.float32)


# ---------------------------------------------------------------- 방식들
def fit_gain(bv, av):
    return av.mean(0) / np.maximum(bv.mean(0), 1e-3)


def fit_curves(bv, av, bins=32, min_n=40):
    """채널마다 b 값 -> a 값 곡선(0~255 표). 구간별 중앙값 + 단조 증가 + 부드럽게."""
    luts = []
    edges = np.linspace(0, 256, bins + 1)
    for c in range(3):
        x, y = bv[:, c], av[:, c]
        cx, cy, cw = [], [], []
        for i in range(bins):
            m = (x >= edges[i]) & (x < edges[i + 1])
            if m.sum() >= min_n:
                cx.append(np.median(x[m])); cy.append(np.median(y[m])); cw.append(m.sum())
        cx, cy, cw = map(np.array, (cx, cy, cw))
        # 단조 증가 (가중 PAV)
        yy, ww, xx = list(cy.astype(float)), list(cw.astype(float)), [[v] for v in cx]
        i = 0
        while i < len(yy) - 1:
            if yy[i] > yy[i + 1]:
                w = ww[i] + ww[i + 1]
                yy[i] = (yy[i] * ww[i] + yy[i + 1] * ww[i + 1]) / w; ww[i] = w; xx[i] += xx[i + 1]
                del yy[i + 1], ww[i + 1], xx[i + 1]
                i = max(i - 1, 0)
            else:
                i += 1
        px = np.array([np.mean(v) for v in xx]); py = np.array(yy)
        # 자료 없는 끝부분은 전체 비율(gain)로 이어 붙임
        g = y.mean() / max(x.mean(), 1e-3)
        lo_x, hi_x = px[0], px[-1]
        xs = np.arange(256, dtype=np.float32)
        lut = np.interp(xs, px, py)
        lut[xs < lo_x] = py[0] + (xs[xs < lo_x] - lo_x) * g
        lut[xs > hi_x] = py[-1] + (xs[xs > hi_x] - hi_x) * g
        lut = cv2.GaussianBlur(lut.reshape(1, -1), (0, 0), 4).ravel()
        lut = np.maximum.accumulate(np.clip(lut, 0, 255))
        luts.append(lut.astype(np.float32))
    return np.stack(luts)          # (3,256)


def apply_curves(vals, luts):
    out = np.empty_like(vals, dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(vals[..., c], np.arange(256), luts[c])
    return out


N3 = 17


def _tri(vals):
    """색 값(0~255) -> 17^3 격자 좌표와 8개 꼭짓점 가중치."""
    p = np.clip(vals, 0, 255) / 255.0 * (N3 - 1)
    i0 = np.minimum(np.floor(p).astype(int), N3 - 2)
    t = p - i0
    return i0, t


def fit_lut3d(bv, av, luts, lam=30.0, sigma=1.0, limit=20.0):
    cb = apply_curves(bv, luts)
    r = av - cb
    i0, t = _tri(cb)
    acc = np.zeros((N3, N3, N3, 3)); wsum = np.zeros((N3, N3, N3))
    for dz in (0, 1):
        for dy in (0, 1):
            for dx in (0, 1):
                w = (t[:, 0] if dz else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * (t[:, 2] if dx else 1 - t[:, 2])
                idx = (i0[:, 0] + dz, i0[:, 1] + dy, i0[:, 2] + dx)
                np.add.at(wsum, idx, w)
                for c in range(3):
                    np.add.at(acc[..., c], idx, w * r[:, c])
    from scipy.ndimage import gaussian_filter
    ws = gaussian_filter(wsum, sigma)
    grid = np.stack([gaussian_filter(acc[..., c], sigma) for c in range(3)], -1) / (ws[..., None] + lam)
    return np.clip(grid, -limit, limit).astype(np.float32)


def apply_lut3d(vals, luts, grid):
    cb = apply_curves(vals, luts)
    shp = cb.shape
    flat = cb.reshape(-1, 3)
    i0, t = _tri(flat)
    out = np.zeros_like(flat)
    for dz in (0, 1):
        for dy in (0, 1):
            for dx in (0, 1):
                w = (t[:, 0] if dz else 1 - t[:, 0]) * (t[:, 1] if dy else 1 - t[:, 1]) * (t[:, 2] if dx else 1 - t[:, 2])
                out += w[:, None] * grid[i0[:, 0] + dz, i0[:, 1] + dy, i0[:, 2] + dx]
    return np.clip(flat + out, 0, 255).reshape(shp)


def delta_e(x, y):
    lab = lambda v: cv2.cvtColor((np.clip(v, 0, 255).astype(np.float32) / 255.0).reshape(-1, 1, 3), cv2.COLOR_BGR2Lab).reshape(-1, 3)
    return float(np.linalg.norm(lab(x) - lab(y), axis=1).mean())


def methods(fit_pairs):
    bv = np.concatenate([p[0] for p in fit_pairs]); av = np.concatenate([p[1] for p in fit_pairs])
    g = fit_gain(bv, av); luts = fit_curves(bv, av); grid = fit_lut3d(bv, av, luts)
    return g, luts, grid


def correct(vals, how, g, luts, grid, k=0, fade=30):
    if how == "none":
        return vals
    if how == "now":
        amt = 1 - smoothstep(k / fade) if k >= 0 else 1.0
        return np.clip(vals * np.exp(np.log(g) * amt), 0, 255)
    if how == "curves":
        return apply_curves(vals, luts)
    return apply_lut3d(vals, luts, grid)


HOW = ["none", "now", "curves", "lut"]


if __name__ == "__main__":
    import time
    out = {}
    U = "/mnt/user-data/uploads/"
    # ---------------- 실제 두 씬: 이음매 A286 = B1 에서 만들고, 겹치는 나머지 프레임(B2~B14)으로 평가
    A, B = FrameSource(U + "0ef57f38-scene1_1080.mp4"), FrameSource(U + "d595d05e-scene2_1080.mp4")
    a0, b0 = 286, 1
    t = time.time()
    g, luts, grid = methods([matched(A.get(a0), B.get(b0))])
    print("fit %.1fs" % (time.time() - t), "gain", np.round(g, 3))
    real = {h: [] for h in HOW}
    for k in range(-1, 14):
        bv, av = matched(A.get(a0 + k), B.get(b0 + k))
        for h in HOW:
            real[h].append(delta_e(correct(bv, h, g, luts, grid, max(k, 0)), av))
    out["real"] = {h: {"seam": round(real[h][1], 2), "holdout_mean": round(float(np.mean(real[h][3:])), 2)} for h in HOW}
    print("실제 두 씬", json.dumps(out["real"], ensure_ascii=False))
    out["real_params"] = {"gain": g.tolist(), "luts": luts[:, ::32].round(1).tolist()}
    np.save("/home/claude/work/color/real_fit.npy", {"g": g, "luts": luts, "grid": grid}, allow_pickle=True)

    # ---------------- 정답을 아는 시험: 2번 영상 = scene1 180번부터를 밝기·감마·화면 크기를 바꿔 다시 만든 것
    T2 = "/home/claude/work/t2/"
    X, Y = FrameSource(T2 + "1번 영상.mp4"), FrameSource(T2 + "2번 영상.mp4")
    R = FrameSource(U + "0ef57f38-scene1_1080.mp4")          # 정답(원본 색)
    xs, ys = 190, 10                                          # 이음매: 1번 190 = 2번 10
    g2, luts2, grid2 = methods([matched(X.get(xs), Y.get(ys))])
    print("시험 gain", np.round(g2, 3))
    syn = {h: [] for h in HOW}
    ks = list(range(0, 110, 5))
    for k in ks:
        bv, av = matched(R.get(180 + ys + k), Y.get(ys + k))
        for h in HOW:
            syn[h].append(round(delta_e(correct(bv, h, g2, luts2, grid2, k), av), 2))
    out["syn"] = {"k": ks, **syn}
    print("시험", json.dumps({h: [syn[h][0], syn[h][6], float(np.mean(syn[h][7:]))] for h in HOW}, ensure_ascii=False))
    np.save("/home/claude/work/color/syn_fit.npy", {"g": g2, "luts": luts2, "grid": grid2}, allow_pickle=True)
    json.dump(out, open("/home/claude/work/color/result.json", "w"), ensure_ascii=False, indent=1)

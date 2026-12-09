"""색감만 맞추기: 이음매 없이, 맞출 컷 전체를 기준 컷의 색감으로 바꾼다.

같은 장소를 다른 각도에서 찍은 컷을 생각하고 만들었다.

1. 두 컷에서 고르게 장면을 뽑는다 (컷 전체의 평균을 보기 위해).
2. 장면끼리 같은 물체의 같은 점을 찾아 짝짓는다 (SIFT 특징점 + 두 시점 기하 검사).
   짝지은 점 주변의 색을 모아 "맞출 컷 색 -> 기준 컷 색" 변환을 만든다 (이음매 색감 맞춤과 같은
   색 곡선 + 색별 보정, 자료가 성긴 만큼 더 조심스럽게).
   짝이 조금뿐이면(구도가 많이 다른 숏끼리 등) 채널별 밝기·대비만 맞추고, 그것도 실제로 색 차이를 줄이지 못하면
   (짝지은 점의 절반으로 만든 변환을 나머지 절반으로 검사) 바꾸지 않는다.
3. 짝지은 점이 거의 없거나 채널별 변환도 색 차이를 줄이지 못하면 (장면이 다른 영상), 같은 밝기의 곳끼리
   색 기울기를 비교하는 방식(scenetone)으로 맞춘다. 옮기는 양에 한도가 있고 피부는 덜 옮긴다.

강도(0~1)는 원본과 맞춘 결과를 섞는 비율이다.
"""
import os
import uuid

import cv2
import numpy as np

from . import grade as G
from . import io as _io
from .io import Cancelled, FrameSource, VideoError, Writer, output_path, run
from .scenetone import SceneTone

SAMPLES = 8            # 컷마다 뽑는 장면 수
WIDTH = 640            # 짝짓기용 축소 폭
MIN_PAIRS = 300        # 이만큼 짝지어지면 색 곡선 + 색별 보정
MIN_LINEAR = 30        # 이만큼이면 채널별 밝기·대비만, 이보다 적으면 분포 맞춤
LINEAR_GAIN = 0.15     # 검사에서 색 차이(ΔE)가 이만큼은 줄어야 적용
PATCH = 7              # 점 주변 색을 볼 칸 크기
MAX_STD = 18.0         # 점 주변이 이보다 얼룩덜룩하면 (경계선 위) 쓰지 않음
SUFFIX = "ColorMatch"


def _small(f):
    h, w = f.shape[:2]
    return cv2.resize(f, (WIDTH, max(2, round(h * WIDTH / w))), interpolation=cv2.INTER_AREA)


def sample(src, k=SAMPLES):
    """컷 앞뒤 5% 를 빼고 고르게 k 장."""
    lo, hi = int(src.n * 0.05), max(int(src.n * 0.95) - 1, 0)
    idx = sorted(set(np.linspace(lo, max(lo, hi), k).round().astype(int).tolist()))
    return [_small(src.get(i)) for i in idx]


class _Feat:
    def __init__(self, f, sift):
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        self.kp, self.des = sift.detectAndCompute(g, None)
        self.pts = np.float32([k.pt for k in self.kp]) if self.kp else np.zeros((0, 2), np.float32)
        self.med = cv2.medianBlur(f, PATCH)
        gf = g.astype(np.float32)
        m = cv2.blur(gf, (PATCH, PATCH))
        self.std = np.sqrt(np.maximum(cv2.blur(gf * gf, (PATCH, PATCH)) - m * m, 0))

    def colors(self, pts):
        x = np.clip(np.round(pts[:, 0]).astype(int), 0, self.med.shape[1] - 1)
        y = np.clip(np.round(pts[:, 1]).astype(int), 0, self.med.shape[0] - 1)
        return self.med[y, x].astype(np.float32), self.std[y, x]


def pairs(ref_frames, tgt_frames, cancel=None):
    """같은 물체의 같은 점끼리 짝지은 색: (맞출 컷 색들, 기준 컷 색들). BGR float32."""
    sift = cv2.SIFT_create(nfeatures=1500)
    rf = [_Feat(f, sift) for f in ref_frames]
    tf = [_Feat(f, sift) for f in tgt_frames]
    bf = cv2.BFMatcher(cv2.NORM_L2)
    tv, rv = [], []
    for t in tf:
        if t.des is None or len(t.kp) < 8:
            continue
        for r in rf:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if r.des is None or len(r.kp) < 8:
                continue
            mm = bf.knnMatch(t.des, r.des, k=2)
            good = [m[0] for m in mm if len(m) == 2 and m[0].distance < 0.75 * m[1].distance]
            if len(good) < 12:
                continue
            pt = t.pts[[m.queryIdx for m in good]]
            pr = r.pts[[m.trainIdx for m in good]]
            F, mask = cv2.findFundamentalMat(pt, pr, cv2.FM_RANSAC, 1.5, 0.995)
            if F is None or mask is None:
                continue
            ok = mask.ravel().astype(bool)
            if ok.sum() < 10:
                continue
            ct, st = t.colors(pt[ok])
            cr, sr = r.colors(pr[ok])
            flat = (st < MAX_STD) & (sr < MAX_STD)
            tv.append(ct[flat])
            rv.append(cr[flat])
    if not tv:
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32)
    return np.concatenate(tv), np.concatenate(rv)


def _dist_curves(tgt_frames, ref_frames):
    """두 컷 전체의 채널별 밝기 분포를 맞추는 곡선 (짝지을 물체가 모자랄 때)."""
    tp = np.concatenate([f.reshape(-1, 3) for f in tgt_frames]).astype(np.float32)
    rp = np.concatenate([f.reshape(-1, 3) for f in ref_frames]).astype(np.float32)
    q = np.linspace(0.5, 99.5, 100)
    v = np.arange(256, dtype=np.float64)
    luts = []
    for c in range(3):
        x = np.percentile(tp[:, c], q)
        y = np.percentile(rp[:, c], q)
        x = np.maximum.accumulate(x + np.arange(len(x)) * 1e-4)    # 같은 값이 겹치면 살짝 벌림
        lut = np.interp(v, x, y)
        lo_g = y[0] / max(x[0], 1.0)
        hi_g = (255 - y[-1]) / max(255 - x[-1], 1.0)
        lut[v < x[0]] = v[v < x[0]] * lo_g
        lut[v > x[-1]] = 255 - (255 - v[v > x[-1]]) * hi_g
        lut = cv2.GaussianBlur(lut.reshape(1, -1).astype(np.float32), (0, 0), 6).ravel()
        lut = np.clip(lut, v * 0.65 - 8, v * 1.45 + 8)
        luts.append(np.maximum.accumulate(np.clip(lut, 0, 255)).astype(np.float32))
    return np.stack(luts)


def _linear_luts(tv, rv):
    """채널마다 y = g*x + o (튀는 점 20% 는 빼고 두 번 맞춤). 기울기는 0.8~1.25 로 제한."""
    v = np.arange(256, dtype=np.float32)
    luts = []
    for c in range(3):
        x, y = tv[:, c].astype(np.float64), rv[:, c].astype(np.float64)
        keep = np.ones(len(x), bool)
        for _ in range(2):
            g, o = np.polyfit(x[keep], y[keep], 1)
            g = float(np.clip(g, 0.8, 1.25))
            o = float(np.median(y[keep] - g * x[keep]))
            r = np.abs(y - (g * x + o))
            keep = r <= np.percentile(r, 80)
        luts.append(np.clip(g * v + o, 0, 255).astype(np.float32))
    return np.stack(luts)


def _apply_luts(vals, luts):
    return G._apply_curves_f(vals, luts)


def _linear_checked(tv, rv):
    """절반으로 맞추고 나머지 절반으로 검사해서, 색 차이가 실제로 줄어들 때만 채널별 변환을 돌려준다."""
    idx = np.random.default_rng(0).permutation(len(tv))
    h = len(idx) // 2
    gain = 0.0
    for tr, te in ((idx[:h], idx[h:]), (idx[h:], idx[:h])):
        l = _linear_luts(tv[tr], rv[tr])
        gain += G.delta_e(tv[te], rv[te]) - G.delta_e(_apply_luts(tv[te], l), rv[te])
    gain /= 2
    return (_linear_luts(tv, rv) if gain >= LINEAR_GAIN else None), round(float(gain), 2)


class ColorMatch:
    """맞출 컷 -> 기준 컷 색감 변환. info 에 방식과 짝 수, 맞추기 전후 색 차이(ΔE)를 담는다."""

    def __init__(self, ref_frames, tgt_frames, cancel=None):
        tv, rv = pairs(ref_frames, tgt_frames, cancel)
        self.info = {"pairs": int(len(tv))}
        ident = np.tile(np.arange(256, dtype=np.float32), (3, 1))
        if len(tv) >= MIN_PAIRS:
            self.info["method"] = "pairs"
            self.luts = G._fit_curves(tv, rv, bins=16, min_n=12)
            self.grid = G._fit_grid(tv, rv, self.luts, lam=60.0)
        else:
            luts, gain = _linear_checked(tv, rv) if len(tv) >= MIN_LINEAR else (None, None)
            if luts is not None:
                self.info.update(method="linear", check_gain=gain)
                self.luts = luts
            else:
                # 같은 물체로는 맞출 근거가 부족 -> 같은 밝기·재질끼리 비교하는 방식 (장면이 다른 영상)
                st = SceneTone(ref_frames, tgt_frames)
                self.info.update(method="scene", **st.info)
                if gain is not None:
                    self.info["check_gain"] = gain
                self.luts = ident
                self._scene_table = st.table(G.Q)
            self.grid = np.zeros((G.N3, G.N3, G.N3, 3), np.float32)
        self.table = getattr(self, "_scene_table", None)
        if self.table is None:
            self.table = G._grid_table(self.grid)
        self.lut8 = np.clip(np.round(self.luts), 0, 255).astype(np.uint8)
        if len(tv):
            sel = np.random.default_rng(0).choice(len(tv), min(len(tv), 20000), replace=False)
            self.info.update(de_before=round(G.delta_e(tv[sel], rv[sel]), 2),
                             de_after=round(G.delta_e(self._apply_vals(tv[sel]), rv[sel]), 2))

    def _apply_vals(self, vals):
        cb = np.clip(np.round(G._apply_curves_f(vals, self.luts)), 0, 255).astype(np.int64)
        q = cb // (256 // G.Q)
        return np.clip(cb + self.table[(q[:, 0] * G.Q + q[:, 1]) * G.Q + q[:, 2]], 0, 255).astype(np.float32)

    def apply(self, frame, strength=1.0):
        """프레임(BGR uint8)에 강도 strength(0~1) 만큼 적용한다."""
        s = float(min(max(strength, 0.0), 1.0))
        if s <= 0:
            return frame
        ch = cv2.split(frame)
        cb = cv2.merge([cv2.LUT(ch[c], self.lut8[c]) for c in range(3)])
        q = (cb >> 1).astype(np.uint32)
        out = np.clip(cb.astype(np.int16) + self.table[(q[..., 0] * G.Q + q[..., 1]) * G.Q + q[..., 2]],
                      0, 255).astype(np.uint8)
        if s >= 1:
            return out
        return cv2.addWeighted(out, s, frame, 1 - s, 0)


def render(path, cm, strength, out_path=None, progress=None, cancel=None):
    """맞출 컷 전체에 색감을 적용해 '원본이름_ColorMatch.mp4' 로 저장한다 (소리 포함)."""
    src = FrameSource(path)
    out_path = out_path or output_path(path, SUFFIX, ".mp4")
    tmp = os.path.join(os.path.dirname(os.path.abspath(out_path)), f".nfc_{uuid.uuid4().hex[:8]}.mp4")
    w = Writer(tmp, src.W, src.H, src.fps, src.info["vbitrate"], src.info["color"])
    try:
        for n in range(src.n):
            if cancel is not None and cancel.is_set():
                w.close_quietly()
                raise Cancelled()
            w.write(cm.apply(src.get(n), strength))
            if progress and n % 10 == 0:
                progress(0.97 * n / max(1, src.n))
        w.close()
        if src.info["audio"]:
            cmd = [_io.FFMPEG, "-v", "error", "-y", "-i", tmp, "-i", path, "-map", "0:v", "-map", "1:a:0",
                   "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", out_path]
        else:
            cmd = [_io.FFMPEG, "-v", "error", "-y", "-i", tmp, "-c", "copy", "-movflags", "+faststart", out_path]
        if run(cmd).returncode != 0:
            raise VideoError("영상을 저장하지 못했습니다.")
    finally:
        src.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    return out_path

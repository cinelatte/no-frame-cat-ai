"""장면이 다른 숏의 색감·선명도 맞추기 (Claude가 scene9cut5 cut2→cut3에 한 방식을 그대로 옮김).

색: 화면을 피부 · 따뜻한 옷감(어두운 갈색 계열) · 차가운 밤 배경 · 나머지 네 영역으로 부드럽게 나눠,
    영역마다 기준 컷과의 색(a·b) 차이를 옮긴다. 피부 밝기는 1초 단위로 기준 컷 피부 밝기 분포에 맞춘다
    (줌인처럼 화면에 담긴 내용이 바뀌어 생기는 전체 밝기 변화는 건드리지 않음).
선명도: 초점이 맞은 곳(얼굴·옷감)의 잔결을 기준 컷 얼굴만큼 살린다. 큰 윤곽은 한도를 둬 흰 테두리를 막고,
    아주 작은 떨림(노이즈)과 어두운 밤 배경·밝게 번들거리는 곳은 키우지 않는다.

RegionMatch(ref_src, tgt_src) → .apply(frame, i, color=1.0, sharp=1.0)   (i: 맞출 컷 안의 프레임 번호, 24fps)
"""
import cv2
import numpy as np

FPS = 24
QS = np.array([5, 15, 30, 50, 70, 85, 95], np.float32)
SKIN_K = 0.8          # 피부 밝기 분포를 옮기는 비율
SKIN_AB = 0.9         # 피부 색조를 옮기는 비율
DET_SIG = 1.2
DET_MAX = 5.0         # 한 점에서 더하는 밝기 한도 (L) — 큰 윤곽 흰 테두리 막기
DET_CORE = 0.12       # 이보다 작은 떨림은 키우지 않음 (노이즈)
FOCUS_MAX = 0.4       # 얼굴 없이 잴 때의 최대
GAIN_MAX = 0.9        # 잔결을 키우는 최대 정도 (0.9 → 약 1.9배)
W_BLUR = 14           # 영역 무게를 공간적으로 부드럽게 (1080 기준 화소)
SMALL = (480, 270)


def _sig(x):
    return 1 / (1 + np.exp(-np.clip(x, -40, 40)))


def lab_of(bgr):
    mx = 65535.0 if bgr.dtype == np.uint16 else 255.0
    return cv2.cvtColor(bgr.astype(np.float32) / mx, cv2.COLOR_BGR2Lab)


def memb(lab):
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    skin = _sig((L - 27) / 3) * _sig((a - 2) / 1.2) * _sig((b + 0.5) / 1.2)
    warm = _sig((27 - L) / 3) * _sig((L - 5) / 2) * _sig((b + 1.0) / 1.2) * _sig((a + 0.5) / 1.2)
    cool = _sig((-b - 2.5) / 1.2) * _sig((40 - L) / 4)
    rest = np.clip(1 - skin - warm - cool, 0, 1)
    return skin, warm, cool, rest


def _small(f):
    return cv2.resize(f, SMALL, interpolation=cv2.INTER_AREA)


def _region_means(frames):
    x = np.concatenate([lab_of(_small(f)).reshape(-1, 3) for f in frames])
    ms = np.stack(memb(x), -1)
    out, frac = [], []
    for r in range(4):
        w = ms[:, r:r + 1]
        out.append(((x * w).sum(0) / max(float(w.sum()), 1e-6)).astype(np.float64))
        frac.append(float(w.mean()))
    return out, frac


def _skin(frames):
    """피부(무게 0.6 넘는 곳)의 밝기 백분위 · 색조 가운데값 · 잔결(σ1) · 얼굴 크기(화소, 원래 크기 기준)."""
    xs, dets, sizes, af, bf = [], [], [], [], []
    for f in frames:
        s = _small(f)
        x = lab_of(s)
        m = memb(x)[0] > 0.6
        if m.sum() < 60:
            continue
        xs.append(x[m])
        af.append(float(np.median(x[m][:, 1]))); bf.append(float(np.median(x[m][:, 2])))
        lab = lab_of(f)
        mf = cv2.resize(m.astype(np.uint8), (f.shape[1], f.shape[0]), interpolation=cv2.INTER_NEAREST)
        mf = cv2.erode(mf, np.ones((9, 9), np.uint8)) > 0
        if mf.sum() > 400:
            L = lab[..., 0]
            dets.append(float(np.abs(L - cv2.GaussianBlur(L, (0, 0), 1.0))[mf].mean()))
            sizes.append(float(np.sqrt(mf.sum())))
    if not xs:
        return None
    x = np.concatenate(xs)
    # 색조: 장마다의 가운데값을 고르게 평균 (얼굴이 크게 찍힌 장에 끌려가지 않게)
    return {"q": np.percentile(x[:, 0], QS).astype(np.float64), "a": float(np.mean(af)), "b": float(np.mean(bf)),
            "det": float(np.mean(dets)) if dets else None, "size": float(np.mean(sizes)) if sizes else None}


def _focus_detail(frames):
    """피부가 없을 때: 초점이 가장 잘 맞은 곳(상위 15%)의 잔결."""
    out = []
    for f in frames:
        L = lab_of(f)[..., 0]
        d = np.abs(L - cv2.GaussianBlur(L, (0, 0), 1.0))
        foc = cv2.GaussianBlur(d, (0, 0), 8)
        m = foc >= np.percentile(foc, 85)
        out.append(float(d[m].mean()))
    return float(np.mean(out)) if out else None


def _gain(ref, tgt):
    """기준 잔결 / 대상 잔결 → 키울 정도. 대상 얼굴이 더 크면(더 가까이 찍음) 기준을 그만큼 덜 요구한다."""
    if not ref or not tgt or tgt <= 1e-6:
        return 0.0
    r = ref / tgt
    return float(np.clip(r - 1, 0, 1.0) * GAIN_MAX)


def sharp_stats(frames):
    """한 컷의 선명도 재료 (컷 체크리스트용, 몇 장): 피부 잔결·얼굴 크기, 초점 맞은 곳 잔결."""
    sk = _skin(frames)
    fd = _focus_detail(frames)
    return {"det": sk["det"] if sk else None, "size": sk["size"] if sk else None, "focus": fd}


def sharp_gain(r, t):
    """기준 컷 r → 맞출 컷 t (sharp_stats): {"by", "ref", "tgt", "gain"} — RegionMatch와 같은 기준."""
    rd, td = r.get("focus"), t.get("focus")
    foc = {"by": "초점 맞은 곳", "ref": round(rd or 0, 3), "tgt": round(td or 0, 3),
           "gain": round(min(FOCUS_MAX, 0.5 * _gain(rd, td)), 2)}
    if r.get("det") and t.get("det"):
        sz = t["size"]
        ref_d = r["det"] * (min(1.0, (r["size"] or sz or 1) / (sz or 1)) ** 0.5 if sz else 1.0)
        face = {"by": "얼굴", "ref": round(r["det"], 3), "tgt": round(t["det"], 3), "gain": round(_gain(ref_d, t["det"]), 2)}
        # 피부색으로 찾은 '얼굴'이 실제로는 갈색 옷·얼음일 때가 있다 (장면 10 컷2-2: 얼굴 0.0) — 얼굴로 차이가 없으면 초점 맞은 곳으로
        return face if face["gain"] > 0 or foc["gain"] <= 0 else foc
    return foc


def measure_sharp(ref, tgt):
    return sharp_gain(sharp_stats(ref), sharp_stats(tgt))


class RegionMatch:
    method = "region"

    def __init__(self, ref_src, tgt_src, cancel=None):
        def chk():
            if cancel is None:
                return
            hit = cancel.is_set() if hasattr(cancel, "is_set") else cancel()
            if hit:
                raise RuntimeError("cancelled")

        def frames(src, idx):
            out = []
            for i in idx:
                chk()
                out.append(src.get(int(np.clip(i, 0, src.n - 1))))
            return out
        rn, tn = ref_src.n, tgt_src.n
        ref = frames(ref_src, np.linspace(int(rn * .05), max(int(rn * .95) - 1, 0), 12).round())
        tidx = [int(x) for x in np.linspace(int(tn * .05), max(int(tn * .95) - 1, 0), 12).round()]
        tgt_all = frames(tgt_src, tidx)
        rmean, rfrac = _region_means(ref)
        tmean, tfrac = _region_means(tgt_all)
        sh = []
        for r in range(4):
            d = rmean[r] - tmean[r]
            d[0] = 0.0 if r in (0, 3) else float(np.clip(d[0], -3, 3)) * 0.6   # 피부·나머지 밝기는 내용 차이라 그대로
            d[1:] = np.clip(d[1:], -3, 3)       # 영역 안 내용이 서로 다르면 평균 차이가 커진다 → 한도
            if r == 3:
                d[1:] *= 0.5                     # '나머지'는 섞인 영역이라 반만
            sh.append(d)
        self.shifts = [s.tolist() for s in sh]
        rs = _skin(ref)
        self.has_skin = rs is not None
        # 1초마다 대상의 피부 (앞뒤 0.4초 세 장)
        self.times, self.tq, self.ta, self.tb, tdet, tsize, mids = [], [], [], [], [], [], []
        dur = tn / FPS
        for t in np.arange(0, max(dur, 1e-3), 1.0):
            fr3 = frames(tgt_src, [round((t + dt) * FPS) for dt in (-0.4, 0, 0.4)])
            ss = _skin(fr3)
            if ss is None:
                continue
            mids.append((float(t), _small(fr3[1])))
            self.times.append(float(t)); self.tq.append(ss["q"].tolist()); self.ta.append(ss["a"]); self.tb.append(ss["b"])
            tdet.append(ss["det"]); tsize.append(ss["size"])
        self.skin_ok = self.has_skin and len(self.times) > 0
        self.ca, self.cb = [0.0] * len(self.times), [0.0] * len(self.times)
        self.gains = []
        if self.skin_ok:
            self.refq, self.refa, self.refb = rs["q"].tolist(), rs["a"], rs["b"]
            # 한 번 맞춰 보고 남은 피부 색조 차이를 더 옮긴다: 영역 무게를 넓게 흐려서 피부 가장자리·작은 얼굴은
            # 덜 옮겨지기 때문 (그대로 두면 피부가 기준보다 붉게 남음)
            for k, (t, fs) in enumerate(mids):
                chk()
                ta, tb = self.ta[k], self.tb[k]
                x = lab_of(self.apply(fs, int(round(t * FPS)), 1.0, 0.0))
                m = memb(x)[0] > 0.6
                if m.sum() < 60:
                    continue
                want_a = ta + SKIN_AB * float(np.clip(self.refa - ta, -6, 6))
                want_b = tb + SKIN_AB * float(np.clip(self.refb - tb, -6, 6))
                self.ca[k] = float(np.clip(want_a - np.median(x[m][:, 1]), -2, 2))
                self.cb[k] = float(np.clip(want_b - np.median(x[m][:, 2]), -2, 2))
        # 선명도: 피부가 있으면 얼굴 잔결(얼굴 크기 감안), 없으면 초점이 맞은 곳
        self.gains, self.sharp_info = [], {}
        if self.skin_ok and rs["det"]:
            for d, sz in zip(tdet, tsize):
                ref_d = rs["det"] * (min(1.0, (rs["size"] or sz or 1) / (sz or 1)) ** 0.5 if sz else 1.0)
                self.gains.append(_gain(ref_d, d))
            self.sharp_info = {"by": "얼굴", "ref": round(rs["det"], 3), "tgt": round(float(np.mean([d for d in tdet if d])), 3)}
        if not self.gains or max(self.gains) <= 0:   # 얼굴로 차이가 없으면(피부색으로 잡힌 옷·얼음일 수 있음) 초점 맞은 곳으로 (sharp_gain과 같게)
            rd, td = _focus_detail(ref[::3]), _focus_detail(tgt_all[::3])
            # 얼굴이 없으면 '초점 맞은 곳'의 잔결은 찍힌 내용(하늘·바위 등)에 따라 크게 달라 숏 차이를 그대로 믿기 어렵다
            # → 반만, 최대 0.4 (약 1.4배)
            g = min(FOCUS_MAX, 0.5 * _gain(rd, td))
            if g > 0 or not self.gains:
                self.times = self.times or [0.0]
                self.gains = [g] * len(self.times)
                self.sharp_info = {"by": "초점 맞은 곳", "ref": round(rd or 0, 3), "tgt": round(td or 0, 3)}
        self.sharp_info["gain"] = round(float(np.mean(self.gains)) if self.gains else 0.0, 2)
        # 색 차이 (영역 평균 ΔE, 영역 비율로 무게) — 맞추기 전·후
        after = _region_means([self.apply(f, i, 1.0, 0.0) for f, i in zip(tgt_all[::3], tidx[::3])])[0]
        def de(a, b):
            return float(sum(np.linalg.norm(np.asarray(a[r]) - np.asarray(b[r])) * rfrac[r] for r in range(4)) / max(sum(rfrac), 1e-6))
        self.info = {"method": "region", "de_before": round(de(tmean, rmean), 2), "de_after": round(de(after, rmean), 2),
                     "sharp": self.sharp_info, "skin": bool(self.skin_ok)}

    def _at(self, i):
        t = i / FPS
        if not self.skin_ok:
            return None, 0.0, 0.0, float(np.interp(t, self.times, self.gains)) if self.gains else 0.0
        tq = np.asarray(self.tq)
        q = np.array([np.interp(t, self.times, tq[:, k]) for k in range(len(QS))])
        ca = float(np.interp(t, self.times, getattr(self, "ca", [0.0] * len(self.times))))
        cb = float(np.interp(t, self.times, getattr(self, "cb", [0.0] * len(self.times))))
        return q, float(np.interp(t, self.times, self.ta)) - ca / SKIN_AB, float(np.interp(t, self.times, self.tb)) - cb / SKIN_AB, \
            float(np.interp(t, self.times, self.gains)) if self.gains else 0.0

    def apply(self, f, i, color=1.0, sharp=1.0):
        """f: BGR (uint8·uint16), i: 맞출 컷 안 프레임 번호. color·sharp: 0~1 강도."""
        if color <= 0 and sharp <= 0:
            return f
        lab = lab_of(f)
        L = lab[..., 0]
        H, W = f.shape[:2]
        # 영역 무게·초점 무게는 넓게 흐린 매끈한 값이라 1/4 크기에서 계산해 키운다 (결과는 같고 훨씬 가볍다)
        h4, w4 = max(1, H // 4), max(1, W // 4)
        lab4 = cv2.resize(lab, (w4, h4), interpolation=cv2.INTER_AREA)
        bl = W_BLUR * H / 1080.0 / 4
        skin, warm, cool, rest = [cv2.GaussianBlur(m.astype(np.float32), (0, 0), bl) for m in memb(lab4)]
        tot = skin + warm + cool + rest + 1e-6
        up = lambda x: cv2.resize(x, (W, H), interpolation=cv2.INTER_LINEAR)
        sh = self.shifts
        q, ta, tb, gain = self._at(i)
        out = lab.copy()
        if color > 0:
            sa = SKIN_AB * float(np.clip(self.refa - ta, -6, 6)) if q is not None else sh[0][1]
            sb = SKIN_AB * float(np.clip(self.refb - tb, -6, 6)) if q is not None else sh[0][2]
            da = up((skin * sa + warm * sh[1][1] + cool * sh[2][1] + rest * sh[3][1]) / tot)
            db = up((skin * sb + warm * sh[1][2] + cool * sh[2][2] + rest * sh[3][2]) / tot)
            dL = up((warm * sh[1][0] + cool * sh[2][0]) / tot)
            if q is not None:
                qs = np.maximum.accumulate(q)
                rq = np.asarray(self.refq)
                grid = np.linspace(0, 100, 4096, dtype=np.float32)       # 밝기 표(0.025 간격)로 바꿔 가볍게
                tab = np.interp(grid, np.concatenate([[qs[0] - 30], qs, [qs[-1] + 40]]),
                                np.concatenate([[rq[0] - 30], rq, [rq[-1] + 40]])).astype(np.float32)
                Lmap = tab[np.clip(L * 40.95 + 0.5, 0, 4095).astype(np.int32)]
                dL += up(skin / tot * SKIN_K) * (Lmap - L)
            out[..., 0] = L + color * dL
            out[..., 1] += color * da
            out[..., 2] += color * db
        k = gain * sharp
        if k > 0:
            Ls = out[..., 0]
            s1 = DET_SIG * H / 1080.0
            d = Ls - cv2.GaussianBlur(Ls, (0, 0), s1)
            d = np.sign(d) * np.maximum(np.abs(d) - DET_CORE, 0)
            Ls4 = cv2.resize(Ls, (w4, h4), interpolation=cv2.INTER_AREA)
            e4 = cv2.resize(np.abs(Ls - cv2.GaussianBlur(Ls, (0, 0), 1.5 * H / 1080.0)), (w4, h4), interpolation=cv2.INTER_AREA)
            foc = cv2.GaussianBlur(e4, (0, 0), 8 * H / 1080.0 / 4)
            p98 = float(np.percentile(foc, 98)) + 1e-6
            wf = up(np.clip((foc / p98 - 0.12) / 0.38, 0, 1))
            wl = np.clip((Ls - 7) / 10, 0, 1) * np.clip((72 - Ls) / 14, 0, 1)
            out[..., 0] = Ls + np.clip(k * d * wf * wl, -DET_MAX, DET_MAX)
        out[..., 0] = np.clip(out[..., 0], 0, 100)
        res = np.clip(cv2.cvtColor(out, cv2.COLOR_Lab2BGR), 0, 1)
        if f.dtype == np.uint16:
            return (res * 65535 + 0.5).astype(np.uint16)
        return (res * 255 + 0.5).astype(np.uint8)

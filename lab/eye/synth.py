"""B 시험 재료: 이어진 진짜 장면을 바탕으로, 자연스러운 이음과 일부러 어색하게 만든 이음을 만든다.

바탕이 원래 이어진 장면이라 '어색하지 않았다면 어떤 화면이었을지'(ref)를 정확히 안다.
어색한 정도 sev = 나온 화면과 ref의 차이가 가장 큰 자리(가로세로 21칸)의 밝기 차이.
견줄 것 m = 그 자리에서 원래 움직임으로 바뀌는 정도. sev가 m에 비해 크면 나쁨, 작으면 좋음, 사이는 쓰지 않는다."""
import cv2, numpy as np
H, W, N, C = 270, 480, 24, 12          # 한 예: 24장, 이음은 12번째 장 앞
_dis = None
KINDS = ("none", "cut", "skip", "blend", "long", "morph", "stutter", "patch", "sharp", "tone")


def flow(a, b):
    global _dis
    if _dis is None: _dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    return _dis.calc(a, b, None)


_gx, _gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))


class Other:
    """'다시 만든 영상'처럼 조금 다르게 그려진 모습: 크기·자리·얼굴 모양(부드러운 일그러짐)·질감·밝기."""

    def __init__(self, r, q):
        """q: 다른 정도 (0 = 같음, 1 = 눈에 띄게, 2 = 크게)"""
        self.s, self.dx, self.dy = 1 + r.normal(0, .010) * q, r.normal(0, 2.6) * q, r.normal(0, 1.8) * q
        n = cv2.GaussianBlur(r.normal(0, 1, (H // 6, W // 6, 2)).astype(np.float32), (0, 0), r.uniform(1.5, 5)); n /= np.abs(n).max() + 1e-6
        self.w = cv2.resize(n, (W, H)) * float(r.uniform(0, 3.2) * q)
        self.gain, self.bias, self.soft = 1 + r.normal(0, .025) * q, r.normal(0, 2.0) * q, float(r.choice([0, 0, r.uniform(.3, .9)]) * min(q, 1.2))

    def __call__(self, f, k=1.0):
        if k <= 0: return f
        s = 1 + (self.s - 1) * k
        x = (_gx - W / 2) / s + W / 2 - self.dx * k + self.w[..., 0] * k; y = (_gy - H / 2) / s + H / 2 - self.dy * k + self.w[..., 1] * k
        o = cv2.remap(f, x, y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101).astype(np.float32)
        if self.soft * k > .15: o = cv2.GaussianBlur(o, (0, 0), self.soft * k)
        return np.clip(o * (1 + (self.gain - 1) * k) + self.bias * k, 0, 255).astype(np.uint8)


def block(a, b):
    return cv2.blur(np.abs(cv2.GaussianBlur(a.astype(np.float32), (0, 0), .8) - cv2.GaussianBlur(b.astype(np.float32), (0, 0), .8)), (21, 21))[10:-10, 14:-14]


def ease(x):
    x = min(1.0, max(0.0, x)); return x * x * (3 - 2 * x)


def morph(a, b, m):
    f, g = flow(a, b), flow(b, a)
    p = cv2.remap(a, _gx - f[..., 0] * m, _gy - f[..., 1] * m, 1, borderMode=2).astype(np.float32); q = cv2.remap(b, _gx - g[..., 0] * (1 - m), _gy - g[..., 1] * (1 - m), 1, borderMode=2)
    return np.clip(p * (1 - m) + q * m, 0, 255).astype(np.uint8)


def spots(G, cuts, r, room=16):
    """바탕으로 쓸 자리 (안쪽 장면 전환을 피해 앞뒤 여유가 있는 곳)."""
    ok = [t for t in range(C + room, len(G) - (N - C) - room) if not any(t - C - room <= c <= t + N - C + room for c in cuts)]
    return int(r.choice(ok)) if ok else None


def make(r, G, t, kind, q=None, k=None, L=None):
    """G: 장면의 모든 장, t: 이음 자리. → (24장, 어색함 sev, 견줄 것 m, 어색한 장들의 범위, 가장 어색한 자리(x, y))"""
    O = lambda i: G[min(max(i, 0), len(G) - 1)]      # noqa: E731
    q = float(r.choice([.06, .15, .3, .6, 1, 1.6])) if q is None else q
    B = Other(r, q); out, ref = [], []; lo, hi = C - 1, C + 1; k = 0 if k is None else k
    if kind == "none":
        q0 = q if r.random() < .5 else 0; out = [B(O(t - C + i)) if q0 else O(t - C + i) for i in range(N)]; ref = out
    elif kind in ("cut", "skip"):
        if kind == "skip": k = int(r.choice([-8, -5, -3, -2, -1, 1, 2, 3, 5, 8])) if not k else k; B = Other(r, q := min(q, .15))
        out = [O(t - C + i) if i < C else B(O(t - C + i + k)) for i in range(N)]; ref = None
    elif kind in ("blend", "long", "morph"):
        L = L or int(r.integers(2, 7) if kind != "long" else r.integers(10, 21)); k = int(r.choice([0, 0, 0, -3, -1, 1, 3])) if not k else k; s = C - L // 2; lo, hi = s, s + L
        for i in range(N):
            m = ease((i - s + .5) / L) if s <= i < s + L else float(i >= s + L)
            a, b = O(t - C + i), B(O(t - C + i + k)) if m > 0 else None
            out.append(a if m <= 0 else b if m >= 1 else morph(a, b, m) if kind == "morph" else cv2.addWeighted(a, 1 - m, b, m, 0))
            c = O(t - C + i) if not k else (morph(O(t - C + i), O(t - C + i + k), m) if 0 < m < 1 else O(t - C + i + (k if m >= 1 else 0))); ref.append(B(c, m))
    elif kind == "stutter":
        z = int(r.integers(2, 6)); lo, hi = C, C + z; mode = r.integers(0, 2)
        for i in range(N):
            if mode == 0: j = i if i < C else (C - 1 if i < C + z else i - z)                          # 멈칫: 같은 장이 되풀이
            else: j = i if i < C else (C + (i - C) * 2 if i < C + z else i + z)                        # 갑자기 두 배 빠름
            out.append(O(t - C + j))
        ref = None
    elif kind == "patch":                                                                                    # 입김·손·입처럼 한 군데만 한 장 사이에 바뀜
        cx, cy, rr = r.integers(60, W - 60), r.integers(40, H - 40), r.uniform(10, 45); M = np.exp(-(((_gx - cx) / rr) ** 2 + ((_gy - cy) / (rr * r.uniform(.6, 1.4))) ** 2) ** 2).astype(np.float32)
        P = Other(r, max(q, .3) * 1.6); g = float(r.normal(0, 9) * q)
        put = lambda f: np.clip(f * (1 - M) + (P(f).astype(np.float32) + g) * M, 0, 255).astype(np.uint8)      # noqa: E731
        out = [O(t - C + i) if i < C else put(O(t - C + i)) for i in range(N)]; ref = None
    elif kind in ("sharp", "tone"):
        a = float(r.uniform(.2, 2.0)); b = float(r.normal(0, 6)); end = C + int(r.integers(3, 12)) if r.random() < .5 else N; lo, hi = C - 1, min(end + 1, N)
        fx = (lambda f: cv2.GaussianBlur(f, (0, 0), a)) if kind == "sharp" else (lambda f: np.clip(f * (1 + b / 160) + b / 2, 0, 255).astype(np.uint8))
        out = [fx(O(t - C + i)) if C <= i < end else O(t - C + i) for i in range(N)]
        if kind == "sharp":                          # 화면 전체가 갑자기 흐려지거나 선명해지는 것·밝기가 튀는 것은 넓어서 조금만 바뀌어도 보인다 → 전체로 잰다
            v = lambda f: float(cv2.Laplacian(f, cv2.CV_32F).var())      # noqa: E731
            z = v(O(t)) / max(v(out[C]), 1e-3); return out, 100.0 if z > 1.6 else 0.0 if z < 1.12 else 5.0, 0.0 if z > 1.12 else 50.0, (lo, hi), None
        z = abs(float(out[C].mean()) - float(O(t).mean())); return out, 100.0 if z > 2.2 else 0.0 if z < .6 else 5.0, 0.0, (lo, hi), None
    # 어색함: ref가 있으면 그것과, 없으면(튀는 것) 이음에서 한 걸음 바뀐 것이 원래 한 걸음보다 얼마나 큰지
    nat = [block(O(t - C + i), O(t - C + i + 1)) for i in range(0, N - 1, 2)]; m = np.percentile(np.stack(nat), 80, axis=0)
    if kind == "none": return out, 0.0, float(m.max()), (0, 0), None
    if ref is not None and kind != "none":
        e = np.max(np.stack([block(x, y) for x, y in zip(out[lo:hi], ref[lo:hi])]), axis=0); e = np.maximum(e, 0)
        # 섞는 동안 바뀌는 빠르기도 (너무 짧게 많이 바꾸면 튐)
        st = np.max(np.stack([block(out[i], out[i + 1]) for i in range(max(0, lo - 1), min(N - 1, hi))]), axis=0) - m; e = np.maximum(e, st)
    elif kind == "stutter":
        st = np.stack([block(out[i], out[i + 1]) for i in range(C - 1, min(N - 1, hi))]); e = np.abs(st - m[None]).max(axis=0) * .9
    else:
        idx = [C - 1] + ([hi - 2] if kind in ("sharp", "tone") and hi < N else [])
        e = np.max(np.stack([block(out[i], out[i + 1]) - block(O(t - C + i), O(t - C + i + 1)) for i in idx]), axis=0)
    y, x = np.unravel_index(int(e.argmax()), e.shape); near = float(m[max(0, y - 20):y + 21, max(0, x - 20):x + 21].max())
    return out, float(e[y, x]), near, (lo, hi), (int(x) + 14, int(y) + 10)


def label(sev, m):
    """1 자연스러움 · 0 어색함 · None 사이 (가르치는 데 쓰지 않음)"""
    return 0 if sev > 7 + .8 * m else 1 if sev < 3 + .3 * m else None

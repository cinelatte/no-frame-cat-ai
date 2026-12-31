"""컷 연결 처리 엔진(nfc)을 편집기에 잇는 곳.

기존 NO FRAME CAT(0.1.13)의 엔진(nfc.engine.Job)을 그대로 쓴다. 여기서는
  1) 맞닿은 두 클립을 엔진에 넣어 후보를 찾고 (analyze),
  2) 고른 방법·후보로 계획을 세워, 타임라인에서 클립을 어디서 자를지와 처리 구간을 정하고 (decide),
  3) 처리 구간(컷 연결 앞뒤)만 영상으로 만들어 재생에 끼우고 (render_zone),
  4) 뒤 클립 전체에 걸리는 색감 맞춤을 소재 전체에 입혀 만들어 둔다 (render_fx).

약속
- 엔진은 24fps로 다룬다. 소재 시간 t(틱)의 24fps 번호 = t / FRAME.
- 엔진의 프레임 번호 n은 '분석할 때의 클립 범위(orig)'의 시작부터 센다. 소재 번호 = 시작 번호 + n.
- 엔진이 내보내는 순서: 앞 영상 0..a (끝 쪽 속도 맞춤이면 마지막 m장이 n장으로), 뒤 영상 b+1..끝
  (앞쪽 속도 맞춤이면 처음 m장이 n장으로). 타임라인 길이도 이와 똑같이 맞춘다.
- 처리 구간 밖은 원래 프레임 그대로(뒤 클립은 색감 맞춤만 입혀서) 튼다 → 0.1.13 저장 결과와 같은 화면.
- 색감 맞춤(grade)은 뒤 클립 전체에 계속 걸린다 → 뒤 클립의 효과(Fx kind="grade")로 붙이고,
  계산 결과는 캐시 폴더에 파일로 둔다. 파일이 없어지면 컷 연결 설정으로 다시 계산한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
import subprocess
import threading

import cv2
import numpy as np

from nfcore.time import TPS

FPS = 24
FRAME = TPS // FPS
_lock = threading.RLock()
_cad = {}
_cad_locks = {}
CAD_DIR = None        # 프레임 간격 검사 결과를 남겨 둘 폴더 (Api가 정함) — 다시 불러올 때 영상을 다시 풀지 않게
CAD_VER = 1

DEFAULT_OPTS = {"color": True, "align": True, "morph": True, "sharp": True, "speed": True, "blend": "auto"}
METHOD_NAMES = {"auto": "자동", "morph": "모핑", "dissolve": "디졸브", "cut": "바로 붙이기", "overlap": "멈춘 구간 겹치기",
                "hardcut": "하드컷 (색감만)", "plain": "그냥 붙이기", "shot": "장면이 바뀌는 자리에서 잇기"}


def ready():
    try:
        from nfc import engine  # noqa: F401
        return True
    except Exception:      # noqa: BLE001
        return False


def setup(tools_dir=None, ffmpeg=None, ffprobe=None):
    """ffmpeg 위치와 RIFE(설치된 NO FRAME CAT의 tools/rife)를 엔진에 알려 준다. RIFE를 쓸 수 있으면 True."""
    from nfc import io as nio, morph
    if ffmpeg and ffprobe:
        nio.set_tools(ffmpeg, ffprobe)
    for base in filter(None, [os.environ.get("NOFRAMECAT_RIFE"), tools_dir and os.path.join(tools_dir, "rife")]):
        exe = os.path.join(base, "rife-ncnn-vulkan.exe" if os.name == "nt" else "rife-ncnn-vulkan")
        if os.path.exists(exe):
            morph.set_rife(exe, os.path.join(base, "rife-v4.6"), gpu="0")
            break
    return morph.rife_ready()


def best_method():
    from nfc import morph
    return "rife" if morph.rife_ready() else "opencv"


def cadence_ready(path):
    """검사가 끝나 있으면 그 계획 (없으면 None — 여기서 검사하지 않는다)."""
    if path in _cad:
        return _cad[path]
    f = _cad_file(path)
    return cadence_of(path) if f and os.path.exists(f) else None


def _cad_good(r, info):
    """기억해 둔 계획을 그대로 써도 되는지: 예전 판(중간본 44까지)의 긴 영상·간격이 들쭉날쭉한 영상은 소리와 어긋날 수 있어 다시 본다."""
    from nfc import cadence
    if r.get("v") == 2 or r.get("type") == "24":
        return True
    return bool(info.get("cfr", True)) and cadence._in_time([a for a, _, _ in r["map"]], r["n_in"], cadence.target(info) - 1)


def cadence_of(path, tick=None):
    """24fps로 되돌리는 계획 (영상마다 한 번만 검사)."""
    from nfc import cadence, io as nio
    with _lock:
        if path in _cad:
            return _cad[path]
        one = _cad_locks.setdefault(path, threading.Lock())
    with one:                                # 영상마다 따로 (여러 개를 함께 불러올 때 나란히 검사)
        if path not in _cad:
            r, f = None, _cad_file(path)
            if f and os.path.exists(f):
                try:
                    with open(f, encoding="utf-8") as fh:
                        r = json.load(fh)
                    r["map"] = [tuple(x) for x in r["map"]]
                    if not _cad_good(r, nio.probe(path)):
                        r = None
                except (OSError, ValueError, KeyError, TypeError):
                    r = None
            if r is None:
                r = dict(cadence.analyze(path, nio.probe(path), tick), v=2)
                if f:
                    try:
                        os.makedirs(os.path.dirname(f), exist_ok=True)
                        with open(f + ".part", "w", encoding="utf-8") as fh:
                            json.dump(r, fh)
                        os.replace(f + ".part", f)
                    except (OSError, TypeError, ValueError):
                        pass
            with _lock:
                _cad[path] = r
        return _cad[path]


def _cad_file(path):
    if not CAD_DIR:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    k = hashlib.sha1(f"{CAD_VER}|{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:24]
    return os.path.join(CAD_DIR, "cadence", k + ".json")



def conform_frames(path):
    """24fps로 정리했을 때의 프레임 수 (엔진과 같은 계산)."""
    return len(cadence_of(path)["map"])


def frames(t):
    return int(round(t / FRAME))


def _media_frames(path, n):
    """편집 화면이 쓰는 소재 길이(프레임): '원본 길이 × 24'를 내림 (media.probe와 같게). 24fps로 맞춘 프레임이
    그보다 한 장 많을 수 있어(25fps 7.04초 → 169장 대 168장) 앞 끝을 늘리는 후보가 소재 끝을 넘지 않게."""
    try:
        from nfc import cadence, io as nio
        i = nio.probe(path)
        m = int(float(i["duration"]) * 24 + 1e-6) if abs(float(i["fps"]) - 24) < .01 else cadence.target(i)
        return min(n, m) if m > 0 else n
    except Exception:      # noqa: BLE001  길이를 못 읽으면 엔진 그대로
        return n


def work_size(a_path, b_path):
    """두 영상 가운데 뒤 영상이 더 크면 그 크기 (W, H), 아니면 None (= 앞 영상 크기 그대로)."""
    from nfc import io as nio
    try:
        a, b = nio.probe(a_path, count=False), nio.probe(b_path, count=False)
    except Exception:      # noqa: BLE001  못 읽으면 예전처럼 앞 영상 크기 (엔진이 알맞은 말로 알린다)
        return None
    return (b["w"], b["h"]) if b["h"] > a["h"] and b["w"] > a["w"] else None


class SeamJob:
    """맞닿은 두 클립(앞 a_rng, 뒤 b_rng: 소재 시간 틱 [시작, 끝)) 하나를 다루는 엔진 작업."""

    def __init__(self, a_path, a_rng, b_path, b_rng, a_fx=None, b_fx=None):
        from nfc import engine
        trims = [{"start": a_rng[0] / TPS, "end": a_rng[1] / TPS}, {"start": b_rng[0] / TPS, "end": b_rng[1] / TPS}]
        self.grown = work_size(a_path, b_path)      # 뒤 영상이 더 크면 그 크기로 (앞 영상이 480p 초안이어도 뒤 컷 첫 1초가 흐려지지 않게, 중간본 57)
        self.job = engine.Job([a_path, b_path], trims=trims, cadences=[cadence_of(a_path), cadence_of(b_path)], size=self.grown)
        self.a0, self.b0 = frames(a_rng[0]), frames(b_rng[0])
        self.a_fx = a_fx            # 앞 클립에 이미 걸린 효과 (앞 컷 연결의 색감 맞춤 등): f(frame, 소재 번호)
        self.b_fx = b_fx            # 뒤 클립 원본에 먼저 걸리는 효과 (옷 색만 맞추기) — 색감·위치 맞춤보다 앞
        self.A, self.B = self.job.sources
        self.color = color_of(a_path)   # 처리 조각을 쌀 때 원본과 같은 색 행렬로 (조각 경계에서 밝기가 튀지 않게)
        self.media_n = (_media_frames(a_path, self.job.retimed[0].n), _media_frames(b_path, self.job.retimed[1].n))
        self.fit = None             # 뒤 클립 전체 고정 보정 (seamfit.estimate 결과), 없으면 None
        self.base_opts = {}         # 컷 체크리스트에서 고른 것 (예: 색 맞춤 안 함 → {"color": False}), 모든 방법에 먼저 건다

    def close(self):
        for S in self.job.sources:
            S.close()

    def keep_frames(self, n=110):
        """여러 방법을 시험하는 동안 같은 프레임을 다시 풀지 않게 기억해 둘 장수를 늘린다."""
        for R in self.job.retimed:
            if hasattr(R, "src") and hasattr(R.src, "_cap"):
                R.src._cap = max(R.src._cap, n)

    def get_a(self, n):
        f = self.A.get(n)
        return self.a_fx(f, self.A.real(n)) if self.a_fx else f

    def raw_b(self, n):
        f = self.B.get(n)
        return self.b_fx(f, self.B.real(n)) if self.b_fx else f

    def get_b(self, n):
        """뒤 영상 프레임 (고정 보정이 있으면 건 모습 — 클립 전체에 같은 보정이 걸리므로 계산도 그 모습으로)."""
        f = self.raw_b(n)
        if self.fit:
            from . import seamfit
            real = self.B.real(n) if hasattr(self.B, "real") else n
            f = seamfit.apply(f, self.fit["m"], self.fit.get("bars"), seamfit.weight(self.fit, real))
        return f

    def set_fit(self, fit, o):
        """고정 보정을 쓰면 엔진의 '서서히 풀어 주는 위치 맞춤'은 끈다 (물컹하게 돌아오지 않게)."""
        self.fit = fit or None
        if self.fit:
            o["align"] = False
        return o

    # ── 1. 후보 ──
    def analyze(self, cancel=None):
        cands = self.job.analyze(cancel=cancel)[0]
        keep = ("kind", "a", "b", "score", "grade", "cut_a_sec", "cut_b_sec", "lmax", "lmax_sec", "color_ok", "follow")
        self.result = {"cands": [_clean({k: c[k] for k in keep if k in c}) for c in cands],
                       "kind": _clean(self.job.kinds[0]), "n": [self.A.n, self.B.n]}
        self._raw = cands
        return self.result

    # ── 2. 계획 ──
    def plan(self, cand, opts=None, method="opencv"):
        o = dict(DEFAULT_OPTS)
        o.update(self.base_opts)
        o.update(opts or {})
        if self.fit:
            o["align"] = False
        self.job._set_method(method)
        return self.job._make(0, cand, o, self.get_a, self.get_b, method)

    def decide(self, cand, opts=None, method="opencv", fit=None):
        """고른 후보로 계획을 세우고 타임라인에 적용할 값.

        a_end, b_start: 앞 클립 끝·뒤 클립 시작의 소재 시간(틱)
        pre, post: 컷 앞뒤 처리 구간 (틱). a_pos/b_pos: 처리 구간에 나갈 엔진 위치들
        ramp: 속도 맞춤 {"side","n","m"} 또는 None
        """
        o = dict(DEFAULT_OPTS)
        o.update(self.base_opts)
        o.update(opts or {})
        self.set_fit(fit, o)
        d = self._finish(self.plan(cand, o, method), cand, o, method)
        d["fit"] = self.fit
        return d

    def decide_shot(self, t, cand, method="opencv"):
        """장면이 바뀌는 자리에서 잇기: 색감만 맞추고(되풀이된 부분끼리 견주어 정한다) 처리 구간 없이 자른다. t: seamshot.find 결과 하나."""
        d = self.decide(cand, {"morph": False, "align": False, "speed": False, "sharp": False}, method)
        a_len = t["a_len"] if t["side"] == "a" else self.A.n
        return dict(d, a_end=(self.a0 + a_len) * FRAME, b_start=(self.b0 + t["b_from"]) * FRAME, pre=0, post=0, a_pos=[], b_pos=[], ramp=None, fit=None)

    def drift(self, dec, fr, z0, z1):
        """이어 본 화면(fr)에 원본에 없던 카메라 움직임이 생겼는지 (중간본 58-1)."""
        from . import seamscore as sc
        if not (0 < z0 < z1 < len(fr)):
            return None
        a1 = frames(dec["a_end"]) - self.a0 - 1                     # 앞 영상에서 나간 마지막 장
        b0 = frames(dec["b_start"]) - self.b0
        a0, b1 = a1 - len(dec["a_pos"]), min(self.B.n - 1, b0 + len(dec["b_pos"]))
        if min(a0, b0) < 0 or a1 >= self.A.n:
            return None
        k = 12
        q = max(sc.speed(self.get_a(max(0, a0 - k)), self.get_a(a0), min(k, a0)) if a0 >= 4 else 0.0,
                sc.speed(self.raw_b(b1), self.raw_b(min(self.B.n - 1, b1 + k)), min(k, self.B.n - 1 - b1)) if self.B.n - 1 - b1 >= 4 else 0.0)
        return sc.drift(fr[z0 - 1], fr[z1], self.get_a(a0), self.get_a(a1), self.raw_b(b0), self.raw_b(b1), z1 - z0 + 1, q)

    def decide_family(self, cand, opts=None, method="opencv", fit=None):
        """같은 자를 지점에서 모핑·디졸브·바로 붙이기 셋을 한 번의 계산으로 (decide를 셋 부른 것과 같은 결과).
        색감·위치·선명도·속도 계산은 셋이 같고 보간 구간만 다르다."""
        import copy
        o = dict(DEFAULT_OPTS)
        o.update(self.base_opts)
        o.update(opts or {})
        o.update(morph=True, blend="morph")
        self.set_fit(fit, o)
        base = self.plan(cand, o, method)
        out = {}
        fam = object()
        for key in ("morph", "dissolve", "cut"):
            p = copy.copy(base)
            p.info = dict(base.info)
            ok = dict(o)
            if key == "dissolve":
                ok["blend"] = "dissolve"
                self.job._apply_blend(p, "dissolve")
            elif key == "cut":
                ok.update(morph=False, blend="auto")
                p.window = None
                for k in ("morph_window", "morph_method", "blend", "blend_rec", "shape_px", "ghost_px",
                          "move_px", "dissolve_frames"):
                    p.info.pop(k, None)
            out[key] = self._finish(p, cand, ok, method)
            out[key]["fit"] = self.fit
            if out[key]["plan"] is p:          # 다시 계산하지 않았으면 보정한 뒤 영상 프레임을 셋이 같이 쓴다
                out[key]["family"] = fam
        return out

    def _finish(self, p, cand, o, method):
        r = getattr(p, "ramp", None)
        if r and not self._room(p, r):
            o["speed"] = False                 # 소재에 여유가 없으면 속도 맞춤 없이
            p = self.plan(cand, o, method)
            r = None
        if p.info.get("kind") == "hardcut":
            return {"plan": p, "opts": o, "a_end": (self.a0 + self.A.n) * FRAME, "b_start": self.b0 * FRAME, "fit": None,
                    "pre": 0, "post": 0, "a_pos": [], "b_pos": [], "ramp": None, "info": _clean(p.info)}
        a_pos, b_pos = self._zone(p, r)
        dn = (r["n"] - r["m"]) if r else 0
        a_end = (self.a0 + p.a + 1 + (dn if r and r["side"] == "out" else 0)) * FRAME
        b_start = (self.b0 + p.b + 1 - (dn if r and r["side"] == "in" else 0)) * FRAME
        return {"plan": p, "opts": o, "a_end": a_end, "b_start": b_start,
                "pre": len(a_pos) * FRAME, "post": len(b_pos) * FRAME, "a_pos": a_pos, "b_pos": b_pos,
                "ramp": {"side": r["side"], "n": int(r["n"]), "m": int(r["m"])} if r else None,
                "info": _clean(p.info)}

    def _room(self, p, r):
        dn = r["n"] - r["m"]
        if r["side"] == "out":
            return self.a0 + p.a + 1 + dn <= self.media_n[0]
        return self.b0 + p.b + 1 - dn >= 0

    def _zone(self, p, r):
        """처리 구간: 컷 앞(앞 영상) 출력 위치들과 컷 뒤(뒤 영상) 출력 위치들.
        보간 구간 + 뒤 영상 위치 맞춤·선명도 맞춤이 사라질 때까지 + 속도 맞춤 구간."""
        from nfc import ramp, texture
        w = p.window
        pre = (1 - w[0]) if w and w[0] <= 0 else 0           # 앞 영상 쪽 보간: d = w0..0 → a+w0 .. a
        post = w[1] if w and w[1] >= 1 else 0                 # 뒤 영상 쪽 보간: d = 1..w1 → b+1 .. b+w1
        if p.T is not None and p.amt is not None:
            nz = np.nonzero(np.abs(np.asarray(p.amt)) > 1e-4)[0]
            post = max(post, int(nz[-1]) if len(nz) else 0)   # amt[k]: 뒤 영상 b+k 번 (k ≥ 1 이 결과에 나감)
        if p.sharp or getattr(p, "lshift", 0):
            k = 1
            while texture.fade_weight(k, FPS) > 0 and k < 10 * FPS:
                k += 1
            post = max(post, k - 1)
        pr = getattr(p, "prep", None)                        # 따라가기 겹치기 넘어가기 준비 (앞·뒤 영상 쪽)
        if pr and w:
            if pr["side"] == "a":
                pre = max(pre, p.a - (pr["edge"] - pr["n"] + 1) + 1)
            else:
                post = max(post, pr["edge"] + pr["n"] - 1 - p.b)
        if r and r["side"] == "out":
            rp = ramp.positions(r, p.a)
            lead = max(0, pre - r["m"])
            a_pos = [float(x) for x in range(p.a - r["m"] - lead + 1, p.a - r["m"] + 1)] + list(rp)
        else:
            a_pos = [float(x) for x in range(p.a - pre + 1, p.a + 1)]
        if r and r["side"] == "in":
            rp = ramp.positions(r, p.b + 1)
            more = max(0, post - r["m"])
            b_pos = list(rp) + [float(x) for x in range(p.b + 1 + r["m"], p.b + 1 + r["m"] + more)]
        else:
            b_pos = [float(x) for x in range(p.b + 1, p.b + 1 + post)]
        b_pos = [x for x in b_pos if x <= self.B.last]
        return a_pos, b_pos

    # ── 3. 처리 구간 프레임 ──
    def proc(self, p, memo=None):
        if memo is None:
            return lambda kk, n: self.get_a(n) if kk == 0 else p.correct_b(self.get_b(n), n)

        def run(kk, n):
            k = (kk, n)
            if k not in memo:
                memo[k] = self.get_a(n) if kk == 0 else p.correct_b(self.get_b(n), n)
            return memo[k]
        return run

    def forget(self):
        """시험용으로 기억해 둔 보정 프레임을 버린다."""
        self._memo = {}

    tick = None                          # 틈틈이 부를 것 (멈춤·쉬기)

    def _tick(self):
        if self.tick:
            self.tick()

    def zone_frames(self, dec, method="opencv"):
        p = dec["plan"]
        self.job._set_method(method)
        fam = dec.get("family")
        memo = None
        if fam is not None:
            if not hasattr(self, "_memo"):
                self._memo = {}
            memo = self._memo.setdefault(id(fam), {})
        proc = self.proc(p, memo)
        for x in dec["a_pos"]:
            self._tick()
            yield self.job._frame_at([p], proc, 0, x, method)
        for x in dec["b_pos"]:
            self._tick()
            yield self.job._frame_at([p], proc, 1, x, method)

    def timeline_frames(self, dec, pad=40, method="opencv", plain=False):
        """시험으로 이어 본 화면: 처리 구간 앞뒤 pad장씩 포함한 타임라인 순서의 프레임들과 처리 구간 [z0, z1).
        plain=True면 처리 없이 원래 자리에서 그대로 붙인 모습 (색감도 그대로)."""
        a_len = frames(dec["a_end"]) - self.a0
        b_from = frames(dec["b_start"]) - self.b0
        pre, post = len(dec["a_pos"]), len(dec["b_pos"])
        gfx = None if plain else self.b_grade(dec)
        out = [self.get_a(i) for i in range(max(0, a_len - pre - pad), a_len - pre)]
        z0 = len(out)
        if pre + post:
            out += list(self.zone_frames(dec, method))
        z1 = len(out)
        for i in range(b_from + post, min(self.B.n, b_from + post + pad)):
            self._tick()
            f = self.raw_b(i) if plain else self.get_b(i)
            out.append(gfx(f, self.b0 + i) if gfx else f)
        return out, z0, z1

    def ghost(self, dec):
        """섞는 방법(모핑·디졸브·겹치기)에서 앞뒤 화면이 서로 어긋난 채 겹치는 정도 (중간본 57).
        겹쳐지는 바로 그 두 장(따라가기·모핑이면 맞춘 뒤)을 견주어, 눈에 띄게 다른 자리의 넓이(%)와 그렇게 섞이는 장수를 돌려준다."""
        from nfc.engine import Job
        from . import seamscore as sc
        p = dec["plan"]
        if not p.window:
            return None
        ds = [(d, p.mix_at(d)) for d in range(p.window[0], p.window[1] + 1)]
        ds = [(d, m) for d, m in ds if m is not None and 0.15 < m < 0.85]
        if not ds:
            return None
        mid = sorted(ds, key=lambda x: abs(x[1] - 0.5))
        pick = {mid[0], ds[len(ds) // 4], ds[(3 * len(ds)) // 4]} if len(ds) > 4 else {mid[0]}
        area = 0.0
        for d, m in sorted(pick):
            self._tick()
            fa = Job._prep_fx(p, "a", p.a + d, self.get_a(p.a + d))
            fb = Job._prep_fx(p, "b", p.b + d, p.correct_b(self.get_b(p.b + d), p.b + d))
            fa, fb = Job._overlap_fx(p, d, fa, fb, m)
            area = max(area, sc.apart(sc.small(fa), sc.small(fb), warp=p.blend != "dissolve"))
        return {"area": round(area, 1), "n": len(ds)}

    def b_grade(self, dec):
        """뒤 클립 전체에 계속 걸 색감 맞춤 (없으면 None) → GradeFx."""
        p = dec["plan"]
        if p.grade is None:
            return None
        return GradeFx(p.grade, self.b0, p.b)


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.floating):
        return round(float(x), 4)
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.ndarray):
        return _clean(x.tolist())
    return x


# ── 효과 (소재 전체에 입히는 것) ───────────────────────────

class GradeFx:
    """뒤 클립 전체 색감 맞춤. base: 분석 범위 시작의 24fps 번호, b: 컷 연결 b (엔진 계획 기준)."""

    def __init__(self, grade, base, b):
        self.grade, self.base, self.b = grade, int(base), int(b)

    def __call__(self, frame, f):
        """소재의 24fps f번 프레임에 색감 맞춤."""
        return self.grade.apply(frame, (f - self.base) - self.b)


class FitFx:
    """뒤 클립 크기·위치 보정 — 컷 자리에서 다 걸고 1.5초에 걸쳐 원래 틀로 (at 이 없는 예전 보정은 클립 내내 같음)."""

    def __init__(self, m, bars=None, p=None):
        self.m, self.bars, self.p = m, bars, p or {}

    def __call__(self, frame, f):
        from . import seamfit
        return seamfit.apply(frame, self.m, self.bars, seamfit.weight(self.p, f))


class MatchPlus:
    """색감만 맞추기 결과: 같은 장소(같은 물체 짝이 충분)면 0.1.13 방식(ColorMatch)으로 색을, 장면이 다른 숏이면
    영역별 방식(regionmatch)으로 색을 맞추고, 선명도는 늘 영역별 방식의 잔결 맞추기로. 맞춘 뒤 색 차이가 커지면 색은 그대로."""

    def __init__(self, cm, rm, f0):
        self.cm, self.rm, self.f0 = cm, rm, int(f0)
        ci, ri = dict(cm.info) if cm is not None else {}, dict(rm.info)
        if cm is not None and ci.get("method") in ("pairs", "linear") and ci.get("de_after", 0) < ci.get("de_before", 1):
            self.use, de = "objects", ci
        elif ri.get("de_after", 9) < ri.get("de_before", 0):
            self.use, de = "region", ri
        else:
            self.use, de = "none", ri
        self.info = {"method": {"objects": "같은 물체끼리", "region": "영역별", "none": "색은 그대로"}[self.use],
                     "use": self.use, "de_before": de.get("de_before"),
                     "de_after": de.get("de_after") if self.use != "none" else de.get("de_before"),
                     "sharp": ri.get("sharp"), "old": ci.get("method")}

    def apply(self, frame, f, strength=1.0, sharp=1.0):
        if self.use == "objects":
            frame = self.cm.apply(frame, strength)
        return self.rm.apply(frame, f - self.f0, strength if self.use == "region" else 0.0, sharp)


class MatchFx:
    """색감만 맞추기 (강도 0~1, 선명도 0~1). 예전 결과(ColorMatch 하나)도 그대로 읽는다."""

    def __init__(self, cm, strength, sharp=1.0, ramp=None):
        self.cm, self.strength, self.sharp = cm, float(strength), float(sharp)
        self.ramp = ramp          # [소재 프레임 번호, 장수]: 컷 연결 처리 구간이 끝난 뒤부터 선명도를 서서히 (튀지 않게)

    def __call__(self, frame, f):
        if isinstance(self.cm, MatchPlus):
            sh = self.sharp
            if self.ramp and sh > 0:
                sh *= float(np.clip((f - self.ramp[0]) / max(1, self.ramp[1]), 0.0, 1.0))
            return self.cm.apply(frame, f, self.strength, sh)
        return self.cm.apply(frame, self.strength)


def obj_path(root, key):
    return os.path.join(root, "grade", key + ".pkl")


def save_obj(root, obj, prefix="g"):
    raw = pickle.dumps(obj, protocol=4)
    key = f"{prefix}-" + hashlib.sha1(raw).hexdigest()[:20]
    p = obj_path(root, key)
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".part", "wb") as f:
            f.write(raw)
        os.replace(p + ".part", p)
    return key


def load_obj(root, key):
    p = obj_path(root, key) if key else ""
    if not key or not os.path.exists(p):
        return None
    try:
        with open(p, "rb") as f:
            return pickle.load(f)
    except Exception:      # noqa: BLE001  깨진 파일은 다시 계산한다
        return None


def fx_chain(root, fx, sig=None, then=()):
    """클립 효과 목록 → 프레임 함수 (소재 번호를 받음). 계산 결과 파일이 없으면 KeyError(그 효과 id).
    sig: 소재 지문 (옷 색 맞추기가 훑어 둔 결과를 찾을 때).
    then: 이 함수에는 없지만 뒤에 따로 걸릴 효과들 (컷 연결 처리 구간의 색감 맞춤) — 옷 색이 미리 알고 맞춘다."""
    fns, dye, later = [], None, []
    for x in fx:
        if not x.on:
            continue
        if x.kind == "grade":
            g = load_obj(root, x.p.get("gk"))
            if g is None:
                raise KeyError(x.id)
            fns.append(GradeFx(g, x.p["base"], x.p["b"]))
            later.append(fns[-1])
        elif x.kind == "outfit":
            from . import outfitdesk
            fn = outfitdesk.load(root, sig, x.p)
            if fn is None:
                raise KeyError(x.id)
            fns.append(fn)
            dye = fn
        elif x.kind == "fit":
            fns.append(FitFx(x.p["m"], x.p.get("bars"), x.p))
        elif x.kind == "color_match":
            cm = load_obj(root, x.p.get("ck"))
            if cm is None:
                raise KeyError(x.id)
            fns.append(MatchFx(cm, x.p.get("strength", 1.0), x.p.get("sharp", 1.0), x.p.get("ramp")))
            if (x.p.get("strength", 1.0) or 0) > 0:
                later.append(MatchFx(cm, x.p.get("strength", 1.0), 0.0))
    for x in then:
        g = load_obj(root, x.p.get("gk"))
        if g is not None:
            later.append(GradeFx(g, x.p["base"], x.p["b"]))
    if dye is not None and later:
        def after(frame, f):
            for fn in later:
                frame = fn(frame, f)
            return frame
        dye.after = after
    if not fns:
        return None

    def run(frame, f):
        for fn in fns:
            frame = fn(frame, f)
        return frame
    return run


# ── 만들기 ────────────────────────────────────────────────

def view_size(W, H, max_h=1080):
    from . import quality
    max_h = quality.max_h(max_h)                       # 내보내기 중이면 원본 크기 그대로
    if H > max_h:
        return int(round(W * max_h / H / 2) * 2), max_h
    return int(W) // 2 * 2, int(H) // 2 * 2


def color_of(path):
    """원본 영상의 색 정보 태그 (못 읽으면 None = 예전처럼 기본값으로 쌈)."""
    try:
        from nfc import io as nio
        return nio.probe(path, count=False).get("color")
    except Exception:      # noqa: BLE001
        return None


def _encoder(out, w, h, n, audio_src=None, color=None, yuv=False):
    """yuv: 원본의 색 값(yuv420p)을 그대로 받는다 — 색을 바꾸지 않는 사본에 (BGR로 풀었다 다시 싸지 않아 빠르고 값도 그대로)."""
    from nfc import io as nio
    from nfcedit import quality
    from nfcedit.media import tools
    from nfcedit.prep import NOWIN
    ffmpeg, _ = tools()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p" if yuv else "bgr24", "-s", f"{w}x{h}", "-r", str(FPS),
           "-i", "-"] + (["-i", audio_src, "-map", "0:v", "-map", "1:a:0?"] if audio_src else
                         ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a"]) + [
           "-vf", "format=yuv420p" if yuv else
           f"scale=flags=bicubic+accurate_rnd+full_chroma_int:sws_dither=none{nio.out_matrix(color)},format=yuv420p",
           *nio.color_tags(color),
           "-frames:v", str(n), "-t", f"{n / FPS:.6f}", "-c:v", "libx264", *quality.enc("veryfast", 18),
           "-g", "6", "-keyint_min", "6", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k" if audio_src else "32k", "-movflags", "+faststart", out + ".part.mp4"]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NOWIN)


_OUT_LOCKS, _OUT_LG = {}, threading.Lock()


def _out_lock(out):
    with _OUT_LG:
        return _OUT_LOCKS.setdefault(os.path.abspath(out), threading.Lock())


def _write_all(out, size, n, gen, ctx=None, audio_src=None, color=None, yuv=False):
    """같은 조각을 두 일이 동시에 만들지 않게 (중간본 37: 미리보기와 내보내기가 같은 조각을 두 번 만들었다) — 뒤에 온 일은 기다렸다가 만든 것을 쓴다."""
    with _out_lock(out):
        return _write_all1(out, size, n, gen, ctx, audio_src, color, yuv)


def _write_all1(out, size, n, gen, ctx=None, audio_src=None, color=None, yuv=False):
    import cv2
    if os.path.exists(out):
        return out
    w, h = size
    p = _encoder(out, w, h, n, audio_src, color, yuv)
    try:
        for i, f in enumerate(gen):
            if ctx is not None:
                ctx.check()
                if i % 12 == 0:
                    ctx.progress(i / max(n, 1))
            if yuv:
                p.stdin.write(f)
                continue
            if f.shape[1] != w or f.shape[0] != h:
                f = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
            p.stdin.write(np.ascontiguousarray(f).tobytes())
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        if p.wait() != 0:
            raise RuntimeError("영상을 만들지 못했습니다. " + err[-300:])
    except BaseException:
        p.kill()
        p.wait()
        if os.path.exists(out + ".part.mp4"):
            os.remove(out + ".part.mp4")
        raise
    os.replace(out + ".part.mp4", out)
    return out


def render_zone(out, sj, dec, method="opencv", ctx=None):
    """처리 구간을 재생용 크기로 만든다."""
    n = len(dec["a_pos"]) + len(dec["b_pos"])
    if n == 0:
        raise RuntimeError("처리할 구간이 없습니다")
    return _write_all(out, view_size(sj.A.W, sj.A.H), n, sj.zone_frames(dec, method), ctx, color=sj.color)


def render_fx(out, path, fn, ctx=None):
    """소재 전체에 효과를 입혀 재생용 크기로 만든다 (24fps, 소재와 같은 시간)."""
    from nfc import cadence, io as nio
    src = cadence.Retimed(nio.FrameSource(path), cadence_of(path))
    src.method = "opencv"
    size = view_size(src.W, src.H)

    def one(item):
        f, fr = item
        if fr.shape[0] > size[1]:            # 재생용은 1080p: 4K를 그대로 계산한 뒤 줄이면 네 배 넘게 걸린다 (내보내기는 size가 원본 크기)
            fr = cv2.resize(fr, size, interpolation=cv2.INTER_AREA)
        g = fn(fr, f)
        if g.shape[1] != size[0] or g.shape[0] != size[1]:
            g = cv2.resize(g, size, interpolation=cv2.INTER_AREA)
        return g

    def gen():
        # 프레임 풀기는 차례로, 색 입히기는 여러 코어에서 나눠서 (순서는 그대로)
        from concurrent.futures import ThreadPoolExecutor
        workers = max(1, min(8, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(workers) as ex:
            step = workers * 2
            for s0 in range(0, src.n, step):
                items = [(f, src.get(f)) for f in range(s0, min(src.n, s0 + step))]
                yield from ex.map(one, items)
    import cv2
    try:
        return _write_all(out, size, src.n, gen(), ctx, color=color_of(path))
    finally:
        if hasattr(src, "close"):
            src.close()


def _yuv_frames(path, info, size, want, vf=None, procs=None):
    """고른 장들만 원본 색 값 그대로 차례로 (want: 커지기만 하는 장 번호). 새로 만드는 프레임이 없는 정리에 쓴다."""
    from nfc import io as nio
    w, h = size
    f = [vf] if vf else [f"scale={w}:{h}:flags=area"] if (info["w"], info["h"]) != (w, h) else []
    pre, at = [], -1
    if want[0] > 12:                            # 긴 영상의 뒤쪽만 쓸 때: 앞을 다 풀지 않고 그 근처부터
        ts = None if info.get("cfr") else nio.frame_times(path)
        if ts is None or len(ts) == info["n"]:
            thr = info.get("start", 0.0) + ((ts[want[0] - 1] + ts[want[0]]) / 2 if ts else (want[0] - .5) / float(info["fps"]))
            pre, at = ["-ss", f"{max(0.0, thr - 1.5):.6f}", "-copyts"], want[0] - 1
            f = [f"select=gte(t\\,{thr:.6f})"] + f
    vf = ["-vf", ",".join(f)] if f else []
    first = at
    p = subprocess.Popen([nio.FFMPEG, "-v", "error", "-nostdin", *pre, "-i", path, "-map", "0:v:0", "-an", *vf, "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         bufsize=0, creationflags=nio._flags())
    if procs is not None:
        procs.append(p)
    buf = bytearray(w * h * 3 // 2)
    spare = bytearray(len(buf))
    try:
        for j in want:
            while at < j:
                view, got = memoryview(spare), 0
                while got < len(spare):
                    k = p.stdout.readinto(view[got:])
                    if not k:
                        break
                    got += k
                if got < len(spare):
                    if at == first:
                        raise RuntimeError("영상을 읽지 못했습니다")
                    j = at                              # 생각보다 일찍 끝나면 마지막 장으로
                    break
                buf, spare, at = spare, buf, at + 1
            yield buf
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def render_conform(out, path, ctx=None):
    """프레임 정리: 24fps가 아닌 영상(30fps 등)을 엔진과 같은 방식으로 24fps로 되돌린 가벼운 사본 (소리 포함).
    컷 연결 처리 화면과 프레임이 똑같아 처리 구간 앞뒤에서 튀지 않는다."""
    from nfc import cadence, io as nio
    plan, info = cadence_of(path), nio.probe(path)
    if info.get("pix") == "yuv420p" and all(a == b or t <= 0 for a, b, t in plan["map"]):
        size = view_size(info["w"], info["h"])
        return _write_all(out, size, len(plan["map"]), _yuv_frames(path, info, size, [a for a, _, _ in plan["map"]]), ctx,
                          audio_src=path, color=info.get("color"), yuv=True)
    src = cadence.Retimed(nio.FrameSource(path), plan)
    src.method = "opencv"
    try:
        return _write_all(out, view_size(src.W, src.H), src.n, (src.get(f) for f in range(src.n)), ctx,
                          audio_src=path, color=color_of(path))
    finally:
        if hasattr(src, "close"):
            src.close()


def _sources(pairs):
    from nfc import cadence, io as nio
    from nfc.trim import Trimmed
    out = []
    for path, rng in pairs:
        r = cadence.Retimed(nio.FrameSource(path), cadence_of(path))
        r.method = "opencv"
        out.append(Trimmed(r, {"start": rng[0] / TPS, "end": rng[1] / TPS}))
    return out


def clip_sharp(ff, path, t0, dur, n=4):
    """컷 체크리스트용 가벼운 선명도 재료: 클립에 보이는 구간에서 고르게 n장 (한 번에 풀기) → regionmatch.sharp_stats."""
    from nfc import regionmatch
    from .prep import NOWIN
    dur = max(dur, 0.2)
    cmd = [ff, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t0):.4f}", "-t", f"{dur:.4f}", "-i", path, "-an",
           "-vf", f"fps={n / dur:.6f}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    probe = cv2.VideoCapture(path)
    W, H = int(probe.get(cv2.CAP_PROP_FRAME_WIDTH)), int(probe.get(cv2.CAP_PROP_FRAME_HEIGHT))
    probe.release()
    raw = subprocess.run(cmd, capture_output=True, check=True, **NOWIN).stdout
    k = len(raw) // (W * H * 3)
    if not k:
        raise ValueError("화면을 읽지 못했습니다")
    fr = np.frombuffer(raw[:k * W * H * 3], np.uint8).reshape(k, H, W, 3)
    if H > 1080:                  # 4K 등은 1080 기준으로 (잔결 기준이 1080)
        fr = np.stack([cv2.resize(f, (int(round(W * 1080 / H)), 1080), interpolation=cv2.INTER_AREA) for f in fr])
    return regionmatch.sharp_stats(list(fr))


class _FxView:
    """클립에 이미 걸린 효과(크기·위치 고정, 컷 연결 색감 등)를 입힌 모습으로 읽는다 — 보이는 그대로 견주게."""

    def __init__(self, src, fn):
        self.src, self.fn, self.n = src, fn, src.n

    def get(self, i):
        f = self.src.get(i)
        return self.fn(f, self.src.real(int(np.clip(i, 0, self.n - 1))))

    def real(self, i):
        return self.src.real(i)

    def close(self):
        self.src.close()


def color_match(ref_path, ref_rng, tgt_path, tgt_rng, cancel=None, ref_fx=None, tgt_fx=None):
    """색감만 맞추기: 맞출 클립 → 기준 클립 색감 (0.1.13의 색감만 맞추기와 같은 계산). 클립에 보이는 구간에서 본다.
    ref_fx·tgt_fx: 그 클립에 이미 걸려 남는 효과(프레임 함수) — 입힌 모습끼리 견준다 (예: 확대 보정으로 줄어든 잔결)."""
    from nfc import cadence, colormatch, io as nio, regionmatch
    from nfc.trim import Trimmed
    srcs = []
    try:
        for path, rng, fn in ((ref_path, ref_rng, ref_fx), (tgt_path, tgt_rng, tgt_fx)):
            r = cadence.Retimed(nio.FrameSource(path), cadence_of(path))
            r.method = "opencv"
            t = Trimmed(r, {"start": rng[0] / TPS, "end": rng[1] / TPS})
            srcs.append(_FxView(t, fn) if fn else t)
        cm = colormatch.ColorMatch(colormatch.sample(srcs[0]), colormatch.sample(srcs[1]), cancel)
        rm = regionmatch.RegionMatch(srcs[0], srcs[1], cancel)
        return MatchPlus(cm, rm, srcs[1].real(0))
    finally:
        for x in srcs:
            x.close()


# ── 방법 고르기 ───────────────────────────────────────────

def methods(sj, result, method="opencv"):
    """컷 연결을 잇는 방법들 (추천 순서). 각 항목: key, pick(후보 번호), opts, why."""
    cands, kind = result["cands"], result.get("kind") or {}
    raw = sj._raw
    first = {}
    for i, c in enumerate(cands):
        first.setdefault(c["kind"], i)
    out = []
    if "hardcut" in first:
        i = first["hardcut"]
        ok = cands[i].get("color_ok")
        out.append({"key": "hardcut", "pick": i, "opts": {},
                    "why": "서로 다른 숏으로 보여 보간 없이 붙이고 " + ("색감만 맞춥니다" if ok else "색감은 그대로 둡니다 (같은 물체를 찾지 못함)")})
    if "overlap" in first:
        i = first["overlap"]
        st = kind.get("still") or {}
        out.append({"key": "overlap", "pick": i, "opts": {},
                    "why": f"앞 영상 끝({st.get('a_sec', 0)}초)과 뒤 영상 앞({st.get('b_sec', 0)}초)이 멈춰 있어 "
                           f"{cands[i].get('lmax_sec', 0)}초 동안 겹쳐 넘깁니다"})
    if "cut" in first:
        i = first["cut"]
        c = cands[i]
        ghost, rec = None, "morph"
        try:
            p = sj.plan(raw[i], {}, "opencv")
            ghost, rec = p.info.get("ghost_px"), p.info.get("blend_rec", "morph")
        except Exception:      # noqa: BLE001
            pass
        g = f" · 어긋남 {ghost}px" if ghost is not None else ""
        cut = f"앞 {c['cut_a_sec']}초·뒤 {c['cut_b_sec']}초 잘라"
        mo = {"key": "morph", "pick": i, "opts": {"blend": "morph"},
              "why": f"움직임이 이어지는 지점({c.get('grade', '')})을 찾아 {cut} 모양을 옮겨 잇습니다{g}"}
        di = {"key": "dissolve", "pick": i, "opts": {"blend": "dissolve"},
              "why": f"같은 지점에서 {cut} 짧게 겹쳐 넘깁니다 (모핑하면 두 겹으로 비칠 때 낫습니다){g}"}
        out += [di, mo] if rec == "dissolve" else [mo, di]
    if "hardcut" not in first:
        out.append({"key": "hardcut", "pick": None, "opts": {},
                    "why": "자르지 않고 그대로 붙인 뒤 색감만 맞춥니다"})
    out.append({"key": "plain", "pick": None, "opts": {}, "why": "아무 처리 없이 그냥 붙입니다"})
    return out


VARIANT_NAMES = {"morph": "모핑", "dissolve": "디졸브", "cut": "바로 붙이기", "overlap": "멈춘 구간 겹치기",
                 "hardcut": "하드컷 (색감만)", "plain": "그냥 붙이기", "shot": "장면이 바뀌는 자리에서 잇기"}


def variants(result, top=2):
    """시험해 볼 잇기 방법 전부: 자를 지점 후보(위에서 top개)마다 모핑·디졸브·바로 붙이기,
    멈춘 구간 겹치기 후보, 하드컷(색감만), 그냥 붙이기."""
    cands = result["cands"]
    out = []
    for t in (result.get("shots") or [])[:1]:      # 되풀이된 앞(끝)부분을 빼고 영상 안의 장면 전환에서 잇기 (중간본 58-1)
        i = next((i for i, c in enumerate(cands) if c["kind"] == "cut"), None)
        out.append({"key": "shot", "pick": i, "opts": {}, "rank": 0, "shot": dict(t), "spoken": bool(t.get("spoken")), "label": VARIANT_NAMES["shot"],
                    "where": f"{'뒤 영상 앞' if t['side'] == 'b' else '앞 영상 끝'} {round(t['drop'] / FPS, 2)}초(되풀이된 부분)를 뺌"})
    skip = {int(k) for k, v in (result.get("sync") or {}).items() if v.get("repeat")}
    cuts = [i for i, c in enumerate(cands) if c["kind"] == "cut" and not c.get("sync")][:top]
    for r, i in enumerate(cuts):
        if i in skip:                             # 컷 뒤 동작이 되감기거나 건너뛰는 후보는 시험하지 않는다
            continue
        c = cands[i]
        where = f"앞 끝 {c['cut_a_sec']}초·뒤 앞 {c['cut_b_sec']}초 자름"
        far = c.get("grade") == "어긋남 큼"      # 모양 차이가 크면 모핑·디졸브는 물컹하게 섞일 뿐이라 시험하지 않는다
        for key, o in (("morph", {"blend": "morph"}), ("dissolve", {"blend": "dissolve"}), ("cut", {"morph": False})):
            if far and key != "cut":
                continue
            out.append({"key": key, "pick": i, "opts": o, "rank": r,
                        "label": f"{VARIANT_NAMES[key]} · 후보 {r + 1}", "where": where})
    # 그다음 후보들도 잘 맞으면 바로 붙이기로 (위 후보의 바로 붙이기가 하나도 통과하지 못했을 때만 시험, 중간본 57)
    best = cands[cuts[0]] if cuts else None
    more = [i for i, c in enumerate(cands) if best and c["kind"] == "cut" and not c.get("sync") and i not in cuts and c.get("grade") == "잘 맞음"
            and c["cut_a_sec"] + c["cut_b_sec"] <= best["cut_a_sec"] + best["cut_b_sec"] + 0.35]
    for r, i in enumerate(more[:2]):
        c = cands[i]
        out.append({"key": "cut", "pick": i, "opts": {"morph": False}, "rank": 3 + r, "more": True,
                    "label": f"바로 붙이기 · 후보 {len(cuts) + r + 1}", "where": f"앞 끝 {c['cut_a_sec']}초·뒤 앞 {c['cut_b_sec']}초 자름"})
    for i, c in enumerate(cands):                 # 이어진 시점 후보: 바로 붙이기만. 점수가 비슷하면 엔진 후보가 먼저 (rank 2)
        if c.get("sync"):
            out.append({"key": "cut", "pick": i, "opts": {"morph": False}, "rank": 2,
                        "label": "바로 붙이기 · 이어진 시점", "where": f"앞 끝 {c['cut_a_sec']}초·뒤 앞 {c['cut_b_sec']}초 자름"})
    for i, c in enumerate(cands):
        if c["kind"] == "overlap" and result.get("keep_still") and not c.get("follow"):
            continue                     # 컷 체크리스트에서 정지 구간을 '그대로'로 골랐으면 멈춘 부분을 겹쳐 줄이지 않는다
            # (카메라 따라가기 겹치기는 멈춘 쪽 장면을 한 장도 빼지 않고 다 보여 주고, 움직이는 쪽 끝만 겹치므로 그대로 시험 — 중간본 34)
        if c["kind"] == "overlap":
            out.append({"key": "overlap", "pick": i, "opts": {}, "rank": 0, "label": VARIANT_NAMES["overlap"],
                        "where": f"{c.get('lmax_sec', 0)}초 겹침"})
    hard = next((i for i, c in enumerate(cands) if c["kind"] == "hardcut"), None)
    out.append({"key": "hardcut", "pick": hard, "opts": {}, "rank": 0, "label": VARIANT_NAMES["hardcut"], "where": "자르지 않음"})
    out.append({"key": "plain", "pick": None, "opts": {"color": False}, "rank": 0, "label": VARIANT_NAMES["plain"],
                "where": "처리 없음"})
    return out


def hardcut_cand(sj):
    return {"kind": "hardcut", "seam": 0, "a": sj.A.last, "b": -1, "score": None, "grade": "하드컷",
            "cut_a_sec": 0.0, "cut_b_sec": 0.0}

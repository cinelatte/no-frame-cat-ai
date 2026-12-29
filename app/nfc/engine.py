"""NO FRAME CAT 처리 엔진.

창 프로그램은 이 파일의 Job 과 extras 의 저장 기능만 쓰면 된다.

    job = Job([영상1, 영상2, 영상3])          # 2~4개
    seams = job.analyze(progress)             # 이음매마다 후보 목록
    job.preview(0, seams[0][1], "미리보기.mp4")  # 후보 미리보기 (이음매 앞뒤 1초)
    out, info = job.render([seams[0][0], seams[1][0]],
                           options=[{"align": True, "morph": True}, {"align": False, "morph": True}])

후보의 종류 (후보의 "kind"):
  "cut"     : 보통 후보. 앞 영상 a 번까지, 뒤 영상 b+1 번부터 쓰고 이음매 앞뒤를 보간한다.
  "overlap" : 멈춘 구간 겹치기. 앞 영상 끝과 뒤 영상 앞이 둘 다 멈춰 있을 때, 그 구간끼리 겹쳐서
              긴 보간(기본 최대 1초)으로 생김새·크기·밝기 차이를 서서히 넘긴다. 두 영상 모두 자르지 않는다.
  "hardcut" : 그대로 잇기. 서로 다른 숏이면 자르기·위치 맞춤·보간 없이 붙이고, 색감만 앞 영상에 맞춘다.
              단 두 숏에서 같은 물체를 충분히 찾지 못하면 색감은 바꾸지 않는다 (밝기·색 차이가 연출 의도일 수
              있고, 공통 물체 없이 화면 전체 분포를 맞추면 색이 틀어지기 때문).
options 에는 "morph_len"(보간 길이 초: 0.25 / 0.5 / 1.0), "sharp"(선명도 맞춤, 기본 켬),
"blend"(보통 후보의 넘기는 방식: "auto" 추천대로 / "morph" / "dissolve"), "speed"(속도 맞춤, 기본 켬)도 줄 수 있다.

모든 영상은 24fps 로 되돌려 다룬다 (cadence: 30fps 로 바뀐 영상의 복사 프레임 빼기·간격 맞추기).

자르기: Job(paths, trims=[None, {"start": 0.5, "end": 9.0, "cuts": [[3.0, 3.5]]}, ...]) 처럼 영상마다
쓸 부분을 주면, 자른 결과를 하나의 영상처럼 다룬다 (이음매도 자른 결과에서 찾는다).
"""
import os
import uuid

import copy

import hashlib
import json

import cv2
import numpy as np

from . import candidates, cutkind, follow, morph, ramp, texture
from . import colormatch
from .io import Cancelled, FrameSource, VideoError, Writer, output_path, run
from . import io as _io
from .seam import SeamPlan, make_plan, window
from .trim import Trimmed
from . import cadence

SEARCH_SEC = 2.0      # 이음매 후보를 찾는 범위 (앞 영상 끝 / 뒤 영상 앞)
MIN_KEEP_SEC = 0.5    # 가운데 영상에서 최소로 남겨야 하는 길이
FADE_SEC = 1.0        # 색·위치 보정을 푸는 시간
HALF_SEC = 0.1        # 보간 구간의 절반 (30fps 에서 3프레임 -> 6프레임 구간)
AUDIO_FADE = 0.03     # 이음매에서 소리를 겹치는 길이(초)
CUT_FADE = 0.01       # 중간을 잘라낸 자리에서 소리를 겹치는 길이(초) — "틱" 소리 방지
SUFFIX = "NoFrameCat"
MORPH_LENS = (0.25, 0.5, 1.0)   # 고를 수 있는 보간 길이(초)
CUT_MORPH = 0.25      # 보통 후보의 기본 보간 길이
_FS_CACHE = {}         # 겹치기 따라가기·질감 계산 결과 (중간본 37: 시험·처리 화면마다 같은 계산을 처음부터 했다)
OVERLAP_MAX = 1.0     # 멈춘 구간 겹치기의 최대(기본) 보간 길이
OVERLAP_FOLLOW = 1.25 # 카메라 따라가기 겹치기 길이 (손으로 한 장면 10 컷2-1→2-2: 1.25초 디졸브, 중간본 36)
PREP_LEAD = 1.0       # 따라가기 겹치기: 섞기 이만큼 앞부터 또렷한 쪽을 서서히 흐리게·밝기를 맞춤 (손 작업: 1초 + 섞는 1.25초)
OVERLAP_MIN = 0.25    # 두 영상 모두 이만큼은 멈춰 있어야 겹치기 후보를 만든다
OVERLAP_SPILL = 0.25  # 멈춘 구간 뒤 움직임이 막 시작되는 부분도 이만큼은 겹치기에 넣을 수 있다


def _shift_inputs(part):
    """필터 문자열 맨 앞의 '[n:a]' 입력 번호를 1 올린다 (앞에 영상 파일 입력이 하나 더 붙을 때)."""
    import re
    return re.sub(r"^\[(\d+):a\]", lambda m: f"[{int(m.group(1)) + 1}:a]", part)


class _Sampler:
    """colormatch.sample 에 넘길 수 있게 get 함수를 영상처럼 감싼 것."""

    def __init__(self, get, n):
        self.get, self.n, self.last = get, n, n - 1


HARDCUT_COLOR_METHODS = ("pairs", "linear", "scene")   # 하드컷에서 색감을 바꾸는 경우 (scene: 장면이 달라 밝기·재질별로 맞춤)


class _CMGrade:
    """색감만 맞추기(ColorMatch)를 이음매 색감 맞춤(Grade) 자리에 쓰기 위한 것."""

    def __init__(self, cm):
        self.cm, self.info = cm, cm.info

    def apply(self, frame, k=0):
        return self.cm.apply(frame, 1.0)


def _sub(progress, lo, hi, label):
    if progress is None:
        return None
    return lambda f: progress(label, lo + (hi - lo) * max(0.0, min(1.0, f)))


class Job:
    def __init__(self, paths, trims=None, cadences=None, size=None):
        """cadences: 영상마다 cadence.analyze 결과 (없으면 여기서 검사). 모든 영상을 24fps 로 되돌려 다룬다.
        size: 모든 영상을 맞춰 읽을 크기 (없으면 첫 영상 크기)."""
        if not 2 <= len(paths) <= 4:
            raise VideoError("영상은 2개에서 4개까지 이어 붙일 수 있습니다.")
        first = FrameSource(paths[0], (*size, None)) if size else FrameSource(paths[0])
        spec = (first.W, first.H, None)
        raw = [first] + [FrameSource(p, spec) for p in paths[1:]]
        cads = list(cadences or []) + [None] * len(paths)
        self.cadences = [cads[k] or cadence.analyze(p, raw[k].info) for k, p in enumerate(paths)]
        self.retimed = [cadence.Retimed(s, self.cadences[k]) for k, s in enumerate(raw)]
        trims = list(trims or []) + [None] * len(paths)
        self.sources = [Trimmed(s, trims[k]) for k, s in enumerate(self.retimed)]
        for k, S in enumerate(self.sources):
            if S.n < 2:
                raise VideoError(f"자르고 남은 부분이 너무 짧습니다: {os.path.basename(paths[k])}")
        self.paths = list(paths)
        self.fps = self.retimed[0].fps            # 24fps
        f = float(self.fps)
        self.fade = max(1, round(f * FADE_SEC))
        self.half = max(1, round(f * HALF_SEC))
        self.search = max(2, round(f * SEARCH_SEC))
        self.min_keep = max(2, round(f * MIN_KEEP_SEC))
        self.candidates = [None] * (len(paths) - 1)
        self.kinds = [None] * (len(paths) - 1)       # 이음매마다 {"hardcut": bool, ...}
        self._cm_cache = {}
        self._ranges = [self._range(k) for k in range(len(paths) - 1)]

    # ---------- 탐색 범위 ----------
    def _ends(self, k):
        """k 번째 영상에서 (앞쪽 탐색 길이, 뒤쪽 탐색 길이)."""
        n = self.sources[k].n
        both = 0 < k < len(self.sources) - 1
        if both:
            s = min(self.search, (n - self.min_keep) // 2)
        else:
            s = min(self.search, n - self.min_keep - 1)
        if s < 2:
            raise VideoError(f"영상이 너무 짧습니다: {os.path.basename(self.paths[k])}")
        head = s if k > 0 else 0
        tail = s if k < len(self.sources) - 1 else 0
        return head, tail

    def _range(self, k):
        A, B = self.sources[k], self.sources[k + 1]
        a_tail = self._ends(k)[1]
        b_head = self._ends(k + 1)[0]
        a_lo = max(1, A.n - a_tail)
        return a_lo, A.last, b_head - 1

    # ---------- 1. 후보 찾기 ----------
    def analyze(self, progress=None, cancel=None):
        """이음매마다 후보 목록을 찾는다. 각 후보에는 a, b, score, grade 와
        잘라내는 길이(cut_a_sec: 앞 영상 끝에서, cut_b_sec: 뒤 영상 앞에서)가 들어 있다."""
        self._set_method("opencv")
        m = len(self._ranges)
        for k, (a_lo, a_hi, b_hi) in enumerate(self._ranges):
            cb = _sub(progress, k / m, (k + 1) / m, f"이음매 {k + 1} 후보 찾는 중")
            A, B = self.sources[k], self.sources[k + 1]
            cands = candidates.find(A, B, a_lo, a_hi, b_hi, progress=cb, cancel=cancel)
            for c in cands:
                c["kind"] = "cut"
                c["seam"] = k
                c["cut_a_sec"] = round((A.last - c["a"]) / float(self.fps), 2)
                c["cut_b_sec"] = round((c["b"] + 1) / float(self.fps), 2)
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            kind = {"hardcut": False}
            if not cands or cands[0]["score"] >= candidates.FAIR:
                hard, detail = cutkind.is_hardcut(A, B, cands[0] if cands else {"a": A.last, "b": -1})
                kind.update(hardcut=hard, hardcut_check=detail)
            if kind["hardcut"]:
                cm = self._hardcut_cm(k, A.get)
                cands.insert(0, {"kind": "hardcut", "seam": k, "a": A.last, "b": -1, "score": None,
                                 "grade": "하드컷", "cut_a_sec": 0.0, "cut_b_sec": 0.0,
                                 "color_ok": cm.info["method"] in HARDCUT_COLOR_METHODS,
                                 "color_info": cm.info})
            else:
                ov = self._overlap(k)
                kind["still"] = ov["still"]
                if ov["lmax"]:
                    cands.insert(0, {"kind": "overlap", "seam": k, "lmax": ov["lmax"],
                                     "lmax_sec": round(ov["lmax"] / float(self.fps), 2),
                                     **({"follow": ov["follow"]} if ov.get("follow") else {}),
                                     "score": None, "grade": "멈춘 구간", "cut_a_sec": 0.0, "cut_b_sec": 0.0,
                                     **self._overlap_ab(k, ov["lmax"])})
            self.kinds[k] = kind
            self.candidates[k] = cands
        if progress:
            progress("후보 찾기 완료", 1.0)
        return self.candidates

    # ---------- 이음매 종류 ----------
    def _overlap(self, k):
        """멈춘 구간 겹치기에 쓸 수 있는 최대 프레임 수 (못 쓰면 0)."""
        A, B = self.sources[k], self.sources[k + 1]
        f = float(self.fps)
        mx = max(2, round(f * OVERLAP_MAX))
        spill = round(f * OVERLAP_SPILL)
        # 가운데 영상은 앞뒤 이음매가 서로 침범하지 않게 길이의 절반까지만
        room_a = A.n if k == 0 else A.n // 2
        room_b = B.n if k + 1 == len(self.sources) - 1 else B.n // 2
        sa = cutkind.still_tail(A, mx + spill)
        sb = cutkind.still_head(B, mx + spill)
        still = {"a_sec": round(sa / f, 2), "b_sec": round(sb / f, 2)}
        lmax = min(mx, min(sa, sb) + spill, room_a - 1, room_b - 1) if min(sa, sb) >= round(f * OVERLAP_MIN) else 0
        # 카메라 따라가기 (중간본 33): 한쪽은 멈춰 있고 다른 쪽은 카메라만 움직이면(화면 전체가 함께), 멈춘 쪽을
        # 그 움직임에 맞춰 같이 움직이며 겹친다 → 멈춘 구간 길이에 묶이지 않고 길게 (생김새 차이를 천천히 넘김)
        mxf = max(2, round(f * OVERLAP_FOLLOW))
        for side, s_still, s_move in (("b", sb, sa), ("a", sa, sb)):
            if s_still < mx or s_move >= mx:
                continue
            L = min(mxf, room_a - 1, room_b - 1)
            if L <= lmax:
                continue
            if side == "b":              # 앞 영상이 움직임: 끝 L장 동안 화면 전체가 함께 움직였는지
                ok = follow.is_camera(A.get(A.last), A.get(max(0, A.last - L + 1))) is not None
            else:                        # 뒤 영상이 움직임: 처음 L장
                ok = follow.is_camera(B.get(0), B.get(min(B.last, L - 1))) is not None
            if ok:
                return {"lmax": max(0, L), "still": still, "follow": side}
        return {"lmax": max(0, lmax), "still": still}

    def _overlap_ab(self, k, L):
        """L 프레임 겹치기의 a, b. 보간 구간은 d = -c .. L-1-c (앞 영상 끝 L장과 뒤 영상 처음 L장)."""
        A = self.sources[k]
        c = L // 2
        return {"a": A.last - L + 1 + c, "b": c}

    def _hardcut_cm(self, k, get_a):
        """하드컷 색감 맞춤 계산. 앞 영상이 원본 그대로일 때(첫 이음매, 분석, 미리보기)만 기억해 두고 다시 쓴다."""
        A, B = self.sources[k], self.sources[k + 1]
        raw = k == 0 or getattr(get_a, "__self__", None) is A
        cm = self._cm_cache.get(k) if raw else None
        if cm is None:
            cm = colormatch.ColorMatch(colormatch.sample(_Sampler(get_a, A.n)), colormatch.sample(B))
            if raw:
                self._cm_cache[k] = cm
        return cm

    def morph_len(self, c, o):
        """이 후보에 실제로 쓸 보간 길이(프레임)."""
        f = float(self.fps)
        sec = (o or {}).get("morph_len") or ((OVERLAP_FOLLOW if c.get("follow") else OVERLAP_MAX)
                                             if c.get("kind") == "overlap" else CUT_MORPH)
        n = max(2, round(f * float(sec)))
        if c.get("kind") == "overlap":
            n = min(n, c["lmax"])
        return n

    def _make(self, k, c, o, get_a, get_b, method):
        """후보 c 와 선택 o 로 이음매 k 의 계획을 세운다. get_a 는 결과에 나가는 모습의 앞 영상 프레임."""
        A, B = self.sources[k], self.sources[k + 1]
        kind = c.get("kind", "cut")
        if kind == "hardcut":
            p = SeamPlan(A.last, -1, A.last, B.last, method=method)
            p.info["kind"] = "hardcut"
            if o["color"]:
                cm = self._hardcut_cm(k, get_a)
                p.info["grade"] = cm.info
                if cm.info["method"] in HARDCUT_COLOR_METHODS:
                    p.grade = _CMGrade(cm)
                else:
                    p.info["grade_skipped"] = "같은 물체를 찾지 못해 색감을 바꾸지 않음"
            return p
        L = self.morph_len(c, o)
        if kind == "overlap":
            ab = self._overlap_ab(k, L)
            p = make_plan(get_a, get_b, ab["a"], ab["b"], A.last, B.last, do_color=o["color"], do_align=False,
                          do_morph=False, fade=self.fade, method=method)
            cc = L // 2
            p.window, p.ease = (-cc, L - 1 - cc), True
            p.info.update(kind="overlap", morph_window=list(p.window), overlap_frames=L,
                          morph_method=method if (method != "rife" or morph.rife_ready()) else "opencv")
            p.fps = float(self.fps)
            key = self._fs_key(k, p, c, get_a, get_b)
            hit = _FS_CACHE.get(key) if key else None
            if hit is not None:                  # 같은 자리·같은 모습이면 다시 계산하지 않는다 (시험·처리 화면·다시 만들기마다 같았다)
                for name, v in hit.items():
                    setattr(p, name, v)
                p.info.update({n: dict(v) for n, v in hit.items() if n in ("soft", "prep") and v})
                if hit.get("follow"):
                    p.info["follow"] = {"side": hit["follow"]["side"], "frames": len(hit["follow"]["M"])}
                    p.info["blend"] = hit["blend"]
                return p
            self._follow_soft(p, c, get_a, get_b)
            if key:
                _FS_CACHE[key] = {"follow": p.follow, "soft": p.soft, "prep": getattr(p, "prep", None),
                                  "blend": p.blend, "ease": p.ease}
                while len(_FS_CACHE) > 64:
                    _FS_CACHE.pop(next(iter(_FS_CACHE)))
            return p
        p = make_plan(get_a, get_b, c["a"], c["b"], A.last, B.last, do_color=o["color"], do_align=o["align"],
                      do_morph=o["morph"], fade=self.fade, half=max(1, L // 2), method=method)
        p.info["kind"] = "cut"
        p.fps = float(self.fps)
        if o.get("sharp", True):
            a_fr = [get_a(i) for i in range(max(0, p.a - 2), p.a + 1)]
            # 뒤 영상은 컷 직후 여러 장으로 잰다 (중간본 38: 첫 장만 재면, 다음 장들이 원래 더 또렷한 컷(scene4→5)에서 앞 영상을 넘어섰다)
            b_at = [i for i in (p.b + 1, p.b + 3, p.b + 5, p.b + 8) if i <= B.last]
            b_fr = [p.correct_b(get_b(i), i) for i in b_at]
            amt, ea, eb = texture.sharp_amount(a_fr, b_fr, [texture.fade_weight(i - p.b, float(self.fps)) for i in b_at])
            p.sharp = amt
            p.info["sharp"] = {"amount": round(amt, 3), "a": round(ea, 2), "b": round(eb, 2)}
        if o.get("sharp", True):     # 인물 밝기 맞춤 (중간본 34: 손으로 한 장면 10 컷1→2-1 방식) — 선명도 맞춤과 같은 길이로 서서히
            fb1 = p.correct_b(get_b(p.b + 1), p.b + 1)
            dl = texture.focus_l_shift(get_a(p.a), fb1)
            if dl:
                p.lshift = dl
                p.info["lshift"] = dl
        if o["morph"]:
            fa, fb = get_a(p.a), p.correct_b(get_b(p.b + 1), p.b + 1)
            shape = texture.shape_diff(fa, fb)
            move = max(texture.motion_px(get_a(max(0, p.a - 1)), fa),
                       texture.motion_px(fb, p.correct_b(get_b(min(B.last, p.b + 2)), min(B.last, p.b + 2))))
            # 디졸브로 겹쳐질 같은 순간의 두 프레임 (앞 영상 a, 뒤 영상 b) — 이 둘이 어긋난 만큼 두 겹으로 비친다
            ghost = texture.shape_diff(fa, p.correct_b(get_b(p.b), p.b)) if p.b >= 0 else shape
            rec = texture.recommend(ghost)
            blend = o.get("blend") or "auto"
            p.info.update(shape_px=round(shape, 2), ghost_px=round(ghost, 2), move_px=round(move, 2), blend_rec=rec,
                          dissolve_frames=texture.dissolve_len(move))
            self._apply_blend(p, rec if blend == "auto" else blend)
        if o.get("speed", True):
            va = ramp.speed(get_a, range(max(0, p.a - 5), p.a + 1))
            vb = ramp.speed(B.get, range(p.b + 1, min(B.last, p.b + 7) + 1))
            r = ramp.decide(va, vb, self.fps)
            p.info["speed"] = {"a": round(va, 2), "b": round(vb, 2)}
            if r is not None:
                room_ok = (r["side"] == "in" and p.b + 1 + r["m"] <= B.last) or \
                          (r["side"] == "out" and p.a - r["m"] >= 1)
                if room_ok:
                    p.ramp = r
                    p.info["ramp"] = {k: r[k] for k in ("side", "sec", "r0", "va", "vb")}
        return p

    def _fs_key(self, k, p, c, get_a, get_b):
        """따라가기·질감 계산을 다시 쓸 열쇠: 두 영상(파일·구간)·자를 자리·보간 구간·색 맞춤·뒤 영상 위치 보정,
        그리고 보간 구간 양 끝 화면의 작은 지문 (앞 클립에 걸린 효과가 바뀌면 다시 계산되게)."""
        try:
            d0, d1 = p.window
            fp = []
            for f in (get_a(p.a + d1), get_b(p.b + d0)):
                t = cv2.resize(f, (32, 18), interpolation=cv2.INTER_AREA)
                fp.append(hashlib.md5(t.tobytes()).hexdigest()[:12])
            A, B = self.sources[k], self.sources[k + 1]
            def src(S):
                return (getattr(S, "path", None), int(S.real(0)) if hasattr(S, "real") else 0, int(S.n))
            owner = getattr(get_b, "__self__", None)
            fit = getattr(owner, "fit", None) if owner is not None else None
            fk = json.dumps(fit, sort_keys=True, default=str) if fit else ""
            return (src(A), src(B), int(p.a), int(p.b), tuple(p.window), c.get("follow"), p.grade is not None, fk, tuple(fp))
        except Exception:      # noqa: BLE001  열쇠를 못 만들면 늘 새로 계산
            return None

    @staticmethod
    def _follow_soft(p, c, get_a, get_b):
        """겹치기: 카메라 따라가기 변환과 질감 맞춤 (follow.py)."""
        d0, d1 = p.window
        side = c.get("follow")
        if side in ("a", "b"):
            Ms = {}
            if side == "b":              # 뒤(멈춘) 영상이 앞 영상 카메라를 따라감 — 앞 영상이 끝나는 자리(d1)에서 그대로
                ref = get_a(p.a + d1)
                for d in range(d0, d1):
                    M = follow.transform(ref, get_a(p.a + d))
                    if M is not None:
                        Ms[d] = M
            else:                        # 앞(멈춘) 영상이 뒤 영상 카메라를 따라감 — 뒤 영상이 시작하는 자리(d0)에서 그대로
                ref = get_b(p.b + d0)
                for d in range(d0 + 1, d1 + 1):
                    M = follow.transform(ref, get_b(p.b + d))
                    if M is not None:
                        Ms[d] = M
            if Ms:
                p.follow = {"side": side, "M": Ms}
                p.info["follow"] = {"side": side, "frames": len(Ms)}
                # 카메라를 이미 맞췄으니 섞기는 디졸브로 (모핑은 흐름으로 또 끌어 가운데가 흐려지고 가장자리 줄을 끌어들였다)
                p.blend = "dissolve"
                p.info["blend"] = "dissolve"
                p.ease = True
                Job._prep(p, get_a, get_b)
                return
        fa, fb = get_a(p.a + d0), get_b(p.b + d1)
        sa, sb = follow.soft_sigma(fa, fb), follow.soft_sigma(fb, fa)
        if sa or sb:
            p.soft = {"side": "a" if sa else "b", "sigma": sa or sb}
            p.info["soft"] = dict(p.soft)

    @staticmethod
    def _prep(p, get_a, get_b):
        """따라가기 겹치기의 넘어가기 준비 (손으로 한 장면 10 컷2-1→2-2와 같게, 중간본 36):
        섞기 PREP_LEAD 초 앞부터 섞기 끝까지, 또렷한 쪽을 서서히 흐리게 해 다른 쪽 질감에, 밝기도 다른 쪽에 맞춘다.
        (섞는 동안 또렷한 두 안개 무늬가 함께 보이면 두 겹으로 보인다 — 먼저 한쪽을 부드럽게 해 두고 섞는다)"""
        d0, d1 = p.window
        L = d1 - d0 + 1
        fa = get_a(p.a + d1)                               # 앞 영상 마지막 장
        fb = p.correct_b(get_b(p.b + d0), p.b + d0)        # 뒤 영상 첫 장 (보이는 모습)
        sa, sb = follow.match_sigma(fa, fb), follow.match_sigma(fb, fa)
        if sa:
            side, sig = "a", sa
        elif sb:
            side, sig = "b", sb
        else:                                              # 질감이 같으면 밝기만 — 움직이는 쪽을
            side, sig = ("a" if p.follow["side"] == "b" else "b"), 0.0
        la = float(cv2.cvtColor(fa, cv2.COLOR_BGR2LAB)[..., 0].mean())
        lb = float(cv2.cvtColor(fb, cv2.COLOR_BGR2LAB)[..., 0].mean())
        dl = (lb - la) if side == "a" else (la - lb)
        dl = float(np.clip(dl, -12, 12)) if abs(dl) >= 0.25 else 0.0
        if not sig and not dl:
            return
        n = L + max(1, round(float(p.fps or 24) * PREP_LEAD))
        edge = (p.a + d1) if side == "a" else (p.b + d0)
        p.prep = {"side": side, "n": int(n), "edge": int(edge), "sigma": round(sig, 2), "dl": round(dl, 2)}
        p.info["prep"] = dict(p.prep)

    @staticmethod
    def _prep_fx(p, side, n, frame):
        pr = getattr(p, "prep", None)
        if not pr or pr["side"] != side:
            return frame
        N, e = pr["n"], pr["edge"]
        t = (n - (e + 1 - N)) / N if side == "a" else (e + N - n) / N
        if t <= 0:
            return frame
        t = min(1.0, t)
        w = t * t * (3 - 2 * t)
        if pr["sigma"] * w > 0.05:
            frame = follow.blur(frame, pr["sigma"] * w)
        if pr["dl"]:
            frame = texture.shift_l(frame, pr["dl"] * w)
        return frame

    @staticmethod
    def _overlap_fx(p, d, fa, fb, mix):
        """겹치기 한 장: 멈춘 쪽을 카메라에 맞춰 옮기고, 또렷한 쪽을 넘어가는 만큼 흐리게."""
        if p.follow:
            M = p.follow["M"].get(d)
            if M is not None:
                if p.follow["side"] == "b":
                    fb = follow.warp(fb, M)
                else:
                    fa = follow.warp(fa, M)
        if p.soft:
            if p.soft["side"] == "a":
                fa = follow.blur(fa, p.soft["sigma"] * mix)
            else:
                fb = follow.blur(fb, p.soft["sigma"] * (1 - mix))
        return fa, fb

    def _apply_blend(self, p, blend):
        """보통 후보의 보간 구간을 모핑 또는 디졸브로 정한다 (디졸브 길이는 움직임으로 4 또는 6프레임)."""
        p.blend = blend
        p.info["blend"] = blend
        if blend == "dissolve":
            L = p.info.get("dissolve_frames", 4)
            p.window = window(p.a, p.b, p.last_a, p.last_b, half=L // 2)
            p.info["morph_window"] = list(p.window) if p.window else None

    # ---------- 2. 계획 ----------
    def _plans(self, choices, options, method):
        plans = []

        def proc(k, n):
            f = self.sources[k].get(n)
            return plans[k - 1].correct_b(f, n) if k > 0 else f

        for k, c in enumerate(choices):
            A, B = self.sources[k], self.sources[k + 1]
            start = plans[k - 1].b + 1 if k > 0 else 0
            o = {"color": True, "align": True, "morph": True}
            o.update((options or [{}] * len(choices))[k] or {})
            p = self._make(k, c, o, lambda n, k=k: proc(k, n), B.get, method)
            lo_b = -1 if c.get("kind") == "hardcut" else 0
            if not (start < p.a <= A.last and lo_b <= p.b < B.last):
                raise VideoError(f"이음매 {k + 1} 의 지점이 영상 범위를 벗어났습니다.")
            if p.window and start > p.a + p.window[0]:
                raise VideoError(f"이음매 {k + 1} 의 보간 구간이 앞 이음매와 겹칩니다. 보간 길이를 줄여 주세요.")
            plans.append(p)
        return plans, proc

    @staticmethod
    def _frame(plans, proc, k, n):
        """k 번째 영상 n 번 프레임이 결과 영상에 나가는 모습 (보간 포함)."""
        if k < len(plans):                      # 뒤 이음매의 보간 구간 (앞쪽)
            p = plans[k]
            mix = p.mix_at(n - p.a)
            if mix is not None:
                d = n - p.a
                fa = Job._prep_fx(p, "a", n, proc(k, n))
                fb = Job._prep_fx(p, "b", p.b + d, proc(k + 1, p.b + d))
                fa, fb = Job._overlap_fx(p, d, fa, fb, mix)
                return Job._blend(p, fa, fb, mix)
        if k > 0:                               # 앞 이음매의 보간 구간 (뒤쪽)
            p = plans[k - 1]
            d = n - p.b
            mix = p.mix_at(d)
            if mix is not None and d > 0:
                fa = Job._prep_fx(p, "a", p.a + d, proc(k - 1, p.a + d))
                fb = Job._prep_fx(p, "b", n, proc(k, n))
                fa, fb = Job._overlap_fx(p, d, fa, fb, mix)
                return Job._blend(p, fa, fb, mix)
        f = proc(k, n)
        if k < len(plans):                      # 넘어가기 준비 (보간 구간 밖)
            f = Job._prep_fx(plans[k], "a", n, f)
        if k > 0:
            f = Job._prep_fx(plans[k - 1], "b", n, f)
        return f

    @staticmethod
    def _blend(p, fa, fb, mix):
        if p.blend == "dissolve":
            out = cv2.addWeighted(fa, 1.0 - mix, fb, mix, 0)
            return out
        return morph.between(fa, fb, mix, p.method)

    def _set_method(self, method):
        """24fps 로 되돌릴 때 사이 프레임을 만드는 방식 (저장: RIFE, 분석·미리보기: OpenCV)."""
        for R in self.retimed:
            R.method = method if (method != "rife" or morph.rife_ready()) else "opencv"

    def _tracks(self, plans):
        """영상마다 결과에 나가는 구간과 읽을 위치들 [(k, 원본 시작, 원본 끝, 위치들)].
        속도 맞춤 구간은 위치가 소수(사이 프레임)이고, 그 구간 소리는 위치 수에 맞춰 늘린다."""
        out = []
        for k, S in enumerate(self.sources):
            start = plans[k - 1].b + 1 if k > 0 else 0
            end = plans[k].a if k < len(plans) else S.last
            head = plans[k - 1].ramp if k > 0 and getattr(plans[k - 1], "ramp", None) and \
                plans[k - 1].ramp["side"] == "in" else None
            tail = plans[k].ramp if k < len(plans) and getattr(plans[k], "ramp", None) and \
                plans[k].ramp["side"] == "out" else None
            mid0 = start + head["m"] if head else start
            mid1 = end - tail["m"] if tail else end
            if mid1 < mid0 - 1:                      # 앞뒤 속도 맞춤이 겹치면 뒤쪽은 쓰지 않음
                tail, mid1 = None, end
                plans[k].ramp = None
            if head:
                out.append((k, start, start + head["m"] - 1, ramp.positions(head, start)))
            if mid1 >= mid0:
                out.append((k, mid0, mid1, list(range(mid0, mid1 + 1))))
            if tail:
                out.append((k, end - tail["m"] + 1, end, ramp.positions(tail, end)))
        return out

    def _frame_at(self, plans, proc, k, x, method):
        """소수 위치 x 의 프레임 (정수면 그대로, 아니면 앞뒤 프레임 사이를 보간)."""
        n = int(np.floor(x + 1e-6))
        f = x - n
        a = self._frame(plans, proc, k, n)
        if f < 1e-3:
            return a
        b = self._frame(plans, proc, k, min(n + 1, self.sources[k].last))
        return morph.between(a, b, f, method)

    # ---------- 3. 저장 ----------
    def render(self, choices, options=None, out_path=None, progress=None, method="rife", cancel=None):
        """고른 후보로 이어 붙여 저장한다.

        choices: 이음매마다 고른 후보 (analyze 가 돌려준 것)
        options: 이음매마다 {"align": bool, "morph": bool, "color": bool} (생략하면 모두 켬)
        돌려주는 값: (저장한 파일 경로, 이음매별 처리 정보)
        """
        if len(choices) != len(self.sources) - 1:
            raise VideoError("이음매마다 지점을 하나씩 골라야 합니다.")
        if progress:
            progress("준비 중", 0.0)
        self._set_method(method)
        plans, proc = self._plans(choices, options, method)
        out_path = out_path or output_path(self.paths[0], SUFFIX, ".mp4")
        tracks = self._tracks(plans)
        segs = [(k, f0, f1, len(pos)) for k, f0, f1, pos in tracks]
        total = sum(len(pos) for *_, pos in tracks)
        tmp = os.path.join(os.path.dirname(os.path.abspath(out_path)), f".nfc_{uuid.uuid4().hex[:8]}.mp4")
        first = self.sources[0].info
        w = Writer(tmp, self.sources[0].W, self.sources[0].H, self.fps, first["vbitrate"], first["color"])
        try:
            done = 0
            for k, f0, f1, pos in tracks:
                for x in pos:
                    if cancel is not None and cancel.is_set():
                        w.close_quietly()
                        raise Cancelled()
                    w.write(self._frame_at(plans, proc, k, x, method))
                    done += 1
                    if progress and done % 10 == 0:
                        progress("이어 붙이는 중", 0.95 * done / total)
            w.close()
            if progress:
                progress("소리 합치는 중", 0.96)
            self._mux(tmp, segs, out_path, total)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
            for S in self.sources:
                S.close()
        if progress:
            progress("완료", 1.0)
        return out_path, [p.info for p in plans]

    def preview_frames(self, k, cand, seconds=1.0, option=None, method="opencv", size=None):
        """미리보기용 프레임 목록과 이음매 위치(뒤 영상 첫 프레임의 순번)를 돌려준다.

        미리보기는 빠르게 보여 주는 것이 목적이라 보간은 기본으로 OpenCV 방식을 쓰고,
        앞 영상은 다른 이음매의 보정 없이 원본 그대로 쓴다.
        """
        import cv2
        A, B = self.sources[k], self.sources[k + 1]
        s = max(1, round(float(self.fps) * seconds))
        o = {"color": True, "align": True, "morph": True}
        o.update(option or {})
        self._set_method(method)
        plan = self._make(k, cand, o, A.get, B.get, method)
        proc = lambda kk, n: A.get(n) if kk == 0 else plan.correct_b(B.get(n), n)
        if plan.window:                       # 보간이 길면 미리보기도 그만큼 길게
            s = max(s, plan.window[1] - plan.window[0] + 1 + round(float(self.fps) * 0.5))
        tracks, seam_at = self._preview_tracks(plan, k, s)
        out = []
        for kk, _, _, pos in tracks:
            for x in pos:
                f = self._frame_at([plan], proc, kk, x, method)
                if size:
                    f = cv2.resize(f, size, interpolation=cv2.INTER_AREA)
                out.append(f)
        return out, seam_at, plan.info, [(k + kk, f0, f1, len(pos)) for kk, f0, f1, pos in tracks]

    def _preview_tracks(self, plan, k, s):
        """미리보기 구간 (이음매 앞뒤 s 프레임, 속도 맞춤 포함). kk 는 0(앞 영상) / 1(뒤 영상)."""
        B = self.sources[k + 1]
        f0, f1 = max(0, plan.a - s + 1), plan.a
        g0, g1 = plan.b + 1, min(B.last, plan.b + s)
        r = plan.ramp
        tracks = []
        if r and r["side"] == "out":
            f0 = max(0, min(f0, plan.a - r["m"] - 3))
            if plan.a - r["m"] >= f0:
                tracks.append((0, f0, plan.a - r["m"], list(range(f0, plan.a - r["m"] + 1))))
            tracks.append((0, plan.a - r["m"] + 1, plan.a, ramp.positions(r, plan.a)))
        else:
            tracks.append((0, f0, f1, list(range(f0, f1 + 1))))
        seam_at = sum(len(t[3]) for t in tracks)
        if r and r["side"] == "in":
            s0 = plan.b + 1
            tracks.append((1, s0, s0 + r["m"] - 1, ramp.positions(r, s0)))
            g1 = max(g1, min(B.last, s0 + r["m"] + 6))
            if g1 >= s0 + r["m"]:
                tracks.append((1, s0 + r["m"], g1, list(range(s0 + r["m"], g1 + 1))))
        else:
            tracks.append((1, g0, g1, list(range(g0, g1 + 1))))
        return tracks, seam_at

    def preview_pair(self, k, cand, seconds=1.0, option=None, method="opencv", size=None):
        """보통 후보에서 모핑과 디졸브 미리보기를 함께 만든다 (보간 구간 밖 프레임은 한 번만 만든다).
        돌려주는 값: ({"morph": 프레임들, "dissolve": 프레임들}, 이음매 순번, 정보, 구간)"""
        A, B = self.sources[k], self.sources[k + 1]
        o = {"color": True, "align": True, "morph": True}
        o.update(option or {})
        o["blend"] = "morph"
        self._set_method(method)
        pm = self._make(k, cand, o, A.get, B.get, method)
        pd = copy.copy(pm)
        pd.info = dict(pm.info)
        self._apply_blend(pd, "dissolve")
        s = max(1, round(float(self.fps) * seconds))
        tracks, seam_at = self._preview_tracks(pm, k, s)
        cache = {}

        def proc(kk, n):
            key = (kk, n)
            if key not in cache:
                cache[key] = A.get(n) if kk == 0 else pm.correct_b(B.get(n), n)
            return cache[key]

        out = {"morph": [], "dissolve": []}
        for kk, _, _, pos in tracks:
            for x in pos:
                for name, p in (("morph", pm), ("dissolve", pd)):
                    f = self._frame_at([p], proc, kk, x, method)
                    if size:
                        f = cv2.resize(f, size, interpolation=cv2.INTER_AREA)
                    out[name].append(f)
        info = dict(pm.info)
        info["dissolve_window"] = list(pd.window) if pd.window else None
        return out, seam_at, info, [(k + kk, f0, f1, len(pos)) for kk, f0, f1, pos in tracks]

    def preview(self, k, cand, out_path, seconds=1.0, option=None, method="opencv"):
        """이음매 k 를 후보 cand 로 이었을 때 앞뒤 seconds 초를 짧은 영상 파일로 만든다 (소리 포함)."""
        A = self.sources[k]
        frames, _, info, segs = self.preview_frames(k, cand, seconds, option, method)
        tmp = out_path + ".tmp.mp4"
        w = Writer(tmp, A.W, A.H, self.fps, A.info["vbitrate"], A.info["color"])
        for f in frames:
            w.write(f)
        w.close()
        try:
            self._mux(tmp, segs, out_path, sum(s[3] for s in segs))
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return out_path, info

    # ---------- 소리 ----------
    def _audio_graph(self, segs, total_frames):
        """segs 의 소리를 잘라 이어 붙이는 ffmpeg 입력과 필터. 이음매에서는 AUDIO_FADE 초,
        중간을 잘라낸 자리에서는 CUT_FADE 초 겹친다. segs 의 번호는 자른 결과 기준. 소리가 하나도 없으면 None.
        필터의 입력 번호는 0 부터 (영상 파일을 앞에 붙일 때는 _shift_inputs 로 1씩 민다)."""
        fps = float(self.fps)
        pieces = []                                  # (영상 k, 원본 시작 초, 원본 끝 초, 앞과 겹치는 길이)
        for idx, sg in enumerate(segs):
            k, f0, f1 = sg[:3]
            nout = sg[3] if len(sg) > 3 else f1 - f0 + 1
            S = self.sources[k]
            if nout != f1 - f0 + 1:                  # 속도 맞춤 구간: 한 조각으로 읽어 늘림
                r0, r1 = S.real(f0) if hasattr(S, "real") else f0, S.real(f1) if hasattr(S, "real") else f1
                d = 0.0 if idx == 0 else (CUT_FADE if segs[idx - 1][0] == k else AUDIO_FADE)
                pieces.append((k, r0 / fps, (r1 + 1) / fps, d, nout / fps))
                continue
            parts_k = S.pieces(f0, f1) if hasattr(S, "pieces") else [(f0, f1)]
            for j, (r0, r1) in enumerate(parts_k):
                if idx == 0 and j == 0:
                    d = 0.0
                elif j > 0 or (segs[idx - 1][0] == k):
                    d = CUT_FADE
                else:
                    d = AUDIO_FADE
                pieces.append((k, r0 / fps, (r1 + 1) / fps, d, (r1 + 1 - r0) / fps))
        auds = [self.sources[k].info["audio"] for k, *_ in pieces]
        if not any(auds):
            return None
        sr = next(a["sample_rate"] for a in auds if a)
        inputs, parts = [], []
        for idx, (k, t0, t1, d_in, odur) in enumerate(pieces):
            lead = min(d_in / 2, t0) if d_in else 0.0
            if idx < len(pieces) - 1:
                d_out, nt0 = pieces[idx + 1][3], pieces[idx + 1][1]
                tail = d_out - min(d_out / 2, nt0)
            else:
                tail = 0.0
            s, e = t0 - lead, t1 + tail
            tempo = (t1 - t0) / odur if odur > 0 else 1.0
            want = odur + lead + tail
            if auds[idx]:
                inputs += ["-i", self.sources[k].path]
                stretch = ""
                if abs(tempo - 1) > 1e-3:          # 속도 맞춤 구간: 음 높이는 그대로 두고 늘림
                    tt = tempo
                    while tt < 0.5:
                        stretch += "atempo=0.5,"
                        tt /= 0.5
                    stretch += f"atempo={tt:.5f},"
                parts.append(f"[{len(inputs) // 2 - 1}:a]atrim=start={s:.6f}:end={e:.6f},asetpts=PTS-STARTPTS,"
                             f"aresample={sr},aformat=sample_fmts=fltp:channel_layouts=stereo,{stretch}"
                             f"apad=whole_dur={want:.6f},atrim=duration={want:.6f}[s{idx}]")
            else:
                parts.append(f"anullsrc=r={sr}:cl=stereo,atrim=duration={want:.6f}[s{idx}]")
        cur = "s0"
        for idx in range(1, len(pieces)):
            parts.append(f"[{cur}][s{idx}]acrossfade=d={pieces[idx][3]}:c1=tri:c2=tri[x{idx}]")
            cur = f"x{idx}"
        parts.append(f"[{cur}]apad,atrim=duration={total_frames / fps:.6f}[aout]")
        return inputs, parts

    def _mux(self, video, segs, out_path, total_frames):
        """영상에 소리를 붙인다 (_audio_graph 참고)."""
        g = self._audio_graph(segs, total_frames)
        if g is None:
            run([_io.FFMPEG, "-v", "error", "-y", "-i", video, "-c", "copy", "-movflags", "+faststart",
                 out_path], check=True)
            return
        inputs, parts = g
        parts = [_shift_inputs(x) for x in parts]
        run([_io.FFMPEG, "-v", "error", "-y", "-i", video] + inputs +
            ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", out_path], check=True)

    def preview_audio(self, k, segs):
        """미리보기 구간(preview_frames 가 돌려준 segs)의 소리를 저장할 때와 같은 방식으로 이어 붙인 WAV 바이트.
        (창의 웹 표시 엔진이 어떤 것이든 재생할 수 있게 압축하지 않은 WAV.) 소리가 없으면 None."""
        import tempfile
        g = self._audio_graph(segs, sum(s[3] for s in segs))
        if g is None:
            return None
        inputs, parts = g
        fd, out = tempfile.mkstemp(suffix=".wav", prefix="nfc_pv_")
        os.close(fd)
        try:
            run([_io.FFMPEG, "-v", "error", "-y"] + inputs + ["-filter_complex", ";".join(parts), "-map", "[aout]",
                 "-c:a", "pcm_s16le", out], check=True)
            with open(out, "rb") as fh:
                return fh.read()
        finally:
            if os.path.exists(out):
                os.remove(out)

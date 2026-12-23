"""옷 색만 맞추기 — 창(기준·바꿀 옷 고르기 → 정지 화면으로 확인 → 적용)과 뒤에서 만드는 일.

클립에는 효과 하나(Fx kind="outfit", 늘 맨 앞)만 붙는다. 값은 고른 색과 고친 자리뿐이라 작고, 무거운 계산(소재 훑기·빼기 자리
따라가기)은 캐시에 두며 없어지면 같은 값으로 다시 만든다. 화면은 '색감만 맞추기'와 같은 길(fxr)로 소재 전체를 한 번 만든다.

효과의 값 p: {"v": 2, "src": 바꿀 옷 색, "dst": 기준 옷 색(curve: 밝기 순위마다의 색), "keep": 원본 색 남기기(0~1), "bright": 옷 밝기(0=원래, 1=기준만큼),
  "mult": 색 진하기(1=기준 그대로), "adds": 더 넣은 색들, "skips": 빼기 자리들, "ref": 기준 이름, "at": 기준 화면을 다시 띄울 자리}
"v"가 없으면 중간본 43에서 적용한 것 — 그때 계산 그대로 둔다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pickle
import threading
import time
from collections import OrderedDict

import cv2
import numpy as np

from nfcore import ops, resolve
from nfcore.time import TPS

from . import aioutfit, prep

LIMIT = {"keep": (0.0, 1.0), "bright": (0.0, 1.0), "mult": (0.0, 1.5), "tone": (-25.0, 25.0)}      # 막대들의 범위
VIEW_W = 960                 # 미리보기 그림 크기
_locks, _lg, _finder = {}, threading.Lock(), None


def finder():
    """얼굴 찾기는 처음 쓸 때 한 번만 불러온다."""
    global _finder
    from nfc import face
    with _lg:
        if _finder is None:
            if not face.ready():
                raise ValueError("얼굴 찾기 부품이 없어 옷 색을 맞출 수 없습니다 (프로그램을 다시 풀어 주세요)")
            _finder = face.Faces()
    return _finder


def _lock(k):
    with _lg:
        return _locks.setdefault(k, threading.Lock())


def _key(*parts):
    from nfc import outfit
    return hashlib.sha1(json.dumps([outfit.VER, parts], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def scan_file(root, sig):
    return os.path.join(root, "grade", "os-" + _key(sig) + ".pkl")


def skip_file(root, sig, p):
    q = {k: p.get(k) for k in ("src", "dst", "adds", "skips")}
    return os.path.join(root, "grade", "ok-" + _key(sig, q) + ".pkl")


def _save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.part"
    with open(tmp, "wb") as f:
        pickle.dump(obj, f, protocol=4)
    os.replace(tmp, path)


def _load(path):
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception:      # noqa: BLE001  없거나 깨졌으면 다시 만든다
        return None


def source(path):
    from nfc import cadence, io as nio
    from . import seamwork as sw
    r = cadence.Retimed(nio.FrameSource(path), sw.cadence_of(path))
    r.method = "opencv"
    return r


class Fn:
    """소재 하나의 옷 색 바꾸기: f(화면, 24fps 번호) → 화면."""

    def __init__(self, plan, p):
        self.plan, self.v = plan, vals_of(p)
        self.after = None            # 이 뒤에 걸리는 색감 맞춤들 (fx_chain이 넣는다)

    def __call__(self, frame, f):
        return self.plan.apply(frame, int(f), after=self.after, **self.v)


def vals_of(p):
    """효과 값에서 막대 값들. 중간본 43 것은 진하기만, 색 기울기(tone)는 중간본 49부터."""
    v = {k: float(min(b, max(a, p.get(k, 1.0 if k == "mult" else 0.0)))) for k, (a, b) in LIMIT.items()}
    return v


def load(root, sig, p):
    """효과 → 프레임 함수. 계산 파일이 없으면 None."""
    from nfc import outfit
    sc = _load(scan_file(root, sig))
    if sc is None or getattr(sc, "ver", 0) != outfit.VER:
        return None
    sk = _load(skip_file(root, sig, p)) if p.get("skips") else []
    if sk is None:
        return None
    return Fn(outfit.Plan(sc, p["src"], p["dst"], sk, p.get("adds") or ()), p)


def ensure(root, sig, path, p, tick=None):
    """계산 파일(소재 훑기·빼기 자리 따라가기)을 만들어 둔다. tick(0~1): 진행·멈춤."""
    from nfc import outfit
    tick = tick or (lambda f: None)
    with _lock(sig):
        sf, kf = scan_file(root, sig), skip_file(root, sig, p)
        sc = _load(sf)
        need = p.get("skips") and not os.path.exists(kf)
        if sc is not None and getattr(sc, "ver", 0) == outfit.VER and not need:
            return
        src = source(path)
        try:
            if sc is None or getattr(sc, "ver", 0) != outfit.VER:
                sc = outfit.scan(src.get, src.n, finder(), lambda f: tick(f * (.8 if need else 1)))
                _save(sf, sc)
            if need:
                plan = outfit.Plan(sc, p["src"], p["dst"], (), p.get("adds") or ())
                out = []
                for s in p["skips"]:
                    k = outfit.Skip.at(plan, src.get(int(s["f"])), int(s["f"]), s["x"], s["y"])
                    if not k.face(sc):
                        k.track(src.get, sc, lambda: tick(.9))
                    out.append(k)
                _save(kf, out)
        finally:
            src.close()


def _read_image(path):
    try:
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)           # 한글 경로도 읽게
    except OSError:
        img = None
    if img is None:                                                        # 영상 파일이면 가운데 장면
        c = cv2.VideoCapture(path)
        n = int(c.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        c.set(cv2.CAP_PROP_POS_FRAMES, max(0, n // 2))
        ok, img = c.read()
        c.release()
        if not ok:
            raise ValueError("이미지로 열 수 없는 파일입니다 (PNG·JPG를 고르세요)")
    return img


def _jpg(img, w=VIEW_W, q=90):
    h = int(round(img.shape[0] * w / img.shape[1]))
    if img.shape[1] > w:
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1]).decode()


def _outline(img, w):
    """고른 옷을 노란 선과 옅은 노란색으로 보여 준다."""
    k = VIEW_W / img.shape[1]
    if k < 1:
        img, w = [cv2.resize(x, (VIEW_W, int(round(x.shape[0] * k))), interpolation=cv2.INTER_AREA) for x in (img, w)]
    el = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))      # noqa: E731
    m = cv2.morphologyEx((w > .5).astype(np.uint8) * 255, cv2.MORPH_CLOSE, el(9))
    m = (cv2.GaussianBlur(m, (0, 0), 1.6) > 127).astype(np.uint8)
    c, h = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    f, lim = np.zeros_like(m), img.shape[0] * img.shape[1] * 2e-5
    for x, q in zip(c, h[0] if h is not None else ()):
        if q[3] < 0 and cv2.contourArea(x) > lim:
            cv2.drawContours(f, [x], -1, 255, -1)
    for x, q in zip(c, h[0] if h is not None else ()):
        if q[3] >= 0 and cv2.contourArea(x) > lim * 12:
            cv2.drawContours(f, [x], -1, 0, -1)
    o = cv2.addWeighted(img, .76, np.full_like(img, (78, 193, 242)), .24, 0)
    o = np.where(f[..., None] > 0, o, img)
    cv2.drawContours(o, cv2.findContours(f, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)[0], -1, (78, 193, 242), 2, cv2.LINE_AA)
    return o


class _Clip:
    """창이 열려 있는 동안 클립 하나의 재료: 몇 장의 색 분포(가벼운 훑기), 보고 있는 화면."""

    def __init__(self, c, m):
        self.id, self.path, self.sig, self.name = c.id, m.path, m.sig, os.path.splitext(os.path.basename(m.path))[0]
        self.f0 = int(c.src_in * 24 // TPS)
        self.f1 = max(self.f0 + 1, int((c.src_in + c.dur) * 24 // TPS))
        self.src, self.view, self.quick = None, OrderedDict(), None
        self.adds, self.skips, self.memo = [], [], (None, None, None)
        self.own = {}                # 이 클립만 다르게 한 막대 값
        self.lock = threading.Lock()

    def at(self, pos):
        return int(round(self.f0 + (self.f1 - 1 - self.f0) * min(1.0, max(0.0, float(pos)))))

    def frame(self, f):
        """재는 크기의 화면 (최근 3장 기억)."""
        from nfc import outfit
        if f not in self.view:
            if self.src is None:
                self.src = source(self.path)
            self.view[f] = outfit._fit(self.src.get(min(f, self.src.n - 1))).copy()
            while len(self.view) > 3:
                self.view.popitem(last=False)
        self.view.move_to_end(f)
        return self.view[f]

    def sample(self):
        """가벼운 훑기: 고르게 뽑은 7장의 색 분포 (잠근 채로 부른다)."""
        from nfc import outfit
        if self.quick is None:
            if self.src is None:
                self.src = source(self.path)
            n = self.src.n
            ix = sorted({int(round(v)) for v in np.linspace(self.f0, min(self.f1, n) - 1, 7)})
            self.quick = outfit.scan_still({i: outfit._fit(self.src.get(i)) for i in ix}, set(), finder())
            self.quick.n = n
        return self.quick

    def close(self):
        with self.lock:
            if self.src is not None:
                self.src.close()
            self.src = None
            self.view.clear()


class OutfitDesk:
    def __init__(self, api):
        self.api = api
        self.s = None                # 열린 창: {"clips", "ref", "dst", "src", "vals": 막대 세 개, "moved": 사용자가 옮긴 막대들}
        self.prev = {}               # 클립 → 그전에 다 만들어 둔 효과 값 (멈추면 이것으로 돌아간다)
        self.prep = 0                # 미리보기 만드는 중인 수 (노캣 말풍선)
        self._rl = threading.Lock()

    # ── 창 ──
    def open(self, ids):
        from nfc import outfit
        self.close()
        p = self.api._ed.project
        by, pos = p.media_by_id(), {c.id: c for _, c in p.timeline.clips()}
        cs = [pos[i] for i in ids if i in pos and pos[i].media in by and by[pos[i].media].kind == "video" and os.path.exists(by[pos[i].media].path)]
        cs = [c for t, c in p.timeline.clips() if t.kind == "video" and c in cs]
        if not cs:
            raise ValueError("옷 색을 바꿀 영상 클립을 고르세요")
        finder()
        clips = [_Clip(c, by[c.media]) for c in sorted(cs, key=lambda c: c.start)]
        old = [next((x for x in c.fx if x.id == ops.OUTFIT), None) for c in sorted(cs, key=lambda c: c.start)]
        s = self.s = {"clips": clips, "ref": None, "dst": None, "src": None, "refname": "", "moved": set(),
                      "vals": {"keep": outfit.KEEP, "bright": outfit.BRIGHT, "mult": 1.0, "tone": 0.0}}
        for k, x in zip(clips, old):
            if x:
                k.adds, k.skips = list(x.p.get("adds") or ()), list(x.p.get("skips") or ())
        if old[0]:                                                   # 다시 고치기: 그때 고른 색으로 시작
            q = old[0].p
            s["src"] = dict(q["src"])
            if q.get("v"):                                           # 중간본 43에서 적용한 것은 기준 옷을 다시 클릭해야 새 방식으로 맞춘다
                s.update(dst=dict(q["dst"]), refname=q.get("ref", ""), vals=vals_of(q), moved=set(LIMIT))
                s["ref"] = self._ref_at(q)
                for k, x in zip(clips, old):
                    if x and x.p.get("v"):
                        k.own = {n: v for n, v in vals_of(x.p).items() if abs(v - s["vals"][n]) > 1e-6}
        refs = [{"id": c.id, "name": os.path.splitext(os.path.basename(by[c.media].path))[0]} for t, c in p.timeline.clips()
                if t.kind == "video" and c.media in by and by[c.media].kind == "video"]
        threading.Thread(target=self._warm, args=(s,), daemon=True).start()
        return {"clips": [{"id": k.id, "name": k.name} for k in clips], "refs": refs, "warn": self._neighbors(p, clips),
                "src": self._color(s["src"]), "dst": self._color(s["dst"]), "vals": s["vals"], "own": {k.id: k.own for k in clips if k.own},
                "ref": s["refname"], "again": bool(s["dst"]), "old": bool(old[0]) and not s["dst"],
                "refimg": _jpg(s["ref"]["img"]) if s["ref"] else "", "ai": self.ai_info()}

    def _ref_at(self, q):
        """적용할 때 적어 둔 자리에서 기준 화면을 다시 띄운다 (파일이 없어졌으면 None — 색은 남아 있어 고칠 수 있다)."""
        from nfc import outfit
        a = q.get("at") or {}
        try:
            if not a.get("path") or not os.path.exists(a["path"]):
                return None
            if a.get("f") is None:
                img = _read_image(a["path"])
            else:
                src = source(a["path"])
                try:
                    img = src.get(int(a["f"])).copy()
                finally:
                    src.close()
            return {"img": outfit._fit(img), "name": q.get("ref", ""), "at": dict(a)}
        except Exception:      # noqa: BLE001
            self.api._log.exception("옷 색 기준 화면을 다시 열지 못함")
            return None

    def _warm(self, s):
        """옷을 고르는 동안 미리보기 재료를 미리 뽑아 둔다."""
        for k in s["clips"]:
            if self.s is not s:
                break
            try:
                with k.lock:
                    if self.s is s:
                        k.sample()
                        k.frame(k.at(.5))
            except Exception:      # noqa: BLE001  미리 하는 일이라 안 되면 누를 때 다시
                self.api._log.exception("옷 색 미리 준비 실패")
        if self.s is not s:                                           # 그사이 창이 닫혔으면 영상도 닫는다
            for k in s["clips"]:
                k.close()

    def _neighbors(self, p, clips):
        """이어짐으로 처리한 컷 연결의 한쪽만 고르면 그 자리에서 옷 색이 갈린다."""
        ids = {k.id for k in clips}
        pos = {c.id: c for _, c in p.timeline.clips()}
        by = p.media_by_id()
        nm = lambda i: os.path.splitext(os.path.basename(by[pos[i].media].path))[0]      # noqa: E731
        out = []
        for s in p.timeline.seams:
            if s.kind == "nfc" and (s.pre or s.post) and s.left in pos and s.right in pos and (s.left in ids) != (s.right in ids):
                o = s.right if s.left in ids else s.left
                if not any(x.id == ops.OUTFIT and x.on for x in pos[o].fx):
                    out.append(nm(o))
        return out

    def close(self):
        s, self.s = self.s, None
        for k in (s or {}).get("clips", ()):
            k.close()
        r = (s or {}).get("ref")
        if r and r.get("clip"):
            r["clip"].close()

    def _need(self):
        if not self.s:
            raise ValueError("창이 닫혔습니다. 다시 열어 주세요")
        return self.s

    @staticmethod
    def _color(c):
        from nfc import outfit
        return dict(rgb=c["rgb"], name=outfit.color_name(c), hue=c["hue"]) if c else None

    def clip(self, cid):
        k = next((k for k in self._need()["clips"] if k.id == cid), None)
        if k is None:
            raise ValueError("창이 닫혔습니다. 다시 열어 주세요")
        return k

    # ── 기준 화면 ──
    def ref_clip(self, cid, pos):
        s = self._need()
        r = s["ref"]
        if not r or not r.get("clip") or r["clip"].id != cid:
            p = self.api._ed.project
            _, c = p.timeline.find(cid)
            if r and r.get("clip"):
                r["clip"].close()
            r = s["ref"] = {"clip": _Clip(c, p.media_by_id()[c.media])}
        k = r["clip"]
        with k.lock:
            r["img"] = k.frame(k.at(pos))
            r["at"] = {"path": k.path, "f": k.at(pos)}
        s["refname"] = r["name"] = k.name
        return {"img": _jpg(r["img"]), "name": k.name}

    def ref_file(self, path):
        s = self._need()
        img = _read_image(path)
        from nfc import outfit
        if s["ref"] and s["ref"].get("clip"):
            s["ref"]["clip"].close()
        s["refname"] = os.path.splitext(os.path.basename(path))[0]
        s["ref"] = {"img": outfit._fit(img), "name": s["refname"], "at": {"path": path, "f": None}}
        return {"img": _jpg(s["ref"]["img"]), "name": s["refname"]}

    # ── 옷 고르기 ──
    def pick_ref(self, x, y):
        from nfc import outfit
        s = self._need()
        if not s["ref"]:
            raise ValueError("기준 화면을 먼저 고르세요")
        img = s["ref"]["img"]
        c = outfit.pick(img, x, y)
        w = s["ref"]["w"] = self._one(img, c)
        s["dst"] = c = outfit.refine(img, w, x, y, c)
        s["refname"] = s["ref"]["name"]
        self._first(s)
        return {"color": self._color(c), "img": _jpg(_outline(img, w)), "plain": _jpg(img), "vals": s["vals"]}

    @staticmethod
    def _first(s):
        """원본 색 남기기의 처음 값은 두 옷 색에 따라 (사용자가 옮긴 뒤로는 건드리지 않는다)."""
        from nfc import outfit
        if s["src"] and s["dst"] and "keep" not in s["moved"]:
            s["vals"]["keep"] = outfit.keep_for(s["src"], s["dst"])

    def _one(self, img, c):
        """화면 한 장에서 고른 색의 옷 자리."""
        from nfc import outfit
        with self._busy():
            sc = outfit.scan_still({0: img}, {0}, finder())
            return outfit.Plan(sc, c, c).mask(img, 0)

    def target(self, cid, pos):
        k = self.clip(cid)
        with k.lock:
            return {"img": _jpg(k.frame(k.at(pos)))}

    def pick_src(self, cid, pos, x, y):
        from nfc import outfit
        s, k = self._need(), self.clip(cid)
        with k.lock:
            f = k.at(pos)
            img = k.frame(f)
        c = outfit.pick(img, x, y)
        if c["ratio"] < outfit.MIN_RATIO * .7:
            raise ValueError(f"{outfit.color_name(c)}에 가까운 자리라 색으로 옷을 가려낼 수 없습니다. 색이 있는 옷을 클릭하세요")
        w = self._one(img, c)
        c = outfit.refine(img, w, x, y, c)
        c.pop("curve", None)
        s["src"] = c
        self._first(s)
        for q in s["clips"]:                                          # 옷을 새로 고르면 고친 자리도 처음부터
            q.adds, q.skips = [], []
        return {"color": self._color(c), "img": _jpg(_outline(img, w)), "vals": s["vals"]}

    # ── 정지 화면으로 확인 ──
    def _busy(self):
        desk = self

        class B:
            def __enter__(self):
                with desk._rl:
                    desk.prep += 1
                desk.api._tasks.push(force=True)

            def __exit__(self, *a):
                with desk._rl:
                    desk.prep -= 1
                desk.api._tasks.push(force=True)
        return B()

    def _plan(self, k, f, img):
        """미리보기용 계획: 다 훑은 결과가 있으면 그것, 없으면 고르게 뽑은 몇 장으로."""
        from nfc import outfit
        s = self._need()
        full = _load(scan_file(self.api._cache, k.sig))
        if full is not None and getattr(full, "ver", 0) == outfit.VER:
            sc = full
        else:
            sc = k.sample()
            one = outfit.scan_still({f: img}, {f}, finder())
            sc = _with(sc, one.tracks)
        plan = outfit.Plan(sc, s["src"], s["dst"], (), k.adds)
        for q in k.skips:
            if int(q["f"]) == f:
                plan.skips.append(outfit.Skip.at(outfit.Plan(sc, s["src"], s["dst"], (), k.adds), img, f, q["x"], q["y"]))
            else:                                                     # 다른 장면에서 뺀 자리: 얼굴에 붙은 것이면 여기서도 보여 준다
                m = self._carry(k, sc, q, f)
                if m is not None:
                    plan.skips.append(m)
        return plan

    def _carry(self, k, sc, q, f):
        from nfc import outfit
        try:
            g = int(q["f"])
            im = k.frame(g)
            one = outfit.scan_still({g: im}, {g}, finder())
            a = outfit.Skip.at(outfit.Plan(_with(sc, one.tracks), self.s["src"], self.s["dst"], (), k.adds), im, g, q["x"], q["y"])
            c = np.array([a.x0 + a.m.shape[1] / 2, a.y0 + a.m.shape[0] / 2])
            A = [t[2][0] for t in one.tracks if np.hypot(*(c - t[2][0].mean(0))) < .85 * np.ptp(t[2][0], 0).max()]
            B = [t[2][min(f - t[0], len(t[2]) - 1)] for t in sc.tracks if t[0] <= f <= t[1]]
            if not A or not B:
                return None
            B.sort(key=lambda L: np.hypot(*(L.mean(0) - A[0].mean(0))))
            M, _ = cv2.estimateAffinePartial2D(A[0], B[0])
            if M is None:
                return None
            a.M = {f: M}
            return a
        except Exception:      # noqa: BLE001  미리보기에서만 쓰는 도움이라 안 되면 넘어간다
            return None

    def vals(self, k):
        return {**self._need()["vals"], **k.own}

    def set_vals(self, vals, cid=None):
        """막대 옮김. cid가 있으면 그 클립만 (None 값이면 다시 모두와 같게)."""
        s = self._need()
        for n, v in (vals or {}).items():
            if n not in LIMIT:
                continue
            a, b = LIMIT[n]
            if cid:
                k = self.clip(cid)
                if v is None:
                    k.own.pop(n, None)
                else:
                    k.own[n] = round(float(min(b, max(a, v))), 3)
            elif v is not None:
                s["vals"][n] = round(float(min(b, max(a, v))), 3)
                s["moved"].add(n)
        return {"vals": s["vals"], "own": {k.id: k.own for k in s["clips"] if k.own}}

    def _ready_plan(self, k, f):
        """보고 있는 화면의 계획과 옷 자리 (막대만 옮기면 다시 찾지 않는다)."""
        s = self._need()
        img = k.frame(f)
        key = (f, json.dumps([s["src"], s["dst"], k.adds, k.skips]))
        if k.memo[0] != key:
            pl = self._plan(k, f, img)
            k.memo = (key, pl, pl.mask(img, f) if pl.found else None)
        return img, k.memo[1], k.memo[2]

    def _picked(self):
        s = self._need()
        if not s["src"] or not s["dst"]:
            raise ValueError("기준 옷과 바꿀 옷을 먼저 클릭하세요")
        return s

    def still(self, cid, pos):
        """클립 하나의 원본 | 새 색 (정지 화면)."""
        self._picked()
        k = self.clip(cid)
        from nfc import outfit
        t0 = time.time()
        with self._busy(), k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            out = pl.apply(img, f, w=w, **self.vals(k))
            state, why = "ok", "준비됨"
            if not pl.found:
                state, why = "none", "이 클립에서 같은 옷을 찾지 못했습니다"
            elif pl.big < outfit.SMALL:
                state, why = "check", "인물이 아주 작아 색이 덜 바뀔 수 있습니다 — 확인 필요"
        self.api._log.debug("옷 색 미리보기 %s %d번 %.2f초", k.name, f, time.time() - t0)
        return {"a": _jpg(img), "b": _jpg(out), "state": state, "why": why, "fix": len(k.adds) + len(k.skips)}

    def four(self, cid, pos):
        """원본 색 남기기 네 칸 (같은 장면, 옷 밝기·진하기는 지금 막대 값)."""
        self._picked()
        k = self.clip(cid)
        with self._busy(), k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            v = self.vals(k)
            return {"four": [{"keep": q, "img": _jpg(pl.apply(img, f, w=w, **dict(v, keep=q)), 640, 91)} for q in aioutfit.KEEPS]}

    def fix(self, cid, pos, tool, x=0.0, y=0.0):
        """미리보기에서 클릭: 'skip' 여기는 빼기 · 'add' 여기도 넣기 · 'undo' 하나 되돌리기."""
        from nfc import outfit
        k = self.clip(cid)
        with k.lock:
            f = k.at(pos)
            img = k.frame(f)
            if tool == "skip":
                k.skips.append({"f": f, "x": round(float(x), 4), "y": round(float(y), 4)})
                k.last = "skips"
            elif tool == "add":
                c = outfit.pick(img, x, y)
                if c["ratio"] < outfit.MIN_RATIO * .5:
                    raise ValueError(f"{outfit.color_name(c)}에 가까운 자리라 넣을 수 없습니다")
                k.adds.append(self._plan(k, f, img).add_of(c, f))
            elif tool == "undo":
                L = k.skips if getattr(k, "last", "") == "skips" and k.skips else k.adds or k.skips
                if L:
                    L.pop()
            if tool == "add":
                k.last = "adds"
        return self.still(cid, pos)

    # ── AI 버튼 ──
    def ai_info(self):
        """버튼에 보일 것: 쓸 수 있는지, 이유, 한 번에 드는 예상 비용."""
        from . import aiapi
        api = self.api
        if not (api._settings.get("ai_feat") or {}).get("outfit", {}).get("on", True):
            return {"on": False, "why": "AI API 칸에서 '옷 색 추천·검사·미세 조정'이 꺼져 있습니다", "usd": 0}
        try:
            why = api.ai_why()
            if why:
                return {"on": False, "why": why, "usd": 0}
            use = api.ai_use()
            cost = lambda size: round(sum(aiapi.price(pv, api._feat_model("outfit", pv), *size)                    # noqa: E731
                                          for pv in (["claude", "openai"] if use == "both" else [use]) if (api._settings.get(pv) or {}).get("on")), 3)
            return {"on": True, "why": "", "usd": cost(aiapi.FEATURES["outfit"]["size"]), "tune": cost(aioutfit.TUNE_SIZE), "many": cost(aioutfit.MANY_SIZE)}
        except Exception as e:      # noqa: BLE001
            api._log.exception("AI 버튼 준비 실패")
            return {"on": False, "why": str(e), "usd": 0}

    def _ask(self, task, parts, system, schema):
        """net 줄에서 보내고 기다린다 (노캣 'Asking AI'). → 답 목록."""
        from . import aiapi
        api, done, box = self.api, threading.Event(), {}

        def run(ctx):
            try:
                box["rs"] = api.ai_ask(task, "", max_tokens=700, system=system, ctx=ctx, parts=parts, schema=schema, feature="outfit")
            except aiapi.AIError as e:
                box["err"] = str(e)
            except Exception as e:      # noqa: BLE001
                box["err"] = str(e) or "AI에 묻지 못했습니다"
                raise
            finally:
                done.set()
        api._q.add("ai", run, lane="net", prio=8, label=task)
        if not done.wait(240):
            raise ValueError("AI의 답을 받지 못했습니다 (시간이 너무 오래 걸림)")
        if "rs" not in box:
            raise ValueError(box.get("err") or "AI에 묻지 못했습니다")
        return box["rs"]

    def _need_ai(self):
        a = self.ai_info()
        if not a["on"]:
            raise ValueError(a["why"])

    def ai_pick(self, cid, pos):
        """AI 추천: 네 칸 가운데 기준과 가장 비슷한 칸 (표시만, 값은 바꾸지 않는다)."""
        from . import aiapi
        s = self._picked()
        self._need_ai()
        if not s["ref"] or s["ref"].get("img") is None:
            raise ValueError("기준 화면을 다시 열 수 없어 견줄 수 없습니다. '옷 다시 고르기'에서 기준 화면을 다시 넣어 주세요")
        k = self.clip(cid)
        with k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            v = self.vals(k)
            outs = [pl.apply(img, f, w=w, **dict(v, keep=q)) for q in aioutfit.KEEPS]
        rs, got = self._ask("옷 색 추천", aioutfit.pick_parts(s["ref"]["img"], outs), aioutfit.PICK_SYS, aioutfit.PICK_SCHEMA), []
        for r in rs:
            try:
                got.append(dict(aioutfit.read_pick(r["text"]), who=aiapi.PROVIDERS[r["who"]]["name"]))
            except aiapi.AIError:
                self.api._log.warning("옷 색 추천: 답을 읽지 못함 (%s)", r["who"])
        if not got:
            raise ValueError("AI의 답을 읽지 못했습니다")
        self.api._log.info("옷 색 추천 %s: %s", k.name, [(g["who"], g["keep"], g["sure"], g["tips"]) for g in got])
        return {"picks": got, "usd": round(sum(r.get("usd") or 0 for r in rs), 4), "skip": rs[0].get("skip") or []}

    def ai_tune(self, cid, pos):
        """AI 자동 미세 조정: 색 기울기·밝기를 조금씩 바꾼 모습을 기준과 견주게 해서 최대 두 번 다가간다.
        막대 값은 바꾸지 않는다 — 지금 색과 고친 색들을 돌려주고, 고르는 것은 사용자다."""
        from . import aiapi
        s = self._picked()
        self._need_ai()
        if not s["ref"] or s["ref"].get("img") is None:
            raise ValueError("기준 화면을 다시 열 수 없어 견줄 수 없습니다. '옷 다시 고르기'에서 기준 화면을 다시 넣어 주세요")
        k = self.clip(cid)
        with k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            if w is None:
                raise ValueError("이 클립에서 같은 옷을 찾지 못해 맞출 것이 없습니다")
            v = self.vals(k)
        draw = lambda q: pl.apply(img, f, w=w, **q)                                   # noqa: E731
        if s["ref"].get("w") is None:
            s["ref"]["w"] = self._one(s["ref"]["img"], s["dst"])
        steps, usd, skip, step = [{"vals": v, "img": _jpg(draw(v)), "say": ""}], 0.0, [], {n: 1.0 for n in aioutfit.AXES}
        last = {}
        for turn in range(aioutfit.TUNE_MAX):
            rows = aioutfit.tune_rows(pl, v, step, LIMIT)
            if not rows:
                break
            rs = self._ask(f"옷 색 미세 조정 {turn + 1}", aioutfit.tune_parts(s["ref"], {n: [draw(q) for q in qs] for n, qs in rows.items()}, w, s["dst"]["hue"]),
                           aioutfit.TUNE_SYS, aioutfit.TUNE_SCHEMA)
            usd, skip = usd + sum(r.get("usd") or 0 for r in rs), rs[0].get("skip") or skip
            got = []
            for r in rs:
                try:
                    got.append(aioutfit.read_tune(r["text"]))
                except aiapi.AIError:
                    self.api._log.warning("옷 색 미세 조정: 답을 읽지 못함 (%s)", r["who"])
            if not got:
                if turn:
                    break
                raise ValueError("AI의 답을 읽지 못했습니다")
            new, moved = aioutfit.move(v, rows, got, step, last, s["dst"]["hue"])
            self.api._log.info("옷 색 미세 조정 %s %d번째: %s → %s", k.name, turn + 1, got, new)
            if not moved:
                break
            v = new
            steps.append({"vals": v, "img": _jpg(draw(v)), "say": moved, "why": got[0]["why"]})
        return {"steps": steps, "usd": round(usd, 4), "skip": skip}

    def ai_check(self, cid, pos, many=False):
        """AI 검사: 잘못 칠해진 곳을 찾아 미리 고친 모습까지 (받아들이기 전에는 아무것도 바꾸지 않는다).
        many: 클립의 처음·가운데·끝을 한 번에."""
        from . import aiapi
        self._picked()
        self._need_ai()
        k = self.clip(cid)
        at = [(p, n) for p, n in (aioutfit.SCENES if many else ((pos, ""),))]
        seen, shots = set(), []
        with k.lock:
            for p, n in at:
                f = k.at(p)
                if f in seen:
                    continue
                seen.add(f)
                img, pl, w = self._ready_plan(k, f)
                if w is None:
                    raise ValueError("이 클립에서 같은 옷을 찾지 못해 검사할 것이 없습니다")
                shots.append((p, n, f, img, pl, w, pl.apply(img, f, w=w, **self.vals(k))))
        rs, raw = self._ask("옷 색 검사", aioutfit.check_parts([(q[3], q[6], q[5]) for q in shots]), aioutfit.CHECK_SYS, aioutfit.CHECK_SCHEMA), []
        ok = 0
        for r in rs:
            try:
                for m in aioutfit.read_check(r["text"]):
                    raw.append(dict(m, who=aiapi.PROVIDERS[r["who"]]["name"]))
                ok += 1
            except aiapi.AIError:
                self.api._log.warning("옷 색 검사: 답을 읽지 못함 (%s)", r["who"])
        if not ok:
            raise ValueError("AI의 답을 읽지 못했습니다")
        items, drop = [], 0
        from nfc import outfit
        with self._busy(), k.lock:
            v = self.vals(k)
            for m in raw:
                if m["frame"] >= len(shots):
                    drop += 1
                    continue
                p, label, f, img, pl, w, out = shots[m["frame"]]
                q = aioutfit.spot(pl, img, f, w, m)
                if q is None:
                    drop += 1
                    continue
                same = next((i for i in items if i["pos"] == p and i["tool"] == ("skip" if m["kind"] == "spill" else "add") and np.hypot(i["x"] - q[0], i["y"] - q[1]) < .07), None)
                if same:                                             # 두 AI가 같은 곳을 짚음
                    same["who"] = "Claude·ChatGPT" if same["who"] != m["who"] else same["who"]
                    continue
                tool = "skip" if m["kind"] == "spill" else "add"
                P = outfit.Plan(pl.sc, pl.src, pl.dst, pl.skips, pl.adds)
                if tool == "skip":
                    P.skips = P.skips + [outfit.Skip.at(pl, img, f, *q)]
                else:
                    P.adds = P.adds + [pl.add_of(outfit.pick(img, *q), f)]
                w2 = P.mask(img, f)
                fixed = P.apply(img, f, w=w2, **v)
                if int((cv2.absdiff(fixed, out).max(2) > 9).sum()) < 150:      # 고쳐도 눈에 띄게 달라지지 않으면 보여 주지 않는다
                    drop += 1
                    continue
                H, W = w.shape
                bx = int(W * .17)
                x0, y0 = int(np.clip(q[0] * W - bx, 0, W - 2 * bx)), int(np.clip(q[1] * H - bx * 9 // 16, 0, max(0, H - bx * 9 // 8)))
                S = (slice(y0, y0 + bx * 9 // 8), slice(x0, x0 + 2 * bx))
                items.append({"tool": tool, "pos": p, "label": label, "x": round(q[0], 4), "y": round(q[1], 4), "where": m["where"], "who": m["who"], "sure": m["sure"],
                              "a": _jpg(out[S], 480), "b": _jpg(fixed[S], 480)})
        self.api._log.info("옷 색 검사 %s: AI가 짚은 곳 %d · 고칠 수 있는 곳 %d · 버림 %d", k.name, len(raw), len(items), drop)
        return {"items": items[:8 if many else 5], "raw": len(raw), "scenes": len(shots), "usd": round(sum(r.get("usd") or 0 for r in rs), 4), "skip": rs[0].get("skip") or []}

    # ── 적용 ──
    def apply(self, skip_ids=()):
        s = self._picked()
        at = (s["ref"] or {}).get("at")
        of = lambda k: {n: v for n, v in self.vals(k).items() if n != "tone" or v}      # noqa: E731  (안 쓴 값은 적지 않아 예전 화면을 그대로 쓴다)
        sets = {k.id: {"v": 2, "src": dict(s["src"]), "dst": dict(s["dst"]), **of(k), "adds": list(k.adds), "skips": list(k.skips),
                       "ref": s["refname"], **({"at": dict(at)} if at else {})} for k in s["clips"] if k.id not in set(skip_ids)}
        if not sets:
            raise ValueError("옷을 찾은 클립이 없어 적용할 것이 없습니다")
        n = self.set(sets)
        self.api._log.info("옷 색만 맞추기 적용 %d개: %s → %s (기준 %s, %s)", n, s["src"], {k: v for k, v in s["dst"].items() if k != "curve"},
                           s["refname"], s["vals"])
        self.close()
        return n

    def set(self, sets, label="옷 색만 맞추기"):
        api = self.api
        with api._lock:
            p = api._ed.project
            by = p.media_by_id()
            pos = {c.id: c for _, c in p.timeline.clips()}
            sets = {i: q for i, q in sets.items() if i in pos}
            for i in sets:
                c = pos[i]
                x = next((x for x in c.fx if x.id == ops.OUTFIT), None)
                if x and self._ready(c, by[c.media].sig):
                    self.prev[i] = dict(x.p)
                elif not x:
                    self.prev.pop(i, None)
            api._ed.do("set_outfit", label=label, sets=sets)
        for k in list(api._seams.fails):                               # 전에 실패했던 것도 다시 해 본다
            if k.startswith("fx-"):
                api._seams.fails.pop(k, None)
        return len(sets)

    def _ready(self, c, sig):
        k = resolve.fx_key(sig, c.fx)
        return bool(k and os.path.exists(prep.render_path(self.api._cache, k)))

    def states(self, tl, by):
        """클립마다 옷 색 상태: done · wait · fail (타임라인 표시)."""
        out = {}
        for t, c in tl.clips():
            if t.kind != "video" or c.media not in by or not any(x.id == ops.OUTFIT and x.on for x in c.fx):
                continue
            k = resolve.fx_key(by[c.media].sig, c.fx)
            out[c.id] = "done" if os.path.exists(prep.render_path(self.api._cache, k)) else \
                "fail" if self.api._seams.fails.get(k, 0) >= 2 else "wait"
        return out

    def stop(self):
        """진행 카드의 멈추기: 끝난 클립은 새 색으로 남기고, 나머지는 바꾸기 전으로."""
        api = self.api
        with api._lock:
            p = api._ed.project
            st = self.states(p.timeline, p.media_by_id())
            back = {i: self.prev.get(i) for i, s in st.items() if s != "done"}
            for j in api._q.pending():
                if j.tag == "outfit":
                    api._q.cancel(job_id=j.id)
            if back:
                api._ed.do("set_outfit", label="옷 색 맞추기 멈춤", sets=back)
        api._log.info("옷 색 맞추기 멈춤: %d개 되돌림", len(back))
        api._notify({"type": "toast", "text": f"옷 색 맞추기를 멈췄습니다 — 끝난 클립은 새 색, 나머지 {len(back)}개는 바꾸기 전 그대로입니다"})
        api._changed_async()

    # ── 다른 처리에서 부르는 것 ──
    def ensure(self, clip, ctx=None):
        m = self.api._ed.project.media_by_id()[clip.media]
        x = next(x for x in clip.fx if x.id == ops.OUTFIT)
        t0 = time.time()
        ensure(self.api._cache, m.sig, m.path, x.p, (lambda f: ctx.progress(f)) if ctx else None)
        if time.time() - t0 > 1:
            self.api._log.info("옷 색: 소재 훑기 %s %.1f초", os.path.basename(m.path), time.time() - t0)


def _with(sc, tracks):
    """색 분포는 sc 그대로, 얼굴 자리만 바꾼 가벼운 사본."""
    import copy
    q = copy.copy(sc)
    q.tracks = list(tracks)
    return q

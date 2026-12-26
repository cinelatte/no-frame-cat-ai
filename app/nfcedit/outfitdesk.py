"""옷 색만 맞추기 — 창(기준·바꿀 옷 고르기 → 정지 화면으로 확인 → 적용)과 뒤에서 만드는 일.

클립에는 효과 하나(Fx kind="outfit", 늘 맨 앞)만 붙는다. 값은 고른 색과 고친 자리뿐이라 작고, 무거운 계산(소재 훑기·빼기 자리
따라가기)은 캐시에 두며 없어지면 같은 값으로 다시 만든다. 화면은 '색감만 맞추기'와 같은 길(fxr)로 소재 전체를 한 번 만든다.

효과의 값 p: {"v": 2, "src": 바꿀 옷 색, "dst": 기준 옷 색(curve: 밝기 순위마다의 색), "keep": 원본 색 남기기(0~1), "bright": 옷 밝기(0=원래, 1=기준만큼),
  "mult": 색 진하기(1=기준 그대로), "adds": 더 넣은 색들, "skips": 빼기 자리들, "ref": 기준 이름, "at": 기준 화면을 다시 띄울 자리,
  "bags": 따로 맞출 배낭들 [{"f": 프레임, "box": 네모(0~1), "m": 기준 배낭과 진하기가 같아지게 잰 배수}], "bagdst": 기준 배낭 색, "bag": 배낭 색 진하기(1=기준 그대로)} (중간본 52, 배낭이 있을 때만)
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

LIMIT = {"keep": (0.0, 1.0), "bright": (0.0, 1.0), "mult": (0.0, 1.5), "tone": (-25.0, 25.0), "bag": (0.0, 1.5)}      # 막대들의 범위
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


def bag_file(root, sig, p, b):
    """배낭 하나를 따라간 결과 (자리와 색). 진하기나 기준 색을 바꿔도 다시 따라가지 않는다."""
    from nfc import outfit
    return os.path.join(root, "grade", "ob-" + _key(sig, outfit.BAG_VER, p["src"], p.get("adds") or [], int(b["f"]), b["box"]) + ".pkl")


def follow(root, sig, p, b, get, plan, tick=None):
    """배낭 하나를 영상 내내 따라가 둔다 (있으면 그대로)."""
    from nfc import outfit
    f = bag_file(root, sig, p, b)
    if not os.path.exists(f):
        _save(f, outfit.Bag(plan, get(int(b["f"])), int(b["f"]), b["box"]).track(get, tick))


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


def say(g, dst):
    """기준 옷과 견주어 잰 것(outfit.gauge)을 쉬운 말로 → {"text", "near": 기준과 거의 같은지, 숫자들} 또는 None."""
    if not g:
        return None
    t = []
    if g["k"] > 1.12 or g["k"] < .89:
        t.append(f"기준보다 {g['k']:.1f}배 진함" if g["k"] > 1.12 else f"기준보다 연함 ({g['k']:.1f}배)")
    if abs(g["hue"]) >= 5:
        t.append(f"{aioutfit.tone_words(dst['hue'])[0][g['hue'] > 0]}으로 치우침 ({abs(g['hue']):.0f}도)")
    return dict(g, text=" · ".join(t) or "기준 옷과 거의 같은 색", near=not t)


def farther(a, b):
    """b가 a보다 기준 색에서 뚜렷이 멀어졌는지 (색상 3도·밝기 6% 안쪽의 흔들림은 봐준다)."""
    la, lb = abs(np.log(max(a["light"], .05))), abs(np.log(max(b["light"], .05)))
    return abs(b["hue"]) > abs(a["hue"]) + 3 or lb > la + .06


class Fn:
    """소재 하나의 옷 색 바꾸기: f(화면, 24fps 번호) → 화면."""

    def __init__(self, plan, p):
        self.plan, self.v = plan, vals_of(p)
        self.after = None            # 이 뒤에 걸리는 색감 맞춤들 (fx_chain이 넣는다)

    def __call__(self, frame, f):
        return self.plan.apply(frame, int(f), after=self.after, **self.v)


def vals_of(p):
    """효과 값에서 막대 값들. 중간본 43 것은 진하기만, 색 기울기(tone)는 중간본 49부터."""
    v = {k: float(min(b, max(a, p.get(k, 1.0 if k in ("mult", "bag") else 0.0)))) for k, (a, b) in LIMIT.items()}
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
    bs = [_load(bag_file(root, sig, p, b)) for b in p.get("bags") or ()]
    if any(b is None or getattr(b, "ver", 0) != outfit.BAG_VER for b in bs):
        return None
    pl = outfit.Plan(sc, p["src"], p["dst"], sk, p.get("adds") or (), bs)
    pl.bags = [x.bind(pl, p["bagdst"], b.get("m", 1.0)) for x, b in zip(bs, p.get("bags") or ())]
    return Fn(pl, p)


def ensure(root, sig, path, p, tick=None):
    """계산 파일(소재 훑기·빼기 자리 따라가기)을 만들어 둔다. tick(0~1): 진행·멈춤."""
    from nfc import outfit
    tick = tick or (lambda f: None)
    with _lock(sig):
        sf, kf = scan_file(root, sig), skip_file(root, sig, p)
        sc = _load(sf)
        need = p.get("skips") and not os.path.exists(kf)
        bags = [b for b in p.get("bags") or () if not os.path.exists(bag_file(root, sig, p, b))]
        if sc is not None and getattr(sc, "ver", 0) == outfit.VER and not need and not bags:
            return
        src = source(path)
        try:
            if sc is None or getattr(sc, "ver", 0) != outfit.VER:
                sc = outfit.scan(src.get, src.n, finder(), lambda f: tick(f * (.7 if need or bags else 1)))
                _save(sf, sc)
            if need:
                plan = outfit.Plan(sc, p["src"], p["dst"], (), p.get("adds") or ())
                out = []
                for s in p["skips"]:
                    k = outfit.Skip.at(plan, src.get(int(s["f"])), int(s["f"]), s["x"], s["y"], bool(s.get("cloth")))
                    if not k.face(sc):
                        k.track(src.get, sc, lambda: tick(.9))
                    out.append(k)
                _save(kf, out)
            if bags:
                plan = outfit.Plan(sc, p["src"], p["dst"], (), p.get("adds") or ())
                for j, b in enumerate(bags):
                    follow(root, sig, p, b, src.get, plan, lambda f: tick(.8 + .2 * (j + f) / len(bags)))      # noqa: B023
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


def _outline(img, w, off=None):
    """고른 옷을 노란 선과 옅은 노란색으로 보여 준다. off: 뺀 자리(배낭 등)는 회색 빗금으로."""
    k = VIEW_W / img.shape[1]
    if off is not None and off.any():
        img = img.copy()
        yy, xx = np.mgrid[:img.shape[0], :img.shape[1]]
        z = off > 0
        g = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        img[z] = np.where(((xx + yy) // max(1, int(6 / min(k, 1))) % 3 == 0)[..., None], np.clip(g * .6 + 70, 0, 255), g * .8).astype(np.uint8)[z]
        cv2.drawContours(img, cv2.findContours(z.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], -1, (200, 200, 200), max(1, int(2 / min(k, 1))), cv2.LINE_AA)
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
        self.log = []                # 고친 차례 (되돌리기)
        self.bags, self.kept = [], {}        # 따로 맞출 배낭들, 이 창에서 가른 것 (네모 → Bag)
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
        s = self.s = {"clips": clips, "ref": None, "dst": None, "src": None, "bag": None, "refname": "", "moved": set(),
                      "vals": {"keep": outfit.KEEP, "bright": outfit.BRIGHT, "mult": 1.0, "tone": 0.0, "bag": 1.0}}
        for k, x in zip(clips, old):
            if x:
                k.adds, k.skips, k.bags = list(x.p.get("adds") or ()), list(x.p.get("skips") or ()), [dict(b) for b in x.p.get("bags") or ()]
                s["bag"] = s["bag"] or x.p.get("bagdst")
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
            self._new_ref(s)
        k = r["clip"]
        with k.lock:
            r["img"] = k.frame(k.at(pos))
            r["at"] = {"path": k.path, "f": k.at(pos)}
            r["w"] = r["off"] = r["cut"] = None
        s["refname"] = r["name"] = k.name
        return {"img": _jpg(r["img"]), "name": k.name}

    def ref_file(self, path):
        s = self._need()
        img = _read_image(path)
        from nfc import outfit
        if s["ref"] and s["ref"].get("clip"):
            s["ref"]["clip"].close()
        s["refname"] = os.path.splitext(os.path.basename(path))[0]
        self._new_ref(s)
        s["ref"] = {"img": outfit._fit(img), "name": s["refname"], "at": {"path": path, "f": None}}
        return {"img": _jpg(s["ref"]["img"]), "name": s["refname"]}

    @staticmethod
    def _new_ref(s):
        """기준 화면을 바꾸면 전 화면의 배낭 색은 잊는다 (이미 맞춘 배낭이 있으면 새로 잴 때까지 둔다)."""
        if not any(k.bags for k in s["clips"]):
            s["bag"] = None

    # ── 옷 고르기 ──
    def pick_ref(self, x, y):
        """기준 옷 클릭: 배낭처럼 색이 다른 천은 스스로 빼고 잰다."""
        s = self._need()
        if not s["ref"]:
            raise ValueError("기준 화면을 먼저 고르세요")
        return self._measure({"xy": [round(float(x), 4), round(float(y), 4)], "outs": [], "auto": True})

    def ref_fix(self, tool, x=0.0, y=0.0):
        """기준 화면에서: 'skip' 여기는 빼기 · 'undo' 하나 되돌리기 · 'auto' 자동으로 빼기 켬·끔 · 'show' 지금 모습 다시."""
        s = self._need()
        g = s["ref"] and (s["ref"].get("cut") or (s["ref"].get("at") or {}).get("cut"))
        if not g:
            raise ValueError("기준 옷을 먼저 클릭하세요")
        g = {"xy": g["xy"], "outs": list(g["outs"]), "auto": g["auto"]}
        if tool == "skip":
            m = s["ref"].get("w")
            if m is not None:
                H, W = m.shape
                px, py, r = int(float(x) * W), int(float(y) * H), max(6, W // 90)
                if not (m[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1] > .5).any():
                    raise ValueError("노랗게 잡힌 옷 안에서 뺄 곳을 클릭하세요")
            g["outs"].append([round(float(x), 4), round(float(y), 4)])
        elif tool == "undo":
            g["outs"] = g["outs"][:-1]
        elif tool == "auto":
            g["auto"] = not g["auto"]
        return self._measure(g)

    def _measure(self, g):
        """기준 옷을 g(누른 곳·뺀 곳·자동 빼기)대로 재서 목표 색으로 삼는다."""
        from nfc import outfit
        s = self._need()
        img = s["ref"]["img"]
        with self._busy():
            sc = outfit.scan_still({0: img}, {0}, finder())
            c, m, off, found = outfit.garment(img, lambda q: outfit.Plan(sc, q, q).mask(img, 0), *g["xy"], g["outs"], g["auto"])
        s["ref"].update(w=m.astype(np.float32), off=off, cut=dict(g, found=bool(found)))
        s["ref"]["at"] = {**(s["ref"].get("at") or {}), "cut": {k: g[k] for k in ("xy", "outs", "auto")}}
        s["dst"] = c
        bag = outfit.bag_color(img, off)                              # 기준 화면에서 뺀 배낭의 색: 새 색 쪽 배낭을 따로 맞출 때 쓴다
        if bag:
            s["bag"] = bag
            for k in s["clips"]:                                      # 기준 배낭이 바뀌면 진하기도 다시 맞춘다
                for b in k.bags:
                    b.pop("m", None)
        s["refname"] = s["ref"]["name"]
        self._first(s)
        return {"color": self._color(c), "img": _jpg(_outline(img, m.astype(np.float32), off)), "plain": _jpg(img), "vals": s["vals"],
                "cut": {"outs": len(g["outs"]), "auto": g["auto"], "found": bool(found)}}

    def _ref_mask(self):
        """기준 화면의 옷 자리(없으면 다시 찾는다: 다시 고치기로 연 창)."""
        s = self._need()
        r = s["ref"]
        if r.get("w") is None:
            cut = (r.get("at") or {}).get("cut")
            if cut:
                from nfc import outfit
                sc = outfit.scan_still({0: r["img"]}, {0}, finder())
                _, m, r["off"], found = outfit.garment(r["img"], lambda q: outfit.Plan(sc, q, q).mask(r["img"], 0), *cut["xy"], cut["outs"], cut["auto"])
                r["w"], r["cut"] = m.astype(np.float32), dict(cut, found=bool(found))
            else:
                r["w"] = self._one(r["img"], s["dst"])
        return r["w"], r.get("off")

    def _bag_dst(self):
        """기준 배낭의 색 (없으면 기준 화면에서 뺀 자리를 다시 재 본다)."""
        s = self._need()
        if not s["bag"] and s["ref"] and s["ref"].get("img") is not None and (s["ref"].get("cut") or (s["ref"].get("at") or {}).get("cut")):
            from nfc import outfit
            s["bag"] = outfit.bag_color(s["ref"]["img"], self._ref_mask()[1])
        if not s["bag"]:
            raise ValueError("기준 배낭의 색을 모릅니다. '옷 다시 고르기'에서 배낭이 보이는 기준 화면을 쓰고, 배낭이 회색 빗금으로 빠지게 해 주세요 (안 빠지면 '여기는 빼기'로 배낭을 클릭)")
        return s["bag"]

    @staticmethod
    def _first(s):
        """막대의 처음 값: 기준 옷만 잰 색이 곧 목표라 원본 색은 남기지 않는다 (사용자가 옮긴 뒤로는 건드리지 않는다).
        중간본 50까지는 배낭이 섞여 초록으로 밀린 목표를 원래 갈색으로 눅이느라 35%를 남겼다."""
        if s["src"] and s["dst"] and "keep" not in s["moved"]:
            s["vals"]["keep"] = 0.0
        if s["src"] and s["dst"] and "mult" not in s["moved"]:
            s["fit"] = True                                   # 진하기는 첫 미리보기에서 재어 맞춘다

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
            q.adds, q.skips, q.bags = [], [], []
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
                plan.skips.append(outfit.Skip.at(outfit.Plan(sc, s["src"], s["dst"], (), k.adds), img, f, q["x"], q["y"], bool(q.get("cloth"))))
            else:                                                     # 다른 장면에서 뺀 자리: 얼굴에 붙은 것이면 여기서도 보여 준다
                m = self._carry(k, sc, q, f)
                if m is not None:
                    plan.skips.append(m)
        if k.bags:                                                    # 배낭: 영상 내내 따라간 것이 있으면 그것, 없으면 네모를 친 화면만
            got = []
            for b in k.bags:
                p = {"src": s["src"], "adds": k.adds}
                x = _load(bag_file(self.api._cache, k.sig, p, b))
                if x is None:
                    x = k.kept.get(self._bkey(s, k, b))
                if x is None:
                    x = k.kept[self._bkey(s, k, b)] = outfit.Bag(outfit.Plan(sc, s["src"], s["dst"], (), k.adds), k.frame(int(b["f"])), int(b["f"]), b["box"])
                got.append(x)
            skips, dst = plan.skips, self._bag_dst()
            plan = outfit.Plan(sc, s["src"], s["dst"], skips, k.adds, got)
            plan.bags = [x.bind(plan, dst, b.get("m", 1.0)) for x, b in zip(got, k.bags)]
        return plan

    @staticmethod
    def _bkey(s, k, b):
        return json.dumps([s["src"], k.adds, b["f"], b["box"]])

    def _fit_bag(self, pl, img, f, b, x):
        """배낭 하나의 진하기가 기준 배낭과 같아지게 (100%가 '기준만큼'이 되도록 배수를 정한다)."""
        z = x.region(f, img.shape[:2])
        if z is None:
            return
        w = x.mask(img, f) * z
        for _ in range(3):
            g = self._gauge(pl.apply(img, f, bright=self._need()["vals"]["bright"]), w, self._need()["bag"])
            if g is None or abs(g["k"] - 1) < .02:
                break
            x.m = round(float(np.clip(x.m / max(g["k"], .05), .3, 2.0)), 3)
        b["m"] = x.m

    @staticmethod
    def _gauge(*a):
        from nfc import outfit
        return outfit.gauge(*a)

    def follow(self, cid):
        """방금 네모를 친 배낭을 영상 내내 따라간다 (한 번 해 두면 적용할 때 다시 쓴다)."""
        from nfc import outfit
        s, k = self._picked(), self.clip(cid)
        todo = [b for b in k.bags if not os.path.exists(bag_file(self.api._cache, k.sig, {"src": s["src"], "adds": k.adds}, b))]
        if todo:
            def tick(_=0):
                if self.s is not s:
                    raise ValueError("창이 닫혔습니다")
            t0 = time.time()
            with self._busy(), _lock(k.sig):
                src = source(k.path)
                try:
                    with k.lock:
                        full = _load(scan_file(self.api._cache, k.sig))
                        sc = full if full is not None and getattr(full, "ver", 0) == outfit.VER else k.sample()
                    p = {"src": s["src"], "adds": k.adds}
                    for b in todo:
                        one = _with(sc, outfit.scan_still({int(b["f"]): outfit._fit(src.get(int(b["f"])))}, {int(b["f"])}, finder()).tracks) if sc is not full else sc
                        follow(self.api._cache, k.sig, p, b, src.get, outfit.Plan(one, s["src"], s["dst"], (), k.adds), tick)
                finally:
                    src.close()
            self.api._log.info("옷 색: 배낭 따라가기 %s %d개 %.1f초", k.name, len(todo), time.time() - t0)
            k.memo = (None, None, None)
        return {"n": len(todo)}

    def _carry(self, k, sc, q, f):
        from nfc import outfit
        try:
            g = int(q["f"])
            im = k.frame(g)
            one = outfit.scan_still({g: im}, {g}, finder())
            a = outfit.Skip.at(outfit.Plan(_with(sc, one.tracks), self.s["src"], self.s["dst"], (), k.adds), im, g, q["x"], q["y"], bool(q.get("cloth")))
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
        return self._mine(self._need(), k)

    @staticmethod
    def _mine(s, k):
        return {**s["vals"], **k.own}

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
        key = (f, json.dumps([s["src"], s["dst"], k.adds, k.skips, k.bags, s["bag"] if k.bags else 0]))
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
        s = self._picked()                                  # 그리는 사이 창이 닫혀도 되게 잡아 둔다
        k = self.clip(cid)
        from nfc import outfit
        t0 = time.time()
        with self._busy(), k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            for b, x in zip(k.bags, pl.bags):
                if "m" not in b and w is not None:
                    self._fit_bag(pl, img if f == int(b["f"]) else k.frame(int(b["f"])), int(b["f"]), b, x)
                    k.memo = (None, None, None)
            if k.memo[0] is None:
                img, pl, w = self._ready_plan(k, f)
            if s.get("fit") and w is not None:
                s["fit"] = False
                s["vals"]["mult"] = self._fit_mult(pl, img, f, w, self._mine(s, k), s["dst"])[0]["mult"]
            out = pl.apply(img, f, w=w, **self._mine(s, k))
            state, why = "ok", "준비됨"
            if not pl.found:
                state, why = "none", "이 클립에서 같은 옷을 찾지 못했습니다"
            elif pl.big < outfit.SMALL:
                state, why = "check", "인물이 아주 작아 색이 덜 바뀔 수 있습니다 — 확인 필요"
        self.api._log.debug("옷 색 미리보기 %s %d번 %.2f초", k.name, f, time.time() - t0)
        return {"a": _jpg(img), "b": _jpg(out), "state": state, "why": why, "fix": len(k.adds) + len(k.skips) + len(k.bags),
                "vals": s["vals"], "say": say(outfit.gauge(out, pl.cloth(w, f), s["dst"]), s["dst"]), "bags": len(k.bags), "bagsay": self._bag_say(pl, img, out, f)}

    def _bag_say(self, pl, img, out, f):
        """이 화면의 배낭을 기준 배낭과 견준 것 (여럿이면 가장 큰 것). 안 보이면 None."""
        best = None
        for x in pl.bags:
            z = x.region(f, img.shape[:2])
            if z is not None and (best is None or z.sum() > best[0]):
                best = (z.sum(), x, z)
        if best is None:
            return None
        g = say(self._gauge(out, best[1].mask(img, f) * best[2], best[1].dst), best[1].dst)
        return g and dict(g, text=g["text"].replace("기준 옷과", "기준 배낭과"))

    def four(self, cid, pos):
        """원본 색 남기기 네 칸 (같은 장면, 옷 밝기·진하기는 지금 막대 값)."""
        from nfc import outfit
        s = self._picked()                                  # 그리는 사이 창이 닫혀도 되게 잡아 둔다
        k = self.clip(cid)
        with self._busy(), k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            v = self._mine(s, k)
            outs = [(q, pl.apply(img, f, w=w, **dict(v, keep=q))) for q in aioutfit.KEEPS]
            return {"four": [{"keep": q, "img": _jpg(o, 640, 91), "say": say(outfit.gauge(o, pl.cloth(w, f), s["dst"]), s["dst"])} for q, o in outs]}

    def _fit_mult(self, pl, img, f, w, v, dst):
        """v에서 진하기만 기준과 같아지게 → (값, 잰 것, 화면). 잰 것이 없으면(옷이 너무 작음) 그대로."""
        from nfc import outfit
        v = dict(v)
        a, b = LIMIT["mult"]
        out, g = None, None
        for _ in range(3):
            out = pl.apply(img, f, w=w, **v)
            g = outfit.gauge(out, pl.cloth(w, f), dst)
            if g is None or abs(g["k"] - 1) < .02:
                break
            m = round(float(np.clip(v["mult"] / max(g["k"], .05), max(a, .2), b)), 2)
            if m == v["mult"]:
                break
            v["mult"] = m
        else:
            out = pl.apply(img, f, w=w, **v)
            g = outfit.gauge(out, pl.cloth(w, f), dst)
        return v, g, out

    def fix(self, cid, pos, tool, x=0.0, y=0.0, x1=0.0, y1=0.0):
        """미리보기에서: 'skip' 여기는 빼기 · 'add' 여기도 넣기 (클릭) · 'bag' 배낭 따로 맞추기 (네모로 감싸기) · 'undo' 하나 되돌리기."""
        from nfc import outfit
        k = self.clip(cid)
        with k.lock:
            f = k.at(pos)
            img = k.frame(f)
            if tool == "skip":
                k.skips.append({"f": f, "x": round(float(x), 4), "y": round(float(y), 4), "cloth": 1})
                k.log.append("skips")
            elif tool == "bag":
                box = [round(float(min(1, max(0, v))), 4) for v in (min(x, x1), min(y, y1), max(x, x1), max(y, y1))]
                if box[2] - box[0] < .02 or box[3] - box[1] < .03:
                    raise ValueError("배낭을 네모로 끌어서 감싸 주세요")
                self._bag_dst()
                b = {"f": f, "box": box}
                off = [q for q in k.skips if int(q["f"]) == f and box[0] < q["x"] < box[2] and box[1] < q["y"] < box[3]]      # 빼 두었던 배낭이면 빼기는 푼다
                k.skips = [q for q in k.skips if q not in off]
                k.bags.append(b)
                try:
                    self._plan(k, f, img)                             # 가려낼 수 없으면 여기서 알린다
                except ValueError:
                    k.bags.pop()
                    k.skips += off
                    raise
                k.log.append(["bags", off])
            elif tool == "add":
                c = outfit.pick(img, x, y)
                if c["ratio"] < outfit.MIN_RATIO * .5:
                    raise ValueError(f"{outfit.color_name(c)}에 가까운 자리라 넣을 수 없습니다")
                k.adds.append(self._plan(k, f, img).add_of(c, f))
            elif tool == "undo":
                e = k.log.pop() if k.log else None                    # 이 창에서 한 차례대로. 전에 적용해 둔 것은 그다음
                n = e[0] if isinstance(e, list) else e
                L = getattr(k, n) if n and getattr(k, n) else k.bags or k.adds or k.skips
                if L:
                    L.pop()
                if isinstance(e, list):
                    k.skips += e[1]
            if tool == "add":
                k.log.append("adds")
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
        """AI 추천: '원본 색 남기기'마다 진하기를 재어 맞춘 후보 넷을 만들고, 그중 기준과 가장 비슷한 것을 고르게 한다
        (표시만, 고르는 것은 사용자). 잰 값으로 가장 가까운 것도 함께 알려 준다."""
        from . import aiapi
        s = self._picked()
        self._need_ai()
        if not s["ref"] or s["ref"].get("img") is None:
            raise ValueError("기준 화면을 다시 열 수 없어 견줄 수 없습니다. '옷 다시 고르기'에서 기준 화면을 다시 넣어 주세요")
        k = self.clip(cid)
        _, off = self._ref_mask()
        with k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            if w is None:
                raise ValueError("이 클립에서 같은 옷을 찾지 못해 견줄 것이 없습니다")
            v0, cs = self.vals(k), []
            for q in aioutfit.KEEPS:
                v, g, out = self._fit_mult(pl, img, f, w, dict(v0, keep=q), s["dst"])
                cs.append({"vals": v, "g": g, "out": out})
        rs, got = self._ask("옷 색 추천", aioutfit.pick_parts(aioutfit.veil(s["ref"]["img"], off), cs, s["dst"]["hue"]), aioutfit.PICK_SYS, aioutfit.PICK_SCHEMA), []
        for r in rs:
            try:
                got.append(dict(aioutfit.read_pick(r["text"]), who=aiapi.PROVIDERS[r["who"]]["name"]))
            except aiapi.AIError:
                self.api._log.warning("옷 색 추천: 답을 읽지 못함 (%s)", r["who"])
        if not got:
            raise ValueError("AI의 답을 읽지 못했습니다")
        ds = [c["g"]["d"] if c["g"] else 99.0 for c in cs]
        near = int(np.argmin(ds)) if min(ds) < 99 else None
        self.api._log.info("옷 색 추천 %s: %s · 잰 값 %s", k.name, [(g["who"], aioutfit.KEEPS[g["i"]], g["sure"], g["tips"]) for g in got],
                           [(c["vals"]["keep"], c["vals"]["mult"], c["g"]) for c in cs])
        return {"picks": got, "near": near, "cands": [{"vals": c["vals"], "img": _jpg(c["out"], 640, 91), "say": say(c["g"], s["dst"])} for c in cs],
                "usd": round(sum(r.get("usd") or 0 for r in rs), 4), "skip": rs[0].get("skip") or []}

    def ai_tune(self, cid, pos):
        """AI 자동 미세 조정: 먼저 진하기를 재어 맞추고, 색 기울기·밝기를 조금씩 바꾼 모습을 기준과 견주게 해서 최대 두 번 다가간다.
        걸음마다 다시 재어 기준 색에서 멀어지면 그 걸음은 버린다. 막대 값은 바꾸지 않는다 — 고르는 것은 사용자다."""
        from . import aiapi
        s = self._picked()
        self._need_ai()
        if not s["ref"] or s["ref"].get("img") is None:
            raise ValueError("기준 화면을 다시 열 수 없어 견줄 수 없습니다. '옷 다시 고르기'에서 기준 화면을 다시 넣어 주세요")
        k = self.clip(cid)
        self._ref_mask()
        with k.lock:
            f = k.at(pos)
            img, pl, w = self._ready_plan(k, f)
            if w is None:
                raise ValueError("이 클립에서 같은 옷을 찾지 못해 맞출 것이 없습니다")
            v = self.vals(k)
        from nfc import outfit
        draw = lambda q: pl.apply(img, f, w=w, **q)                                   # noqa: E731
        first = draw(v)
        g = outfit.gauge(first, pl.cloth(w, f), s["dst"])
        steps, usd, skip, step = [{"vals": v, "img": _jpg(first), "say": "", "gauge": say(g, s["dst"])}], 0.0, [], {n: 1.0 for n in aioutfit.AXES}
        v2, g2, out = self._fit_mult(pl, img, f, w, v, s["dst"])
        if g and g2 and abs(g["k"] - 1) >= .08 and abs(g2["k"] - 1) < abs(g["k"] - 1):
            v, g = v2, g2
            steps.append({"vals": v, "img": _jpg(out), "say": "색 진하기를 재어 맞춤", "why": "", "gauge": say(g, s["dst"])})
        last, stop = {}, ""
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
                if turn or len(steps) > 1:
                    break
                raise ValueError("AI의 답을 읽지 못했습니다")
            new, moved = aioutfit.move(v, rows, got, step, last, s["dst"]["hue"])
            self.api._log.info("옷 색 미세 조정 %s %d번째: %s → %s", k.name, turn + 1, got, new)
            if not moved:
                break
            new, gn, out = self._fit_mult(pl, img, f, w, new, s["dst"])
            if g and gn and farther(g, gn):
                stop = "AI가 고른 다음 걸음은 재어 보니 기준 색에서 멀어져 넣지 않았습니다"
                self.api._log.info("옷 색 미세 조정 %s: 멀어져 멈춤 %s → %s", k.name, g, gn)
                break
            v, g = new, gn
            steps.append({"vals": v, "img": _jpg(out), "say": moved, "why": got[0]["why"], "gauge": say(g, s["dst"])})
        return {"steps": steps, "usd": round(usd, 4), "skip": skip, "stop": stop}

    def ai_check(self, cid, pos, many=False):
        """AI 검사: 잘못 칠해진 곳을 찾아 미리 고친 모습까지 (받아들이기 전에는 아무것도 바꾸지 않는다).
        many: 클립의 처음·가운데·끝을 한 번에. 장면마다 기준과의 색 차이도 재서 돌려준다."""
        from nfc import outfit
        from . import aiapi
        s = self._picked()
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
                kept = None
                bag = pl.bagged(f, w.shape)
                if pl.skips or bag is not None:                       # 사용자가 일부러 뺀 자리·따로 맞춘 배낭: AI에게 알려 잘못 짚지 않게
                    kept = (outfit.Plan(pl.sc, pl.src, pl.dst, (), pl.adds).mask(img, f) > .5) & (w < .3)
                    kept = (kept if bag is None else kept | (bag > .5)).astype(np.uint8)
                    kept = cv2.dilate(kept, np.ones((15, 15), np.uint8)).astype(np.float32)      # 가장자리 몇 화소도 뺀 자리로
                shots.append((p, n, f, img, pl, w, pl.apply(img, f, w=w, **self._mine(s, k)), kept))
        rs, raw = self._ask("옷 색 검사", aioutfit.check_parts([(q[3], q[6], q[5], q[7]) for q in shots]), aioutfit.CHECK_SYS, aioutfit.CHECK_SCHEMA), []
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
        with self._busy(), k.lock:
            v = self._mine(s, k)
            for m in raw:
                if m["frame"] >= len(shots):
                    drop += 1
                    continue
                p, label, f, img, pl, w, out, kept = shots[m["frame"]]
                q = aioutfit.spot(pl, img, f, w, m, kept)
                if q is None or (kept is not None and kept[int(q[1] * w.shape[0]), int(q[0] * w.shape[1])] > .5):      # 따로 맞춘 배낭을 짚은 것도 버린다
                    drop += 1
                    continue
                same = next((i for i in items if i["pos"] == p and i["tool"] == ("skip" if m["kind"] == "spill" else "add") and np.hypot(i["x"] - q[0], i["y"] - q[1]) < .07), None)
                if same:                                             # 두 AI가 같은 곳을 짚음
                    same["who"] = "Claude·ChatGPT" if same["who"] != m["who"] else same["who"]
                    continue
                tool = "skip" if m["kind"] == "spill" else "add"
                P = outfit.Plan(pl.sc, pl.src, pl.dst, pl.skips, pl.adds, pl.bags)
                if tool == "skip":
                    P.skips = P.skips + [outfit.Skip.at(pl, img, f, *q)]
                else:
                    P.adds = P.adds + [pl.add_of(outfit.pick(img, *q), f)]
                w2 = P.mask(img, f)
                fixed = P.apply(img, f, w=w2, **v)
                diff = cv2.absdiff(fixed, out).max(2) > 9
                if kept is not None:                                  # 뺀 자리가 있으면 짚은 곳 둘레가 정말 바뀌는지만 본다
                    yy, xx = np.mgrid[:diff.shape[0], :diff.shape[1]]
                    diff &= (np.hypot(xx - q[0] * diff.shape[1], yy - q[1] * diff.shape[0]) < .08 * diff.shape[1]) & (kept < .5)
                if int(diff.sum()) < 150:      # 고쳐도 눈에 띄게 달라지지 않으면 보여 주지 않는다
                    drop += 1
                    continue
                H, W = w.shape
                bx = int(W * .17)
                x0, y0 = int(np.clip(q[0] * W - bx, 0, W - 2 * bx)), int(np.clip(q[1] * H - bx * 9 // 16, 0, max(0, H - bx * 9 // 8)))
                S = (slice(y0, y0 + bx * 9 // 8), slice(x0, x0 + 2 * bx))
                items.append({"tool": tool, "pos": p, "label": label, "x": round(q[0], 4), "y": round(q[1], 4), "where": m["where"], "who": m["who"], "sure": m["sure"],
                              "a": _jpg(out[S], 480), "b": _jpg(fixed[S], 480)})
        self.api._log.info("옷 색 검사 %s: AI가 짚은 곳 %d · 고칠 수 있는 곳 %d · 버림 %d", k.name, len(raw), len(items), drop)
        return {"color": self._colors(shots, s["dst"]) if many else None, "items": items[:8 if many else 5], "raw": len(raw), "scenes": len(shots), "usd": round(sum(r.get("usd") or 0 for r in rs), 4), "skip": rs[0].get("skip") or []}

    @staticmethod
    def _colors(shots, dst):
        """장면들의 옷 색을 기준과, 또 서로 견준다 → {"rows": [{"label", "say"}], "text"}."""
        from nfc import outfit
        gs = [(q[1], outfit.gauge(q[6], q[4].cloth(q[5], q[2]), dst)) for q in shots]
        ok = [g for _, g in gs if g]
        text = ""
        if len(ok) > 1:
            dh, k = max(g["hue"] for g in ok) - min(g["hue"] for g in ok), max(g["k"] for g in ok) / max(.05, min(g["k"] for g in ok))
            text = (f"장면끼리 옷 색이 고릅니다 (색상 차이 {dh:.0f}도)" if dh < 6 and k < 1.15 else
                    f"장면끼리 옷 색이 조금 다릅니다 (색상 차이 {dh:.0f}도 · 진하기 {k:.1f}배)")
        return {"rows": [{"label": n, "say": say(g, dst)} for n, g in gs], "text": text}

    # ── 적용 ──
    def apply(self, skip_ids=()):
        s = self._picked()
        at = (s["ref"] or {}).get("at")
        of = lambda k: {n: v for n, v in self.vals(k).items() if (n != "tone" or v) and (n != "bag" or k.bags)}      # noqa: E731  (안 쓴 값은 적지 않아 예전 화면을 그대로 쓴다)
        sets = {k.id: {"v": 2, "src": dict(s["src"]), "dst": dict(s["dst"]), **of(k), "adds": list(k.adds), "skips": list(k.skips),
                       "ref": s["refname"],
                       **({"bags": [dict(b) for b in k.bags], "bagdst": dict(s["bag"])} if k.bags else {}), **({"at": dict(at)} if at else {})} for k in s["clips"] if k.id not in set(skip_ids)}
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

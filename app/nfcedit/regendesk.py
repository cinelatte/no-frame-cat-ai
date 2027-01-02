"""연결 컷 생성 일감 (중간본 53~56): 다시 만들 컷(또는 두 컷 사이)의 첨부 파일을 꺼내 폴더에 모으고, 프롬프트를 쓰고, 새로 만든 영상이 앞 컷과 맞는지 재고, 타임라인에 넣는다.

- 생성은 takedesk.py가 Higgsfield CLI로 맡기거나(55), 사용자가 웹에서 직접 한다. '완료'를 누를 때만 타임라인을 바꾼다 (되돌리기 한 번).
- 첨부는 색을 맞추기 전 원본 화면이다 (생성 모델이 본 그 화면이어야 이어진다). 색은 새 영상을 넣은 뒤 컷 연결이 맞춘다.
- 컷마다 자료 폴더 orders/<열쇠>.json 에 기억하고, '완료'한 프롬프트는 orders/good.jsonl 한 줄씩 (내 PC에만. 파일 이름은 적지 않는다). 53의 log.jsonl은 더 쓰지 않는다.
- 넣은 영상의 Media.origin에 {"order": 열쇠, "kind", "root"}를 남겨, 다시 만들 때 쓰던 내용을 이어받고 같은 자리에서 갈아 끼운다.
- 쓰기 전에 만들 자리를 점검한다 (56, regenscan): 대사가 잘리는지·이미 이어진 컷인지는 여기서 재고, 두 화면의 다른 점은 AI가 견준다. 고른 해결 방법은 프롬프트에 들어가고, 다 쓴 글은 AI가 한 번 더 읽는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import replace

import cv2
import numpy as np

from nfcore import ops
from nfcore.model import Clip, new_id
from nfcore.time import TPS

from . import aiapi, dictfind, gencheck, media, prep, hfcli, hffind, hfmcp, promptkit, recycle, regen, regenmine, regenplan, regenrefs, regenscan, regenwhy, seamfit, seamkind

LABEL = "연결 컷 프롬프트"
FPS = 24
PREV_MAX = 10.0          # 이어 만들 원본으로 넣는 앞 컷의 길이 (초). 넘으면 끝에서 이만큼
SEND_MAX = 9             # 더 넣은 첨부에서 AI에 보내는 화면 수
SHOW = 2.0               # 이어 볼 때 앞뒤 컷에서 보여 주는 길이 (초)
KEEP_MIN = 1.0           # 연결 컷 자리를 내느라 자를 때 컷마다 남길 길이 (초)
SAVE = ("model", "sec", "res", "sound", "before", "after", "prompt", "action", "adds", "off", "room", "text", "how", "about", "ask", "answers", "qa", "back", "drafts", "folder", "room_by", "scan", "skip", "made", "review", "study", "used", "fresh", "must", "softer", "denied", "calm", "why", "found", "noframe", "form", "mend", "part")
FIT_W = 640
FIT_OK = (.008, .006)    # 맞음: 크기 ±0.8%, 위치 0.6%(화면 너비)
PART_MIN = .5               # 원본보다 이만큼(초) 넘게 짧으면 자른 조각으로 본다 (컷 연결이 몇 장 덜어 낸 것은 아님)
FIT_SEARCH = 1.5         # 튀면 앞에서 이만큼 안에서 맞는 자리를 찾는다 (초)
BACK = ("text", "how", "about", "ask", "answers", "qa", "made", "review", "used", "fresh", "softer", "calm", "mend", "form")            # '이전 글로' 돌아갈 때 함께 돌아가는 것
_LIST = "첨부 목록.txt"
_PROMPT = "프롬프트.txt"
DONE = "연결 컷 넣기"       # 되돌리기 목록의 이름 (되돌리면 성공 기록도 뺀다)
EXTS = {"image": (".png", ".jpg", ".jpeg", ".webp"), "video": (".mp4", ".mov"), "audio": (".mp3", ".wav", ".m4a")}


def _run(cmd):
    r = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-y", *cmd], capture_output=True, **prep.NOWIN)
    if r.returncode:
        raise ValueError("화면을 꺼내지 못했습니다")
    return r.stdout


def still(path, size, t, w=0):
    """t초에 보이는 화면 한 장 (BGR). w: 줄일 너비, 0이면 원본 크기."""
    w = w or size[0]
    h = max(2, int(round(size[1] * w / size[0])))
    for back in (.5, 1.5, 4):                             # 맨 끝 화면은 조금 앞에서 읽어야 잡히는 영상이 있다
        raw = _run(["-ss", f"{max(0.0, t - back / FPS):.5f}", "-i", path, "-an", "-vf", f"scale={w}:{h}:flags=area", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"])
        if len(raw) == w * h * 3:
            return np.frombuffer(raw, np.uint8).reshape(h, w, 3)
    raise ValueError("화면을 꺼내지 못했습니다")


def frames(path, a, dur, w=FIT_W, size=None):
    """a초부터 dur초를 초당 24장, 너비 w로."""
    h = int(round(size[1] * w / size[0])) // 2 * 2
    raw = _run(["-ss", f"{max(0.0, a):.5f}", "-t", f"{dur:.4f}", "-i", path, "-an", "-vf", f"fps={FPS},scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"])
    n = len(raw) // (w * h * 3)
    return np.frombuffer(raw[:n * w * h * 3], np.uint8).reshape(n, h, w, 3)


def last_of(path, size, w=FIT_W):
    """영상의 실제 마지막 화면."""
    h = int(round(size[1] * w / size[0])) // 2 * 2
    raw = _run(["-sseof", "-1", "-i", path, "-an", "-vf", f"scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"])
    n = len(raw) // (w * h * 3)
    if not n:
        raise ValueError("화면을 읽지 못했습니다")
    return np.frombuffer(raw[(n - 1) * w * h * 3:n * w * h * 3], np.uint8).reshape(h, w, 3)


# ── 두 화면의 크기·위치 차이 ───────────────────────────────────
_sift = None


def match(a, b):
    """화면 b가 a보다 얼마나 크고 어디로 밀렸는지 → {"s", "dx", "dy"(너비 대비, 화면 가운데 기준), "n"} 또는 None(견줄 수 없음)."""
    global _sift
    if _sift is None:
        _sift = cv2.SIFT_create(2500, contrastThreshold=.02)
    g = [cv2.cvtColor(x, cv2.COLOR_BGR2GRAY) for x in (a, b)]
    g = [cv2.createCLAHE(2.0, (8, 8)).apply(x) for x in g]                     # 어두운 밤 장면에서도 점을 찾게
    (ka, da), (kb, db) = (_sift.detectAndCompute(x, None) for x in g)
    if da is None or db is None or len(ka) < 12 or len(kb) < 12:
        return None
    q = [p[0] for p in cv2.BFMatcher().knnMatch(da, db, k=2) if len(p) == 2 and p[0].distance < .75 * p[1].distance]
    if len(q) < 12:
        return None
    pa, pb = np.float32([ka[m.queryIdx].pt for m in q]), np.float32([kb[m.trainIdx].pt for m in q])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=2.0, maxIters=4000, confidence=.995)
    n = int(inl.sum()) if inl is not None else 0
    if M is None or n < 12 or n < .25 * len(q):
        return None
    h, w = a.shape[:2]
    s, c = float(np.hypot(M[0, 0], M[0, 1])), M @ np.array([w / 2, h / 2, 1.0]) - np.array([w / 2, h / 2])
    if not .5 < s < 2:
        return None
    return {"s": s, "dx": float(c[0] / w), "dy": float(c[1] / w), "n": n}


def off_by(m):
    """어긋난 정도 (1 이하면 맞음)."""
    return max(abs(m["s"] - 1) / FIT_OK[0], float(np.hypot(m["dx"], m["dy"])) / FIT_OK[1])


def say_off(m):
    s, (dx, dy) = (m["s"] - 1) * 100, (m["dx"] * 100, m["dy"] * 100)
    out = [f"{abs(s):.1f}% {'크게' if s > 0 else '작게'}"] if abs(s) >= .3 else []
    if np.hypot(dx, dy) >= .3:
        out.append(f"{'오른쪽' if dx > 0 else '왼쪽'}{' 아래로' if dy > .3 else ' 위로' if dy < -.3 else '으로'} {np.hypot(dx, dy):.1f}%" if abs(dx) >= .3 else f"{'아래' if dy > 0 else '위'}로 {abs(dy):.1f}%")
    return ", ".join(out) or "거의 같음"


def fit(a, bs):
    """앞 컷의 마지막 화면 a와 새 영상의 처음 화면들 bs → 첫 화면이 맞는지, 튀면 몇 장을 자르면 맞는지."""
    m = match(a, bs[0])
    if not m:
        k = seamfit._diff(seamfit._small(a)[0], seamfit._small(bs[0])[0])
        return {"st": "same" if k < 3 else "unknown", "off": None, "say": "거의 같음" if k < 3 else "", "cut": None}
    v = off_by(m)
    can = v > 1 and seamfit.estimate(a, bs[0])                  # 컷 연결의 '크기·위치 고정'으로 맞출 수 있는 어긋남인지
    out = {"st": "same" if v <= 1 else "fix" if can else "jump", "s": round(m["s"], 4), "dx": round(m["dx"], 4), "dy": round(m["dy"], 4), "off": round(v, 2), "say": say_off(m), "cut": None}
    if out["st"] == "jump":
        best = (v, 0)
        for i in range(1, len(bs)):
            q = match(a, bs[i])
            if q and off_by(q) < best[0]:
                best = (off_by(q), i)
        if best[1] and best[0] <= 1:
            out["cut"] = best[1]
    return out


def fit_end(ends, b):
    """새 영상의 끝 화면들 ends(마지막 장부터 거꾸로)와 뒤 컷의 첫 화면 b → 마지막 화면이 맞는지, 어긋나면 끝을 몇 장 자르면 맞는지 (중간본 57)."""
    out = fit(ends[0], [b])
    if out["st"] in ("jump", "fix") and out["off"] is not None:
        got = []
        for i in range(1, len(ends)):
            q = match(ends[i], b)
            if q:
                got.append((off_by(q), i))
        top = min(got, default=(9, 0))
        if top[0] <= min(1, .7 * out["off"]):
            out["cut"] = min(i for v, i in got if v <= top[0] + .1)              # 거의 같게 맞으면 덜 자르는 쪽
            out["cut_off"] = round(top[0], 2)
    return out


def clean(name):
    """폴더 이름에 쓸 수 있는 글자만."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w .\-]", " ", name)).strip(" .")[:60] or "컷"


def ours(d):
    """이 폴더에서 NFC가 만든 파일 이름들 (첨부 목록에 적힌 것 + 프롬프트 + 목록). 사용자가 직접 넣은 파일은 들지 않는다."""
    try:
        with open(os.path.join(d, _LIST), encoding="utf-8-sig") as f:
            got = re.findall(r"^@\S+ \d+\s+←\s+(.+?)\s*$", f.read(), re.M)
    except OSError:
        return []
    return [x for x in dict.fromkeys(got + [_PROMPT, _LIST]) if x == os.path.basename(x) and os.path.isfile(os.path.join(d, x))]


_talk = {}
_same = {}                # 맞닿은 화면이 같은지 (영상·자리마다 한 번만 잰다)


def talk(path, a, b):
    """a~b초에 말소리처럼 두드러진 소리가 있는지. 잔잔한 배경 소리(컷 전체의 조용한 쪽)보다 뚜렷이 큰 소리가 0.25초 넘게."""
    k = (path, round(a, 2), round(b, 2))
    if k not in _talk:
        try:
            x = np.frombuffer(_run(["-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-t", "60", "-f", "s16le", "-"]), np.int16).astype(np.float32) / 32768
            w = 400
            x = x[:len(x) // w * w].reshape(-1, w)
            db = 20 * np.log10(np.sqrt((x ** 2).mean(1)) + 1e-6)
            q = db[int(a * 20):int(np.ceil(b * 20))]
            _talk[k] = bool(len(q) and (q > max(float(np.percentile(db, 20)) + 10, -42)).sum() >= 5)
        except (ValueError, IndexError):
            _talk[k] = False
    return _talk[k]


def _of(text):
    return hashlib.sha1(text.strip().encode()).hexdigest()[:12]


def _jpg(f, edge, q=86):
    raw = aiapi.make_image(f, edge, q)[0]
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode()


class OrderDesk:
    def __init__(self, api):
        self.api = api
        self.o = None                # 지금 열린 것 (regen의 o + 저장하지 않는 것들)
        self.past, self.next_ = [], []                              # '완료' 기록의 앞뒤 (되돌리기·다시 하기)
        self._lock = threading.RLock()
        self.seeking, self.stop, self._goods = "", False, None
        self.link = hfmcp.Link(getattr(api, "_log", None))

    # ── 열기 ──
    def _dir(self):
        return os.path.join(self.api._data, "orders")

    def _touch(self, tl, by, c):
        """같은 트랙에서 바로 맞닿은 앞·뒤 영상 컷."""
        for tr in tl.tracks:
            ids = [x.id for x in tr.clips]
            if c.id in ids:
                i, f = ids.index(c.id), tl.frame
                ok = lambda x: x.kind == "media" and by.get(x.media) and by[x.media].kind == "video" and by[x.media].size      # noqa: E731
                p = tr.clips[i - 1] if i and abs(tr.clips[i - 1].end - c.start) < f and ok(tr.clips[i - 1]) else None
                n = tr.clips[i + 1] if i + 1 < len(tr.clips) and abs(tr.clips[i + 1].start - c.end) < f and ok(tr.clips[i + 1]) else None
                return p, n
        return None, None

    def _bare(self, tl, cid):
        """이 클립 양쪽의 컷 연결 처리를 걷어 낸 타임라인 (앞뒤 컷에서 잘린 것이 되돌아온다, 중간본 57)."""
        for s in [x for x in tl.seams if x.kind == "nfc" and cid in (x.left, x.right) and x.p.get("orig")]:
            try:
                tl = ops.clear_nfc_seam(tl, s.left, s.right, s.p["orig"][1], s.p["orig"][2], media_dur=self.api._ed.media_dur())
            except (ops.EditError, KeyError) as e:
                self.api._log.warning("컷 연결을 걷어 내지 못함 %s: %s", s.id, e)
        return tl

    def _twin(self, old, path, dur, size, take=None):
        """새 영상이 지금 넣어 둔 초안을 그대로 고화질로 만든 것인지 (화면이 처음부터 끝까지 같음)."""
        if abs(old.dur / TPS - dur) > 2.5 / FPS or os.path.abspath(path) == old.path:
            return False
        try:
            r = self.api._takes.row(take) if take else {}
            if r.get("from") and os.path.abspath(self.api._takes.row(r["from"])["path"]) == old.path:
                return True
        except (KeyError, ValueError, TypeError):
            pass
        k = (old.sig, path, os.path.getmtime(path))
        if k not in _same:
            try:
                got = True
                for t in (.15, .5, .85):
                    a, b = still(old.path, tuple(old.size), old.dur / TPS * t, FIT_W), still(path, tuple(size), old.dur / TPS * t, FIT_W)
                    b = cv2.resize(b, a.shape[1::-1], interpolation=cv2.INTER_AREA) if a.shape != b.shape else b
                    q = match(a, b)
                    got &= bool(q and off_by(q) <= .6 and seamfit._diff(seamfit._small(a)[0], seamfit._small(b)[0]) < 5)
                _same[k] = got
            except (ValueError, cv2.error):
                _same[k] = False
        return _same[k]

    def _part(self, now, m, origin):
        """원본의 일부만 쓰는 조각이면 {"a", "b", "of"} — 원래 프롬프트가 말하는 영상에서의 자리(초). 조각을 다시 만든 영상이면 그때의 자리를 이어받는다 (중간본 61-2)."""
        was = self._load(origin["order"]).get("part") if origin.get("order") else None
        if was:
            a = was["a"] + now["a"]
            return {"a": a, "b": min(was["of"], a + now["b"] - now["a"]), "of": was["of"], "made": True}
        of = m.dur / TPS
        return {"a": now["a"], "b": now["b"], "of": of} if of - (now["b"] - now["a"]) > PART_MIN else None

    def _side(self, c, by):
        m = by[c.media]
        return {"id": c.id, "path": m.path, "size": tuple(m.size), "sig": m.sig, "name": os.path.splitext(os.path.basename(m.path))[0], "a": c.src_in / TPS, "b": (c.src_in + c.dur) / TPS,
                "prompt": m.prompt, "sound": bool(m.audio)}

    def _joint(self, tl, by, a, b):
        """두 컷이 이어지는 화면인지 (컷 연결의 가벼운 판단을 그대로 쓴다)."""
        try:
            k = self.api._seams.kind_at(tl, by, a, b) or seamkind.survey(media.tools()[0], by[a.media].path, (a.src_in + a.dur) / TPS, by[b.media].path, b.src_in / TPS)
            return "cont" if k.get("kind") == "cont" else "shot"
        except Exception:      # noqa: BLE001
            self.api._log.warning("연결 컷: 이어지는 컷인지 판단하지 못함")
            return "shot"

    def open(self, kind, ids):
        """kind: redo — ids [클립] · link — ids [앞 클립, 뒤 클립]."""
        p = self.api._ed.project
        tl, by = p.timeline, p.media_by_id()
        cs, mid = [], None
        if kind == "redo":                                          # 연결 컷으로 넣은 컷이면 그때의 두 컷 사이로 다시 연다
            got = self._mid(tl, by, ids[0])
            if got:
                kind, ids, mid = "link", got[:2], got[2]
                tl = self._bare(tl, mid)                            # 앞뒤 컷은 컷 연결이 잘라 내기 전 자리로 (다시 만들 때 견줄 화면이 처음과 같게)
        for i in ids:
            hit = tl.find(i)
            c = hit[1] if hit else None
            if not c or not c.media or by[c.media].kind != "video" or not by[c.media].size:
                raise ValueError("영상 클립을 고르세요")
            cs.append(c)
        if kind == "redo":
            c = cs[0]
            prev, nxt = self._touch(tl, by, c)
            before = self._joint(tl, by, prev, c) if prev else "none"
            after = self._joint(tl, by, c, nxt) if nxt else "none"
            now = self._side(c, by)
        else:
            if len(cs) != 2:
                raise ValueError("이어 붙은 두 컷을 고르세요")
            prev, nxt, now, before, after = cs[0], cs[1], None, "cont", "cont"
            if not mid and self._touch(tl, by, prev)[1] is not nxt:
                raise ValueError("서로 맞닿아 있는 두 컷 사이에만 연결 컷을 만들 수 있습니다")
        P, N = (self._side(x, by) if x else None for x in (prev, nxt))
        size = (now or P)["size"]
        g = np.gcd(*size)
        ratio = f"{size[0] // g}:{size[1] // g}"
        near = [("16:9", 16 / 9), ("9:16", 9 / 16), ("21:9", 21 / 9), ("4:3", 4 / 3), ("3:4", 3 / 4), ("1:1", 1.0)]
        ratio = min(near, key=lambda r: abs(np.log(r[1] / (size[0] / size[1]))))[0] if ratio not in dict(near) else ratio
        sigs = [now["sig"], f"{now['a']:.2f}", f"{now['b']:.2f}"] if now else [P["sig"], N["sig"]]
        key = hashlib.sha1("|".join([kind, *sigs]).encode()).hexdigest()[:16]
        origin = by[cs[0].media].origin if now else {}
        need = now["b"] - now["a"] if now else None
        o = {"kind": kind, "key": key, "ratio": ratio, "need": need, "now": now, "prev": P, "next": N, "auto": [before, after], "before": before, "after": after,
             "model": "seedance", "res": "480p", "sound": True, "prompt": (now or P)["prompt"] or "", "action": "", "adds": [], "off": [], "room": "keep", "mid": mid, "root": origin.get("root") or key,
             "text": "", "how": "", "about": "", "ask": [], "answers": [], "qa": [], "back": "", "drafts": [], "cuts": 0, "new": None, "pick": "", "looks": {}, "folder": "",
             "room_by": "", "scan": None, "skip": [], "made": None, "review": None, "fixes": [], "talk": "", "study": None, "used": [], "fresh": [], "must": "", "softer": False, "denied": "", "calm": [], "why": {}, "found": None, "noframe": [], "form": "", "mend": None, "part": None}
        o["sec"] = regen.ask_sec("seedance", need or 4)
        o["defects"] = self._defects(ids[0]) if now else []
        d = self._load(key)
        if not d and origin.get("order"):                           # 다시 만들어 넣은 컷: 그 컷을 만들 때 쓴 내용을 이어받는다 (길이·이음은 지금 자리대로)
            d = {k: v for k, v in self._load(origin["order"]).items() if k not in ("sec", "before", "after", "off", "folder", "room", "room_by", "scan", "skip", "made", "review")}
        o.update({k: d[k] for k in SAVE if k in d})
        o["part"] = self._part(now, by[cs[0].media], origin) if now else None
        o["adds"] = [a for a in o["adds"] if a.get("type") in regen.ADD and (a["type"] == "orig" or (os.path.exists(a.get("path", "")) and not a.get("off")))]
        for i, a in enumerate(o["adds"]):
            a.setdefault("uid", f"a{i}{_of(a['path'])[:6]}")
            a.setdefault("tag", a.get("who") or os.path.splitext(a.get("name", ""))[0])
            if a["type"] == "orig" and a["path"] and not os.path.exists(a["path"]):      # 옮겨졌거나 지워진 파일: 자리는 남긴다
                a.update(path="", name="")
        o["found"] = o["found"] if (o["found"] or {}).get("st") == "hit" else None
        o["answers"] = (list(o["answers"]) + [""] * len(o["ask"]))[:len(o["ask"])]
        if not P:
            o["before"] = "none"
        if not N:
            o["after"] = "none"
        for d in o["defects"]:
            d["on"] = d["id"] not in o["off"]
        if now:
            try:
                o["cuts"] = len(gencheck.cuts_of(self._small(now)))
            except ValueError:
                pass
        if not o["room_by"] and not o["text"].strip() and self._lost(o):       # 말하는 도중에 잘리는 자리면 처음부터 끼워 넣는 쪽으로
            o["room"], o["room_by"] = "add", "auto"
        if o["text"].strip() and not o["made"]:                     # 55까지 쓴 글: 지금 설정에서 쓴 것으로 보고, 이 뒤로 바뀌면 알린다
            o["made"] = self._basis(o)
        with self._lock:
            self.o = o
        self.api._dict.ready()                                      # 사전을 뒤에서 미리 읽어 둔다
        if not o["prompt"].strip() and not o["text"].strip():
            self.seek()
        elif o["kind"] == "redo" and o["prompt"].strip() and not any(a["type"] == "orig" for a in o["adds"]) and not o["text"].strip():      # 60-1까지 찾아 둔 프롬프트: 레퍼런스 자리를 만든다
            self._slots(o)
            self.seek()
        self.api._log.info("연결 컷 생성 열기: %s · 앞 %s · 뒤 %s · 결함 %d", kind, before, after, len(o["defects"]))
        return self.view()

    # ── NFC 밖에서 만든 컷의 프롬프트 (중간본 60-1): Higgsfield 생성 기록에서 ──
    def _found_p(self):
        return os.path.join(self._dir(), "found.json")

    def _finds(self):
        try:
            with open(self._found_p(), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def seek(self, again=False):
        """원래 프롬프트와 레퍼런스를 뒤에서 끝까지 찾는다 (크레딧은 들지 않는다)."""
        o = self._need()
        s = o["now"] or o["prev"]
        if not s or self.seeking == o["key"]:
            return
        was, deep = self._finds().get(s["sig"]), self.link.on()
        old = was if was and was.get("prompt") and "medias" not in was else None      # 60-1에서 찾아 둔 것: 프롬프트만 있으므로 레퍼런스를 다시 묻는다
        if old and (not hfcli.find() or not again and time.time() - was.get("again", 0) < 3600):
            got = old
        elif was and was.get("prompt") and not old:
            got = was
        elif not hfcli.find():
            o["found"] = {"st": "off"}
            return
        elif was and not old and not again and (was.get("deep") or not deep) and time.time() - was.get("t", 0) < 3600:      # 조금 전에 찾아보고 없던 것
            o["found"] = {"st": "miss", **was}
            return
        else:
            got = None
        o["found"], self.seeking, self.stop = {"st": "run", "n": 0}, o["key"], False

        def tell(n, of=0):
            if self.o is o and (o["found"] or {}).get("st") == "run":
                o["found"].update(n=n, of=of)
                self.api._notify({"type": "seek", "n": n or 1})

        def past(at):
            try:
                return self.link.page(at)
            except hfcli.HfError as e:
                raise hfcli.HfError(str(e), "past") from e

        def work(got):
            st = None
            try:
                if not got:
                    got = hffind.find(s["path"], self._whole(s), hffind.Store(os.path.join(self._dir(), "history.json")), self.api._log, tell, lambda: self.stop, past if deep else None)
                    if old and not got.get("prompt"):               # 이번에 찾지 못해도 전에 찾은 프롬프트는 잃지 않는다
                        got = dict(old, again=int(time.time()))
                    if not got.get("stopped"):
                        self._remember(s["sig"], got)
            except hfcli.HfError as e:
                if old:
                    self.api._log.info("생성 기록 찾기: 레퍼런스를 다시 묻지 못함 (%s)", e)
                got, st = old, None if old else {"st": "off" if e.code in ("none", "login", "workspace") else "err", "why": str(e)}
            except Exception as e:      # noqa: BLE001
                self.api._log.warning("생성 기록 찾기 오류: %s", e)
                got, st = None, {"st": "err", "why": "생성 기록을 읽지 못했습니다"}
            with self._lock:
                self.seeking = ""
                if got and got.get("prompt"):
                    self._fill(o, got)
                else:
                    o["found"] = st or {"st": "miss", **(got or {})}
            self.api._notify({"type": "seek"})
            if got and got.get("prompt") and o["found"]:
                self._bring(o, got.get("medias") or {})
            with self._lock:
                if self.o is o:
                    self._store()
            self.api._notify({"type": "seek"})
        threading.Thread(target=work, args=(got,), daemon=True).start()

    def halt(self):
        """그만 찾기 (로그인을 기다리는 중이면 그것도)."""
        self.stop = True
        self.link.stop()

    def dig(self):
        """오래된 기록까지 찾기 (중간본 60-3): 로그인이 필요하면 브라우저에서 하고, 끝나면 이어서 찾는다."""
        o = self._need()
        if self.link.on():
            return self.seek(True)
        if self.seeking:
            return None
        o["found"], self.seeking = {"st": "login"}, o["key"]

        def work():
            why = ""
            try:
                self.link.login()
            except hfcli.HfError as e:
                why = str(e)
            except Exception as e:      # noqa: BLE001
                self.api._log.warning("공식 연결 로그인 오류: %s", type(e).__name__)
                why = "로그인을 시작하지 못했습니다"
            self.seeking = ""
            if self.o is not o:
                return
            if why:
                o["found"] = {"st": "miss", "miss": 0, "why": why}
            else:
                self.seek(True)
            self.api._notify({"type": "seek"})
        threading.Thread(target=work, daemon=True).start()
        return None

    def _remember(self, sig, got):
        try:
            d = self._finds()
            d[sig] = dict(got, t=int(time.time()))
            os.makedirs(self._dir(), exist_ok=True)
            with open(self._found_p() + ".tmp", "w", encoding="utf-8") as f:
                json.dump(dict(list(d.items())[-500:]), f, ensure_ascii=False)
            os.replace(self._found_p() + ".tmp", self._found_p())
        except OSError:
            self.api._log.warning("찾은 프롬프트를 저장하지 못했습니다")

    def _whole(self, s):
        m = media.probe(s["path"], self.api._ed.timeline.fps)
        return m.dur / TPS

    def _fill(self, o, got):
        """찾은 것을 넣는다. 그사이 직접 적으신 것이 있으면 덮지 않는다."""
        o["found"] = {"st": "hit", **{k: got.get(k, "") for k in ("at", "model")}, "by": hffind.BY.get(got.get("by"), "")}
        if not o["prompt"].strip():
            o["prompt"] = regen.web(got["prompt"])
            self._slots(o)
        elif " ".join(o["prompt"].split()) != " ".join(regen.web(got["prompt"]).split()):
            o["found"] = None

    # ── 원래 레퍼런스 (중간본 60-2) ──
    def _refs_p(self):
        return os.path.join(self._dir(), "refs.json")

    def _ref_memo(self):
        """{원래 프롬프트의 표시: {"이미지 1": 경로}} — 한 번 넣은 파일을 그 프롬프트의 레퍼런스로 기억한다."""
        try:
            with open(self._refs_p(), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _slots(self, o):
        """원래 프롬프트가 부르는 첨부들로 자리를 만든다. 이미 있던 자리의 파일은 그대로 둔다."""
        was = {(a["orig"]["kind"], a["orig"]["n"]): a for a in o["adds"] if a["type"] == "orig"}
        rest, new = [a for a in o["adds"] if a["type"] != "orig"], []
        memo = self._ref_memo().get(_of(o["prompt"].strip()), {})
        for s in regenrefs.slots(o["prompt"]) if o["kind"] == "redo" else []:
            if s["frame"]:                                          # NFC가 그때 넣은 시작·끝 화면은 이번 것을 쓴다
                continue
            a = was.get((s["kind"], s["n"]))
            n, who = s["token"][1:], regenrefs.label(s)
            if a and a["orig"]["line"] != s["line"] and regenrefs.near(a["orig"]["line"], s["line"]):       # 설명을 조금 고친 것: 넣은 파일은 그대로
                a["who"], a["tag"], a["orig"]["line"] = who, f"원래 {n}" + (f" · {who}" if who else ""), s["line"]
            if not a or a["orig"]["line"] != s["line"]:
                a = {"type": "orig", "kind": s["kind"], "path": "", "name": "", "who": who, "take": "", "leave": "", "uid": f"o{s['kind'][0]}{s['n']}", "tag": f"원래 {n}" + (f" · {who}" if who else ""),
                     "orig": {"kind": s["kind"], "n": s["n"], "line": s["line"]}}
                if os.path.exists(memo.get(n, "")):
                    try:
                        self._put_file(a, memo[n])
                    except ValueError:
                        pass
            new.append(a)
        if bool(new) != bool(was) or (regenrefs.saved(o["prompt"]) and not new and o["kind"] == "redo" and not o["text"]):                                  # 원래 레퍼런스로 다시 만드는 컷에는 지금 컷의 첫 화면을 넣지 않는다 (잘못 나온 화면에서 다시 시작하지 않게). 다시 넣을 수 있다
            o["noframe"] = [x for x in o["noframe"] if x != "first"] + (["first"] if new or regenrefs.saved(o["prompt"]) else [])
        o["adds"] = new + rest

    def _bring(self, o, medias):
        """기록에 남은 첨부를 받아 빈 자리에 넣는다."""
        todo = [a for a in o["adds"] if a["type"] == "orig" and not a["path"] and not a.get("media")]
        if not todo:
            return
        o["found"]["refs"] = "run" if any(medias.values()) else "none"
        self.api._notify({"type": "seek"})
        ok = 0
        for a in todo:
            q = medias.get(a["kind"]) or []
            x = q[a["orig"]["n"] - 1] if len(q) >= a["orig"]["n"] else None
            if not x:
                continue
            try:
                if x["url"]:
                    self._put_file(a, hffind.fetch(x["url"], os.path.join(self._dir(), "refs")))
                    a["name"] = "생성 기록에서 받음"
                    self._keep_ref(o, a)
                else:                                               # 주소가 없으면 Higgsfield에 올라가 있는 것을 그대로 쓴다
                    a["media"], a["name"] = x["id"], "Higgsfield에 올라가 있는 파일"
                ok += 1
            except (ValueError, OSError) as e:
                self.api._log.warning("원래 첨부를 받지 못함 (%s %d): %s", a["kind"], a["orig"]["n"], e)
        if o["found"]:
            o["found"]["refs"] = f"{ok}/{len(todo)}"
        self.api._log.info("원래 첨부: 자리 %d개 가운데 %d개를 가져옴", len(todo), ok)

    def _put_file(self, a, path):
        """첨부 자리에 파일을 넣는다 (열어 보고 맞는 파일인지 확인)."""
        kind = next((k for k, v in EXTS.items() if os.path.splitext(path)[1].lower() in v), "")
        if kind != a["kind"]:
            raise ValueError(f"{regen.KIND_KO[a['kind']]} 자리에는 {'·'.join(x[1:] for x in EXTS[a['kind']])} 파일을 넣을 수 있습니다")
        got = {"path": path, "name": os.path.basename(path)}
        if kind == "image":
            f = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
            if f is None:
                raise ValueError("이미지를 열지 못했습니다")
            if f.shape[1] / f.shape[0] < .4:
                raise ValueError("세로로 너무 긴 이미지는 Higgsfield에 올라가지 않습니다 (가로가 세로의 0.4배 이상이어야 합니다)")
        else:
            m = media.probe(path, self.api._ed.timeline.fps)
            if m.kind != kind:
                raise ValueError("영상이 들어 있지 않은 파일입니다" if kind == "video" else "소리 파일이 아닙니다")
            got.update(dur=round(m.dur / TPS, 2), size=list(m.size) if m.size else None)
        a.pop("media", None)
        a.update(got)

    def _one(self, key):
        o = self._need()
        a = next((a for a in o["adds"] if a["uid"] == key), None)
        if not a:
            raise ValueError("바꿀 수 없는 첨부입니다")
        return a

    def _keep_ref(self, o, a):
        """이 프롬프트의 레퍼런스로 기억한다: 같은 프롬프트로 만든 다른 컷에서 다시 넣지 않아도 된다."""
        try:
            d = self._ref_memo()
            d.setdefault(_of(o["prompt"].strip()), {})[regen.KIND_KO[a["kind"]] + f" {a['orig']['n']}"] = a["path"]
            os.makedirs(self._dir(), exist_ok=True)
            with open(self._refs_p(), "w", encoding="utf-8") as f:
                json.dump(dict(list(d.items())[-300:]), f, ensure_ascii=False)
        except OSError:
            self.api._log.warning("레퍼런스를 기억하지 못했습니다")

    def kind_of(self, key):
        return self._one(key)["kind"]

    def replace(self, key, path):
        """파일만 바꾼다. 번호와 쓰임은 그대로."""
        o, a = self._need(), self._one(key)
        empty = not (a["path"] or a.get("media"))
        self._put_file(a, path)
        if a["type"] == "orig":
            if empty:                                               # 빈 자리를 채운 것: 이 프롬프트의 레퍼런스로 기억한다
                self._keep_ref(o, a)
            else:
                a["swapped"] = True
        else:
            a.pop("line", None)
        self._store()
        return self.view()

    def older(self, o):
        """60-1까지 쓴 글: 원래 프롬프트에 레퍼런스가 있는데 이 컷에는 그 자리가 없다."""
        return o["kind"] == "redo" and o["model"] != "kling" and bool(o["text"].strip()) and not any(a["type"] == "orig" for a in o["adds"]) and any(not s["frame"] for s in regenrefs.slots(o["prompt"]))

    def renew(self):
        """원래 레퍼런스를 불러와 새로 쓴다. 쓰던 글은 '이전 글로'에 남는다."""
        o = self._need()
        self._put("", "")
        was = regenrefs.tokens(o)
        o.update(form="", mend=None, drafts=[], made=None)
        self._slots(o)
        self._follow(o, was)
        self._store()
        self.seek()
        return self.view()

    def toggle(self, key, on):
        """빼기 · 다시 넣기. 글 속의 번호가 따라간다. 시작·끝 화면도 뺄 수 있다."""
        o = self._need()
        if o["kind"] != "redo" and key in ("prev", "nextfirst"):
            raise ValueError("연결 컷에는 앞뒤 컷의 화면이 꼭 있어야 합니다")
        was = regenrefs.tokens(o)
        if key in ("prev", "first", "nextfirst"):
            o["noframe"] = [x for x in o["noframe"] if x != key] + ([] if on else [key])
        else:
            a = self._one(key)
            if on and sum(x["kind"] == a["kind"] for x in regen.items(o)) >= regen.ADD_MAX[a["kind"]]:
                raise ValueError(f"{regen.KIND_KO[a['kind']]}는 {regen.ADD_MAX[a['kind']]}개까지 넣을 수 있습니다")
            a["off"] = not on
        self._follow(o, was)
        self._store()
        return self.view()

    def _follow(self, o, was):
        """첨부가 달라진 뒤 쓰던 글과 되돌릴 글의 번호를 맞춘다."""
        o["text"] = regenrefs.follow(o["text"], was, o)
        if o["back"]:
            o["back"]["text"] = regenrefs.follow(o["back"]["text"], was, o)

    def idle(self, o):
        """다시 만들기인데 무엇을 고칠지 알려 준 것이 없는지."""
        return o["kind"] == "redo" and not (o["why"].get("codes") or (o["why"].get("note") or "").strip() or o["action"].strip() or o["must"].strip() or regen.part(o) or any(d["on"] for d in o["defects"]) or regenrefs.changes(o))

    def same(self):
        """원래 프롬프트 그대로 다시 뽑기: 글은 바꾸지 않고 첨부 번호만 맞춘다 (AI 비용 없음)."""
        o = self._need()
        if not o["prompt"].strip():
            raise ValueError("원래 프롬프트가 없습니다")
        o["drafts"] = []
        self._sync()
        mine = [x["title"] for x in regen.items(o) if x["id"] in ("prev", "first", "nextfirst")]
        self._put(regenrefs.edit_base(o), "same", "원래 프롬프트 그대로입니다. 첨부 번호만 이번 목록에 맞췄습니다." + (f" 이번에 함께 넣는 것({', '.join(mine)})의 설명 줄만 더했습니다. 필요 없으시면 ①에서 빼실 수 있습니다." if mine else ""))
        o["used"], o["fresh"], o["calm"], o["mend"], o["form"] = [], [], [], None, "orig"
        self._store()
        return self.view()

    def _edit(self, o):
        """원래 프롬프트를 바탕으로 바꿀 것만 고쳐 쓴다 (원래 레퍼런스를 다시 쓸 때)."""
        made, base = self._basis(o), regenrefs.edit_base(o)
        hint, see, usd = self._judge_now(o)
        st, u = self._study(o)
        usd += u
        self._say("원래 프롬프트에서 바꿀 것만 고치는 중")
        asks = self._extra(o, st) + regenrefs.ask(o, base, hint)
        o["form"] = "orig"
        g, u = self._rewrite(base, asks, "claude" if self.api.ai_use() == "both" else None)
        usd += u
        a, b = ([x for x in t.splitlines() if x.strip()] for t in (base, g["prompt"]))
        see = see or {"marks": [], "cause": "prompt", "say": g["about"], "fixes": [], "take": "orig", "n": None, "why": [], "draft": ""}
        see["was"], see["new"] = [x for x in a if x not in b][:8], [x for x in b if x not in a][:8]
        o["drafts"] = []
        self._put(g["prompt"], g["who"], g["about"], g["ask"])
        ids = {p["id"] for p in [*st["pick"], *(st.get("mine") or [])]}
        o["made"], o["used"], o["fresh"], o["calm"], o["mend"], o["form"] = made, [x for x in g["used"] if x["id"] in ids], g["fresh"], [], see, "orig"
        self._store()
        self.api._log.info("원래 프롬프트 고쳐 쓰기: %d줄 바뀜 · 레퍼런스 달라진 것 %d · 약 $%.3f", regen.changed(base, g["prompt"]), len(regenrefs.changes(o)), usd)
        return dict(self.view(), usd=round(usd, 4))

    def _load(self, key):
        """저장해 둔 내용 (53의 sheets는 더 넣은 첨부로 바꾼다). 없으면 빈 것."""
        try:
            with open(os.path.join(self._dir(), key + ".json"), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return {}
        if "sheets" in d and "adds" not in d:
            d["adds"] = [dict(s, type="sheet", kind="image") for s in d["sheets"]]
        s = d.get("scan")
        if s and s.get("ver") != regenscan.VER:                     # 예전 판의 확인 결과는 다시 쓰지 않는다 (할 수 없는 방법이 들어 있음). 쓴 글까지 '바뀌었다'고 하지는 않게
            d["scan"] = None
            if isinstance(d.get("made"), dict):
                d["made"]["만들기 전에 정한 것"] = []
        for a in d.get("adds") or []:                               # 53에서 넣은 시트에는 정해진 글이 없어 칸이 비어 보였다
            if a.get("type") in regen.ADD:
                a.setdefault("take", regen.ADD[a["type"]][2])
                a.setdefault("leave", regen.ADD[a["type"]][3])
        return d

    def _mid(self, tl, by, cid):
        """이 컷이 '완료'로 넣은 연결 컷이고 아직 그 두 컷 사이에 있으면 (앞 클립, 뒤 클립, 이 클립)."""
        c = tl.find(cid)[1]
        m = by.get(c.media)
        if not m or m.origin.get("kind") != "link":
            return None
        a, b = self._touch(tl, by, c)
        if not a or not b or hashlib.sha1("|".join(["link", by[a.media].sig, by[b.media].sig]).encode()).hexdigest()[:16] != m.origin.get("order"):
            return None
        return a.id, b.id, c.id

    def _small(self, now):
        from .gendesk import small
        return small(now["path"], now["a"], now["b"])

    def _defects(self, cid):
        """생성 결함 찾기에서 찾아 둔 것 (이 컷의 것만)."""
        out = []
        for r in self.api._gen.view()["rows"]:
            if r["clip"] == cid:
                c = self.api._ed.timeline.find(cid)[1]
                out.append({"id": r["id"], "code": r["code"], "name": r["name"], "what": r["what"], "box": r["box"], "at": (r["t0"] - c.start) / TPS, "to": (r["t1"] - c.start) / TPS, "on": True})
        return out

    def _need(self):
        if not self.o:
            raise ValueError("연결 컷 생성 창을 다시 열어 주세요")
        return self.o

    def _store(self):
        o = self.o
        try:
            os.makedirs(self._dir(), exist_ok=True)
            f = os.path.join(self._dir(), o["key"] + ".json")
            with open(f + ".tmp", "w", encoding="utf-8") as h:
                json.dump({k: o[k] for k in SAVE}, h, ensure_ascii=False)
            os.replace(f + ".tmp", f)
        except OSError:
            self.api._log.warning("연결 컷 내용을 저장하지 못했습니다")

    def close(self):
        self.o = None
        self.api._dict.free()                                       # 풀어 둔 사전을 메모리에서 비운다

    # ── 자리 ──
    def _cuts(self, o):
        """연결 컷: (앞 컷에서 잘라 낼 초, 뒤 컷에서 잘라 낼 초). 전체 길이를 지키려면 새 영상 길이만큼 앞뒤에서 덜어 낸다."""
        if o["kind"] != "link" or o["room"] != "keep" or o.get("mid"):          # 이미 넣은 연결 컷을 바꿀 때는 더 자르지 않는다
            return 0.0, 0.0
        return self._room(o)

    def _room(self, o):
        """'전체 길이 유지'일 때 (앞, 뒤)에서 덜어 낼 초. 컷이 짧아 낼 수 없으면 (0, 0)."""
        la, lb = (max(0.0, x["b"] - x["a"] - KEEP_MIN) for x in (o["prev"], o["next"]))
        a = min(o["sec"] / 2, la)
        b = min(o["sec"] - a, lb)
        a = min(o["sec"] - b, la)
        a, b = (round(x * FPS) / FPS for x in (a, b))
        return (a, b) if a + b >= o["sec"] - 1.5 / FPS else (0.0, 0.0)

    # ── 만들기 전에 확인할 것 ──
    def _lost(self, o):
        """덜어 낼 자리에 말소리처럼 큰 소리가 있는 컷 이름들."""
        ca, cb = self._cuts(o)
        out = []
        if ca and o["prev"]["sound"] and talk(o["prev"]["path"], o["prev"]["b"] - ca, o["prev"]["b"]):
            out.append("앞 컷의 끝")
        if cb and o["next"]["sound"] and talk(o["next"]["path"], o["next"]["a"], o["next"]["a"] + cb):
            out.append("뒤 컷의 처음")
        return out

    def _joined(self, o, wait=False):
        """두 컷의 맞닿은 화면이 이미 같은 화면인지 (연결 컷이 없어도 이어지는 자리). 화면을 꺼내는 데 2~4초 걸려, 재지 않은 것은 wait일 때만 잰다."""
        if o["kind"] != "link" or o["mid"]:
            return False
        p, n = o["prev"], o["next"]
        k = (p["sig"], round(p["b"], 3), n["sig"], round(n["a"], 3))
        if k not in _same:
            if not wait:
                return False
            try:
                a, b = (still(x["path"], x["size"], t, FIT_W) for x, t in ((p, p["b"] - 1 / FPS), (n, n["a"])))
                _same[k] = fit(a, [b if b.shape == a.shape else cv2.resize(b, a.shape[1::-1], interpolation=cv2.INTER_AREA)])["st"] in ("same", "fix")
            except (ValueError, cv2.error):
                _same[k] = False
        return _same[k]

    def pre(self):
        """프로그램이 직접 확인한 것 → [{"id", "lv", "say", "bad", "opts": [[할 일, 글]…]}]. 정하고 나면 사라진다."""
        o, out = self._need(), []
        lost = self._lost(o)
        if lost and "talk" not in o["skip"]:
            out.append({"id": "talk", "lv": "bad", "say": f"잘려 나가는 자리에 대사나 큰 소리가 있습니다. ({'과 '.join(lost)})", "bad": "대사라면 말하는 도중에 끊기고, 대사가 없는 새 영상에서는 입만 움직일 수 있습니다.",
                        "opts": [["room", "사이에 끼우기로 바꾸기"], ["skip", "잘려도 괜찮음"]]})
        if "joined" not in o["skip"] and self._joined(o):
            out.append({"id": "joined", "lv": "warn", "say": "두 컷은 이미 같은 화면으로 이어져 있습니다.", "bad": "연결 컷이 없어도 되는 자리입니다. 색이나 크기가 조금 다르면 '컷 연결'로 맞추시면 크레딧이 들지 않습니다.",
                        "opts": [["close", "만들지 않고 닫기"], ["skip", "그래도 만들기"]]})
        return out

    def look_joined(self):
        """창이 열린 뒤 따로 재는 것 (창 여는 것을 늦추지 않게)."""
        o = self._need()
        self._joined(o, True)
        if self.o is not o:
            raise ValueError("창이 닫혔습니다")
        return self.view()

    def _ends(self, o):
        """견줄 두 화면 (시작, 끝) 또는 None. 시작과 끝이 모두 정해진 때만."""
        ids = [x["id"] for x in regen.items(o)]
        a = next((i for i in ("prev", "prevlast", "first") if i in ids), None)
        return (a, "nextfirst") if a and "nextfirst" in ids else None

    def _sig(self, o):
        """견준 것이 아직 맞는지 가리는 표시: 두 화면과 시트."""
        e = self._ends(o)
        if not e:
            return ""
        sh = [a["path"] for a in o["adds"] if a["type"] == "sheet" and not a.get("off")][:regenscan.SHEETS]
        return hashlib.sha1(json.dumps([[self._shot(o, i)[0]["sig"], round(self._shot(o, i)[1], 2)] for i in e] + sh).encode()).hexdigest()[:12]

    def _sync(self):
        """프롬프트에 넣을 '정한 것'과 소리 이야기를 지금 것으로."""
        o = self._need()
        ok = o["scan"] and o["scan"]["sig"] == self._sig(o)
        o["fixes"] = o["scan"]["rows"] if ok else []
        o["talk"] = ""
        if o["kind"] == "link" and o["sound"] and regen.MODELS[o["model"]]["sound"]:
            o["talk"] = self._voice(o)
        return bool(ok) or not self._ends(o)

    def _voice(self, o):
        """맞닿는 순간에 말소리가 있는지 한 줄."""
        s, a = self._shot(o, "prev")
        n, b = self._shot(o, "nextfirst")
        now = [bool(x["sound"]) and talk(x["path"], max(0.0, t0), t1) for x, t0, t1 in ((s, a - .4, a + 1 / FPS), (n, b, b + .4))]
        return "대사: '일어날 일'에 적힌 대사 말고는 없다. " + ("시작 화면의 순간에 말소리로 보이는 큰 소리가 있다. " if now[0] else "시작 화면의 순간은 조용하다. ") + ("끝 화면의 순간에 말소리로 보이는 큰 소리가 있다." if now[1] else "끝 화면의 순간은 조용하다.")

    def _basis(self, o):
        """프롬프트를 쓸 때의 바탕. 뒤에 달라지면 다시 써야 한다."""
        its = [x["id"] for x in regen.items(o) if not x["id"].startswith("add")]
        return {"모델": o["model"], "넣을 자리": [its, *(round(x, 2) for x in self._cuts(o))], "일어날 일": " ".join(o["action"].split()), "만들기 전에 정한 것": regenscan.lines(o["fixes"])}

    def _stale(self, o):
        was = o["made"]
        return [k for k, v in self._basis(o).items() if was.get(k) != v] if was and o["text"].strip() else []

    def scan(self):
        """AI가 시작 화면과 끝 화면을 견준다. 같은 화면이면 다시 묻지 않는다."""
        o = self._need()
        if self._sync():
            return dict(self.view(), usd=0)
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        a, b = self._ends(o)
        md = regen.MODELS[o["model"]]
        parts = ["만들 영상\n" + "\n".join([f"- 시작 화면에서 끝 화면까지 {o['sec']}초, 한 컷" + ("" if not o["cuts"] else f" (안에서 장면이 {o['cuts']}번 바뀜)"),
                                            "- " + (o["talk"] or "대사: '일어날 일'에 적힌 대사 말고는 없다."), "- 사용자가 정한 '일어날 일': " + (" ".join(o["action"].split())[:600] or "(비어 있음)"),
                                            f"- 모델: {md['name']}"])]

        def add(label, s, t):
            parts.extend([label, aiapi.make_image(still(s["path"], s["size"], t, min(1280, s["size"][0]) // 2 * 2), 1024)])
        add("시작 화면", *self._shot(o, a))
        add("끝 화면", *self._shot(o, b))
        for x in [x for x in o["adds"] if x["type"] == "sheet" and not x.get("off")][:regenscan.SHEETS]:
            f = cv2.imdecode(np.fromfile(x["path"], np.uint8), cv2.IMREAD_COLOR)
            if f is not None:
                parts += ["캐릭터 시트" + (f" ({x['who']})" if x.get("who") else ""), aiapi.make_image(f, 768)]
        sig, usd, rows, far = self._sig(o), 0.0, None, None
        only = "claude" if self.api.ai_use() == "both" else None
        for r in self._ask(parts, only, regenscan.SYS, regenscan.SCHEMA, 3500):
            usd += r.get("usd") or 0
            try:
                if rows is None:
                    rows, far = regenscan.read(r["text"]), regenscan.apart(r["text"])
            except aiapi.AIError:
                self.api._log.warning("만들기 전 확인: 답을 읽지 못함 (%s)", r["who"])
        if self.o is not o:
            raise ValueError("창을 닫아 답을 쓰지 않았습니다")
        if rows is None:
            raise ValueError("AI의 답을 읽지 못했습니다. 한 번 더 눌러 주세요")
        if far and 0 < far["sec"] <= o["sec"]:                      # 지금 길이면 된다는 뜻
            far = None
        o["scan"] = {"ver": regenscan.VER, "sig": sig, "rows": rows, "apart": far and dict(far, was=o["sec"])}
        self._store()
        self.api._log.info("만들기 전 확인: %d가지 (%s)%s · 약 $%.3f", len(rows), ", ".join(x["kind"] for x in rows), f" · 한 컷으로 무리(필요한 길이 {far['sec']}초)" if far else "", usd)
        return dict(self.view(), usd=round(usd, 4))

    def _apart(self, o):
        """두 화면이 한 컷으로 이어지기 무리일 때 창에 보일 것. 길이를 늘려 풀렸으면 보이지 않는다."""
        far = (o["scan"] or {}).get("apart")
        cut = o["kind"] == "redo" and o["after"] == "shot"
        if not far or o["scan"]["sig"] != self._sig(dict(o, after="cont") if cut else o):
            return None
        most, was = regen.MODELS[o["model"]]["max"], far.get("was") or o["sec"]
        pick = "shot" if cut else "sec" if far["sec"] and o["sec"] >= far["sec"] else "ok" if far.get("ok") else ""       # 고른 것은 지금 설정에서 읽는다: ①에서 바꿔도 맞게
        return {"why": far["why"], "sec": far["sec"] if was < far["sec"] <= most or pick == "sec" else 0, "now": was, "shot": o["kind"] == "redo", "pick": pick,
                "off": [r["say"] for r in o["scan"]["rows"]] if cut else []}

    # ── 사전과 워크숍 자료 (중간본 59) ──
    def _topic(self, o):
        """무엇을 만들지 드러나는 글 (찾을 말을 고르는 바탕)."""
        return "\n".join([o["action"], o["why"].get("note", ""), *regen.carry(o["prompt"]).splitlines(), *(c for c in regenscan.lines(o["fixes"]))])

    def _study_sig(self, o, d):
        ends = [[self._shot(o, i)[0]["sig"], round(self._shot(o, i)[1], 2)] for i in ("prev", "prevlast", "first", "nextfirst") if i in {x["id"] for x in regen.items(o)}]
        return hashlib.sha1(json.dumps([self._topic(o), o["must"], o["model"], o["sec"], o["cuts"], ends, d] + [[r.get("id") for _s, r in near] for near in [self._near(o)] if near]).encode()).hexdigest()[:12]

    def _near(self, o):
        """성공한 내 컷 가운데 비슷한 것부터."""
        return regenmine.near(self.goods(), self._topic(o), regen.MODELS[o["model"]]["name"], o["root"], o["prompt"])

    def _dict_mark(self):
        """지금 쓸 사전의 표시 (쓰지 않으면 빈 글)."""
        d = self.api._dict
        return "" if d.why() else json.dumps(d.sig or d.cfg()["src"])

    def _study(self, o, ai=True):
        """참고할 것 고르기: 요소로 나눔 → 사전 전체에서 찾음 → 제목을 훑어 고름. → (정한 것, 쓴 돈). ai=False면 적어 둔 글에서 프로그램이 고른다."""
        c, usd, why = None, 0.0, self.api._dict.why()
        if not why:
            try:
                c = self.api._dict.load()
            except ValueError as e:
                why = str(e)
        sig, near = self._study_sig(o, self._dict_mark() if c else ""), self._near(o)
        old = o["study"]
        if old and old["sig"] == sig and (old["by"] == "ai" or not ai):
            return old, 0.0
        only = "claude" if self.api.ai_use() == "both" else None
        st = {"sig": sig, "by": "auto", "els": [], "leave": [], "scene": [], "form": "실사", "mine": regenmine.mark(regenmine.auto(near)), "topics": promptkit.guess(self._topic(o), o["model"], o["cuts"]), "pick": [], "why": why, "version": c.meta.get("version", "") if c else ""}
        if c is None:
            if ai:
                o["study"] = st
            return st, 0.0
        got, want, ls = [], regenplan.must(o["must"], c), self.api._dict.lessons.rows()[-80:]
        if ai:
            self._say("사전에서 찾을 말을 고르는 중")
            try:
                parts = [regenplan.ask_plan(regen.brief(o, o["need"]), promptkit.menu(o["model"], o["cuts"]), want, ls, regenmine.menu(near))]
                for t, i in (("시작 화면", next((i for i in ("prev", "prevlast", "first") if i in {x["id"] for x in regen.items(o)}), None)), ("끝 화면", "nextfirst" if "nextfirst" in {x["id"] for x in regen.items(o)} else None)):
                    if i:
                        s, at = self._shot(o, i)
                        parts += [t, aiapi.make_image(still(s["path"], s["size"], at, min(1280, s["size"][0]) // 2 * 2), 640)]
                r = self._ask(parts, only, regenplan.PLAN, regenplan.PLAN_SCHEMA, 1800)[0]
                usd += r.get("usd") or 0
                p = regenplan.read_plan(r["text"])
                want = regenplan.join(want, p["must"])
                st["mine"] = regenmine.mark([near[i][1] for i in p["mine"] if i < len(near)])
                st.update(lessons=[ls[i]["key"] for i in p["lessons"] if i < len(ls)], lkeys=[r["key"] for r in ls])
                st.update(by="ai", els=p["els"], leave=p["leave"], scene=p["scene"], form=p["form"], topics=promptkit.tidy((["cuts"] if o["cuts"] else []) + p["topics"], o["model"], o["cuts"]) or st["topics"])
            except (ValueError, aiapi.AIError, IndexError) as e:
                self.api._log.warning("사전에서 찾을 말을 AI가 고르지 못함: %s", e)
        if st["by"] == "auto":
            st["els"] = dictfind.auto(c, self._topic(o))
        mine = {e["name"] for e in want}
        st["els"] = want + [e for e in st["els"] if e["name"] not in mine]                # 꼭 찾을 말은 AI의 답과 상관없이 맨 앞에서 찾는다
        if st["els"]:
            self._say("사전 전체에서 찾는 중")
            got = dictfind.gather(c, st["els"], o["model"], st["form"], st["scene"])
            st["els"] = [{"name": g["name"], "must": g["must"], "ko": g["ko"], "en": g["en"], "n": g["n"], "more": g["more"], "both": g["both"]} for g in got]
        if st["by"] == "ai" and any(g["ids"] for g in got):
            self._say("찾은 항목을 고르는 중")
            try:
                r = self._ask([regen.brief(o, o["need"]), "찾은 항목들 (번호 | 제목 | 맞은 구절)\n" + regenplan.table(c, got)], only, regenplan.CHOOSE, regenplan.CHOOSE_SCHEMA, 900)[0]
                usd += r.get("usd") or 0
                st["pick"] = regenplan.read_pick(r["text"], got)
            except (ValueError, aiapi.AIError, IndexError) as e:
                self.api._log.warning("사전 항목을 AI가 고르지 못함: %s", e)
                st["pick"] = regenplan.first(got)
        elif got:
            st["pick"] = regenplan.first(got)
        st["pick"] = [dict(p, title=c.title(p["id"])[:120], note=bool(c.notes.get(p["id"]))) for p in st["pick"]]
        if self.o is o and ai:                                      # AI에게 넘기기에서 고른 것은 창에 보이는 '참고한 것'과 섞지 않는다
            o["study"] = st
            self._store()
        self.api._log.info("프롬프트 사전에서 찾음(%s): %s → 읽을 항목 %d개 · 자료 %s · 약 $%.3f", st["by"], ", ".join(f"{e['name']} {e['n']}" for e in st["els"]) or "없음", len(st["pick"]), "·".join(st["topics"]) or "없음", usd)
        return st, usd

    def _extra(self, o, st):
        """프롬프트 쓰는 AI에게 더 줄 글: 사전 항목 본문과 워크숍 자료."""
        out, end = [], any(x["id"] == "nextfirst" for x in regen.items(o))
        mine = self.api._dict.lessons.sheet(self._topic(o), st.get("lessons"), st.get("lkeys") or ())
        if mine:
            out.append(mine)
        good = regenmine.sheet(st.get("mine") or [], self.goods()) if st.get("mine") else ""
        if good:
            out.append(good)
        kit, used = promptkit.text(st["topics"], end)
        st["topics"] = used
        if kit:
            out.append(kit)
        c = self.api._dict.load() if (st["pick"] or st["els"]) and not self.api._dict.why() else None
        if c is not None:
            out.append(regenplan.sheet(c, st))
        return out

    def _refs(self, o):
        """창에 보일 '참고한 것'."""
        st, d = o["study"], self.api._dict
        why = d.why()
        out = {"on": d.cfg()["on"], "why": why, "ready": False, "must": o["must"]}
        if not st or not o["text"].strip() or o["how"] == "base" or not (o["how"] in ("claude", "openai") or o["used"] or o["fresh"] or o["about"]):
            return out
        how = {x["id"]: x["how"] for x in o["used"]}
        return out | {"ready": True, "by": st["by"], "els": [{k: e.get(k) for k in ("name", "n", "ko", "en", "must", "both")} | {"read": sum(p["el"] == e["name"] for p in st["pick"])} for e in st["els"]], "leave": st["leave"], "fresh": o["fresh"], "topics": [promptkit.TOPICS[k][0] for k in st["topics"] if k in promptkit.TOPICS],
                      "mine": [dict(x, used=x["id"] in how, how=how.get(x["id"], "")) for x in st.get("mine") or []],
                      "items": [{"id": p["id"], "el": p["el"], "title": p.get("title", ""), "used": p["id"] in how, "how": how.get(p["id"], "")} for p in st["pick"]], "said": st.get("why", "")}

    def _reread(self, parts, g, warns=()):
        """다 쓴 프롬프트를 화면과 함께 다시 읽는다 → ([어긋난 곳], 쓴 돈, 이 컷에 해당하는 주의의 번호들). 읽지 못하면 빈 목록이 아니라 None."""
        usd, got, keep = 0.0, None, None
        ask = parts + ["완성된 프롬프트\n" + g["prompt"]] + (["프로그램이 찾은 주의\n" + "\n".join(f"{i}. \"{c['hit']}\" — {c['t']}" for i, c in enumerate(warns, 1))] if warns else [])
        try:
            for r in self._ask(ask, g["who"], regenscan.READ, regenscan.READ_SCHEMA, 1500):
                usd += r.get("usd") or 0
                got, keep = regenscan.problems(r["text"]), regenscan.keep(r["text"], len(warns))
        except (ValueError, aiapi.AIError):                         # 프롬프트는 이미 있으므로 멈추지 않는다
            self.api._log.warning("프롬프트 다시 읽기를 하지 못했습니다")
        return got, usd, keep

    def _warns(self, text, o):
        """이 컷에 해당하는지 따져 볼 주의들."""
        return [c for c in regen.check(text, o, self.api._dict.words(text)) if c["lv"] == "warn" and c["hit"]]

    def _shot(self, o, iid):
        """첨부 하나가 가리키는 화면 → (영상 정보, 초)."""
        ca, cb = self._cuts(o)
        f = 1 / FPS
        if iid in ("prev", "prevlast"):
            return o["prev"], o["prev"]["b"] - ca - f
        if iid == "nextfirst":
            return o["next"], o["next"]["a"] + cb
        return o["now"], o["now"]["a"]

    def _span(self, o):
        """이어 만들 원본으로 넣는 앞 컷의 구간 (초). 조금 넘는 것은 자르지 않고 전체를."""
        s, t = self._shot(o, "prev")
        end = t + 1 / FPS
        return (s["a"] if end - s["a"] <= PREV_MAX + .6 else end - PREV_MAX), end

    # ── 화면으로 ──
    def ai_info(self):
        api = self.api
        if not (api._settings.get("ai_feat") or {}).get("order", {}).get("on", True):
            return {"on": False, "why": "AI API 칸에서 '연결 컷 프롬프트 쓰기'가 꺼져 있습니다", "usd": 0}
        why = api.ai_why()
        if why:
            return {"on": False, "why": why, "usd": 0}
        use = api.ai_use()
        look = bool(self.o) and not self._sync()
        n = min(SEND_MAX, sum(3 if a["kind"] == "video" else 1 for a in self.o["adds"] if self._shown(a))) if self.o and self.o["model"] != "kling" else 0
        pvs = [pv for pv in (["claude", "openai"] if use == "both" else [use]) if (api._settings.get(pv) or {}).get("on")]
        cost = lambda pv, size, more=0: aiapi.price(pv, api._feat_model("order", pv), size[0] + more, size[1]) or 0                         # noqa: E731
        fix = sum(cost(pv, regen.SIZE, n * 750) for pv in pvs)
        d = not api._dict.why()
        more = sum(cost(pv, (regenplan.SIZE_MORE if d else regenplan.SIZE_KIT, 200 if d else 0)) for pv in pvs) if self.o else 0
        if d and pvs and self.o and not (self.o["study"] and self.o["study"]["by"] == "ai" and self.o["study"]["sig"] == self._study_sig(self.o, self._dict_mark())):
            more += cost(pvs[0], regenplan.SIZE_PLAN, min(80, len(api._dict.lessons.rows())) * 90) + cost(pvs[0], regenplan.SIZE_CHOOSE)                                             # 찾을 말 고르기 + 찾은 항목 고르기
        if self.o and pvs:                                          # 성공한 내 프롬프트: 고를 목록과 본문
            k = len(self._near(self.o))
            more += (cost(pvs[0], (0, 0), k * 110) if d else 0) + sum(cost(pv, (0, 0), min(k, regenmine.USE) * 1000) for pv in pvs)
        if self.o and pvs and regenrefs.editing(self.o):            # 원래 글에서 바꿀 것만: 하나가 한 번 쓰고, 다시 읽지 않는다
            usd = more / len(pvs) + cost(pvs[0], regen.SIZE, n * 750)
        else:
            usd = more + fix * 1.5 + sum(cost(pv, regenscan.SIZE_READ, n * 750) for pv in pvs)                                                    # 쓰기 + 다시 읽기 + 절반은 한 번 더 고친다
        return {"on": True, "why": "", "usd": round(usd + (cost(pvs[0], regenscan.SIZE) if look and pvs else 0) + (cost(pvs[0], regenwhy.SIZE_JUDGE) if self.o and pvs and self._can_judge(self.o) and not self._judged(self.o) else 0), 3), "fix": round(fix, 3), "mend": round(cost(pvs[0], regenwhy.SIZE_JUDGE) + cost(pvs[0], regen.SIZE, n * 750), 3) if pvs else 0, "scan": look}

    def view(self):
        o = self._need()
        looked = self._sync()
        m = regen.method(o)
        ca, cb = self._cuts(o)
        its = [{k: x.get(k) for k in ("id", "key", "kind", "token", "title", "take", "leave", "off", "empty")} for x in regen.items(o, True)]
        for x in its:
            if x["id"] == "prev":
                a, b = self._span(o)
                x["note"] = f"{b - a:.1f}초" + (f" (끝 {PREV_MAX:.0f}초만)" if a > o["prev"]["a"] else " 전체" if not ca else "")
            elif x["id"].startswith("add"):
                i = int(x["id"][3:])
                a = o["adds"][i]
                x.update(note=a["name"], add=i, len=a.get("dur"), type=a["type"], who=a.get("who", ""), take=a.get("take", ""), leave=a.get("leave", ""), hint=regen.ADD[a["type"]][5], label=regen.ADD[a["type"]][0], line=(a.get("orig") or {}).get("line", ""), tag=a["tag"],
                         std=list(regen.ADD[a["type"]][2:4]))
        start_bad = bool(o["now"]) and m != "extend" and not regen.cont(o, "before") and any(d["on"] and d["at"] < .15 for d in o["defects"])
        notes = regen.notes(o, o["need"], start_bad)
        place = ""
        if o["kind"] == "link":
            if o["mid"]:
                place = "지금 두 컷 사이에 들어 있는 연결 컷과 갈아 끼웁니다. 앞뒤 컷은 더 자르지 않습니다."
            elif ca or cb:
                place = f"앞 컷 끝 {ca:.1f}초와 뒤 컷 시작 {cb:.1f}초 자리에 들어갑니다. 전체 길이는 그대로입니다."
            else:
                place = f"두 컷 사이에 끼워 넣습니다. 전체 길이가 {o['sec']}초 늘어납니다." + (" (컷이 짧아 자리를 덜어 낼 수 없습니다)" if o["room"] == "keep" else "")
        md = regen.MODELS[o["model"]]
        name = o["now"]["name"] if o["now"] else f"{o['prev']['name']} → {o['next']['name']}"
        return {"kind": o["kind"], "name": name, "prev": o["prev"] and o["prev"]["name"], "next": o["next"] and o["next"]["name"], "need": o["need"], "part": regen.part(o), "cut_of": [o["part"]["a"], o["part"]["b"], o["part"]["of"]] if o["part"] else None,
                "models": [[k, v["name"]] for k, v in regen.MODELS.items()], "model": o["model"], "res": o["res"], "ress": md["res"], "secs": [md["min"], md["max"]], "sec": o["sec"],
                "can_sound": md["sound"], "sound": o["sound"], "ratio": o["ratio"], "before": o["before"], "after": o["after"], "auto": o["auto"], "room": o["room"], "place": place, "cut": [ca, cb],
                "room_by": o["room_by"], "keep": list(self._room(o)) if o["kind"] == "link" and not o["mid"] else [0, 0], "pre": self.pre(), "scan": [dict(r, name=regenscan.KIND[r["kind"]]) for r in o["fixes"]], "looked": looked and bool(self._ends(o)), "apart": self._apart(o), "why": {"codes": o["why"].get("codes") or [], "note": o["why"].get("note", "")}, "reasons": list(regenwhy.REASON.items()), "mend": o["mend"], "found": o["found"], "cands": len(self.api._dict.drafts.cands()),
                "method": regen.METHODS[m][0], "method_why": "원래 프롬프트와 레퍼런스로 다시 만듭니다. 바꿀 것만 바꾸시면 됩니다." if m == "ref" and regenrefs.editing(o) else "아래 첨부를 참고해 만듭니다." if m == "ref" and "first" in o["noframe"] else regen.METHODS[m][1] if m != "frames" or regen.cont(o, "before") else "이 컷의 첫 화면에서 시작합니다.",
                "items": its, "add_ok": m != "frames", "add_types": [[k, v[0], v[2] or "무엇을 가져올지 직접 씁니다"] for k, v in regen.ADD.items() if k != "orig"], "editing": regenrefs.editing(o), "hist": self.link.on(), "older": self.older(o), "idle": self.idle(o), "notes": notes, "mid": bool(o["mid"]),
                "defects": o["defects"], "prompt": o["prompt"], "action": o["action"], "text": o["text"], "how": o["how"], "about": o["about"], "ask": o["ask"], "answers": o["answers"], "qa": o["qa"], "back": bool(o["back"]),
                "drafts": [d["who"] for d in o["drafts"]], "check": self.checks(), "left": regen.leftovers(o["text"]), "ai": self.ai_info(), "refs": self._refs(o), "denied": self._denied(o), "new": o["new"], "pick": o["pick"], "takes": self._takes(), "folder": o["folder"], "saved": bool(self.api._ed.path)}

    def checks(self):
        """내기 전 검사: 글 자체 + ①을 바꾼 뒤 다시 쓰지 않은 것 + AI가 다시 읽은 결과."""
        o = self._need()
        out = regen.check(o["text"], o, self.api._dict.words(o["text"]))
        if not out:
            return out
        if o["form"] == "orig" and o["prompt"].strip():              # 원래 프롬프트에 본디 있던 말의 주의는 접는다 (이미 영상을 만든 글)
            base = {(c["t"], c["hit"]) for c in regen.check(regenrefs.edit_base(o), o, self.api._dict.words(o["prompt"])) if c["lv"] == "warn"}
            kept = [c for c in out if c["lv"] == "warn" and (c["t"], c["hit"]) in base]
            if kept:
                out = [c for c in out if c not in kept] + [{"lv": "ok", "t": f"원래 프롬프트에 본디 있던 말의 주의 {len(kept)}개는 접어 두었습니다", "hit": ", ".join(dict.fromkeys(c["hit"] for c in kept if c["hit"])), "more": [f"{c['hit']} — {c['t']}" for c in kept]}]
        off = {tuple(x) for x in o["calm"]}                          # AI가 이 컷과 상관없다고 본 주의는 한 줄로 접는다
        calm = [c for c in out if c["lv"] == "warn" and (c["t"], c["hit"]) in off]
        if calm:
            out = [c for c in out if c not in calm]
            out.append({"lv": "ok", "t": f"이 컷과 상관없는 주의 {len(calm)}개는 접어 두었습니다", "hit": ", ".join(dict.fromkeys(c["hit"] for c in calm)), "more": [f"{c['hit']} — {c['t']}" for c in calm]})
        p = regen.part(o)
        if p and o["how"] in ("same", "base"):
            out.insert(0, {"lv": "warn", "t": f"원본 {p[2]:.1f}초 전체의 글입니다. 이 조각은 {p[0]:.1f}~{p[1]:.1f}초라, 그대로 만들면 {o['sec']}초 안에 모든 동작이 몰립니다 → 'AI로 쓰기'로 이 구간에 맞추거나, 다른 동작을 지우기", "hit": ""})
        old = self._stale(o)
        if old:
            out.insert(0, {"lv": "bad", "t": f"프롬프트를 쓴 뒤에 바뀐 것이 있습니다: {', '.join(old)}. 지금 설정으로 다시 써야 합니다", "hit": "", "again": True})
        r = o["review"]
        if r and r["of"] == _of(o["text"]):
            if r["left"]:
                out = [{"lv": "warn", "t": x["why"] + (f" → {x['fix']}" if x["fix"] else ""), "hit": regen._cut(x["hit"], 90) if x["hit"] else ""} for x in r["left"]] + out
            else:
                out.append({"lv": "ok", "t": f"AI가 다시 읽고 {len(r['fixed'])}곳을 고쳤습니다: " + " / ".join(x["why"] for x in r["fixed"]) if r["fixed"] else "AI가 다시 읽어 어긋난 곳이 없었습니다", "hit": ""})
        return sorted(out, key=lambda x: ("bad", "warn", "ok").index(x["lv"]))

    def unsure(self):
        """생성하기 전에 알릴 것: 고쳐야 할 검사와 아직 정하지 않은 확인거리 → [글]."""
        return [x["say"] for x in self.pre() if x["lv"] == "bad"] + [x["t"] + (f" ({x['hit']})" if x["hit"] else "") for x in self.checks() if x["lv"] == "bad"]

    def picture(self, iid):
        """첨부의 작은 그림. 앞 컷 영상은 마지막 화면."""
        o = self._need()
        if iid.startswith("add"):
            a = o["adds"][int(iid[3:])]
            if a["kind"] == "audio" or not a["path"]:
                return ""
            f = still(a["path"], a["size"], a["dur"] / 2, min(480, a["size"][0]) // 2 * 2) if a["kind"] == "video" else cv2.imdecode(np.fromfile(a["path"], np.uint8), cv2.IMREAD_COLOR)
            if f is None:
                raise ValueError("이미지를 열지 못했습니다")
            return _jpg(f, 480)
        s, t = self._shot(o, iid)
        return _jpg(still(s["path"], s["size"], t, min(480, s["size"][0]) // 2 * 2), 480)

    # ── 만든 영상들 (takedesk) ──
    def _takes(self):
        o, desk = self.o, getattr(self.api, "_takes", None)
        out = desk.view(o["root"]) if desk else []
        for x in out:
            k = o["looks"].get(x["id"])
            x["look"] = {"lv": k["lv"], "say": k["say"]} if k else None
        return out

    def stamp(self, x):
        """첨부 하나의 내용 표시 (같으면 다시 올리지 않는다)."""
        o = self._need()
        if "add" in x:
            p = o["adds"][x["add"]]["path"]
            if not p:
                raise ValueError(f"{x['token']} {x['title']}: 파일이 비어 있습니다. ①에서 파일을 넣거나 빼 주세요")
            st = os.stat(p)
            return ("add", p, st.st_size, int(st.st_mtime))
        side, t = self._shot(o, x["id"])
        if x["kind"] == "video":
            return ("clip", side["sig"], *(round(v, 4) for v in self._span(o)), bool(o["sound"]))
        return ("still", side["sig"], round(t, 4))

    def short(self):
        o = self._need()
        return o["now"]["name"] if o["now"] else f"{o['prev']['name']} - {o['next']['name']} 사이"

    def reopen(self):
        """이 창을 다시 여는 값 [종류, [클립]]."""
        o = self._need()
        return ["redo", [o["mid"] or o["now"]["id"]]] if o["mid"] or o["now"] else ["link", [o["prev"]["id"], o["next"]["id"]]]

    def look(self, tid):
        """만든 영상 하나가 앞뒤 컷과 맞는지 잰다 (한 번 재면 기억한다)."""
        o = self._need()
        if tid not in o["looks"]:
            t = self.api._takes.row(tid)
            if t["st"] != "done" or not os.path.exists(t["path"]):
                raise ValueError("아직 볼 수 없는 영상입니다")
            n = self._measure(t["path"])
            if self.o is not o:
                raise ValueError("창이 닫혔습니다")
            j, e = (n[k]["st"] if n[k] else "" for k in ("join", "end"))
            lv, say = ("bad", "앞 컷과 튐") if j in ("jump", "unknown") and not (n["join"] or {}).get("cut") else ("bad", "뒤 컷과 튐") if e in ("jump", "unknown") and not (n["end"] or {}).get("cut") else \
                ("ok", f"{'앞뒤를' if j == 'jump' and (n['end'] or {}).get('cut') else '앞을' if j == 'jump' else '끝을'} 자르면 맞음") if j == "jump" or (n["end"] or {}).get("cut") else \
                ("warn", "맞출 수 있음") if "fix" in (j, e) else ("ok", "맞음") if j or e else ("ok", "이어짐 없음")
            if any("길이가 모자랍니다" in x["t"] for x in n["rows"]):
                lv, say = "bad", "길이 모자람"
            o["looks"][tid] = dict(n, lv=lv, say=say, take=tid)
        return self.view()

    def pick(self, tid):
        """이 영상을 고른다."""
        o, t = self._need(), self.api._takes.row(tid)
        if t.get("sec") and t["sec"] != o["sec"]:                   # 다른 길이로 만든 영상이면 자리도 그 길이로
            o["sec"], o["looks"] = regen.limit(o["model"], t["sec"]), {}
            self._store()
        self.look(tid)
        o["pick"], o["new"] = tid, o["looks"][tid]
        o["new"]["plan"] = self._plan_text()
        return self.view()

    def unpick(self, tid):
        o = self._need()
        o["looks"].pop(tid, None)
        if o["pick"] == tid:
            o["pick"], o["new"] = "", None

    def play(self, tid):
        """앞 컷 끝 → 이 영상 → 뒤 컷 시작을 이어서."""
        o, t = self._need(), self.api._takes.row(tid)
        self.look(tid)
        n, (ca, cb) = o["looks"][tid], self._cuts(o)
        sides = [None, None, None]
        if o["prev"]:
            p = o["prev"]
            sides[0] = (p["path"], max(p["a"], p["b"] - ca - SHOW), p["b"] - ca, p["sound"])
        m = media.probe(t["path"], self.api._ed.timeline.fps)
        cut = ((n["join"] or {}).get("cut") or 0) / FPS
        end = n["dur"] - ((n["end"] or {}).get("cut") or 0) / FPS if not o["now"] or regen.cont(o, "after") else min(n["dur"], cut + o["need"])
        sides[1] = (t["path"], cut, end, bool(m.audio))
        if o["next"]:
            q = o["next"]
            sides[2] = (q["path"], q["a"] + cb, min(q["b"], q["a"] + cb + SHOW), q["sound"])
        return self.api._takes.play(tid, sides)

    # ── 고치기 ──
    def set(self, vals):
        o = self._need()
        with self._lock:
            had = regenrefs.tokens(o) if o["form"] == "orig" and {"model", "before", "after", "apart"} & set(vals) else None
            if {"model", "sec", "before", "after", "room"} & set(vals):          # 자리가 달라지면 잰 것을 버린다
                o["looks"], o["pick"], o["new"] = {}, "", None
            if "model" in vals and vals["model"] in regen.MODELS and vals["model"] != o["model"]:
                o["model"] = vals["model"]
                md = regen.MODELS[o["model"]]
                o["res"] = o["res"] if o["res"] in md["res"] and o["model"] != "seedance" else md["res0"]
                o["sec"] = regen.ask_sec(o["model"], o["need"] or 4)
            if "sec" in vals:
                o["sec"] = regen.limit(o["model"], int(vals["sec"]))
            if vals.get("res") in regen.MODELS[o["model"]]["res"]:
                o["res"] = vals["res"]
            if "sound" in vals:
                o["sound"] = bool(vals["sound"])
            for k, s in (("before", "prev"), ("after", "next")):
                if vals.get(k) in ("cont", "shot") and o[s] and o["kind"] == "redo":
                    o[k] = vals[k]
            if vals.get("room") in ("keep", "add"):
                o["room"], o["room_by"] = vals["room"], "user"
                o["skip"] = [x for x in o["skip"] if x != "talk"]
            if vals.get("skip") in ("talk", "joined") and vals["skip"] not in o["skip"]:
                o["skip"] = o["skip"] + [vals["skip"]]
            if "fix" in vals and o["scan"]:                       # 확인거리 하나의 해결 방법: [몇째, 고른 것(-1 그대로 두기 · 0~ · "own"), 직접 쓴 글]
                i, k, w = (list(vals["fix"]) + [None])[:3]
                r = o["scan"]["rows"][int(i)]
                r["pick"] = "own" if k == "own" else max(-1, min(int(k), len(r["fixes"]) - 1))
                if w is not None:
                    r["own"] = " ".join(str(w).split())[:300]
            if "apart" in vals and o["scan"] and o["scan"].get("apart"):      # 무리한 두 화면: shot 끝 화면 없이 · sec 길이 늘리기 · ok 그대로. 언제든 다른 것으로 바꿀 수 있고, 앞의 선택은 풀린다
                far, k = o["scan"]["apart"], vals["apart"]
                far.setdefault("was", o["sec"])
                o["sec"] = regen.limit(o["model"], far["sec"] if k == "sec" and far["sec"] else far["was"])
                if o["kind"] == "redo" and o["next"]:
                    o["after"] = "shot" if k == "shot" else "cont"
                far["ok"] = k == "ok"
                o["looks"], o["pick"], o["new"] = {}, "", None
            elif "sec" in vals and o["scan"] and o["scan"].get("apart"):
                far = o["scan"]["apart"]
                if o["sec"] < (far["sec"] or 99):
                    far["was"] = o["sec"]
            if "why" in vals:                                         # 지금 컷이 마음에 안 드는 이유 (중간본 60)
                w = vals["why"] or {}
                o["why"] = {**o["why"], "codes": regenwhy.codes(w.get("codes", o["why"].get("codes"))), "note": " ".join(str(w.get("note", o["why"].get("note", ""))).split())[:200]}
            if "must" in vals:                                        # 사전에서 꼭 찾을 말 (중간본 59-1)
                o["must"] = " ".join(str(vals["must"]).split())[:120]
            if "prompt" in vals and str(vals["prompt"]).strip() != o["prompt"].strip():
                o["found"] = None                                     # 직접 고치신 글
                o["prompt"] = str(vals["prompt"])[:20000]
                was = regenrefs.tokens(o)
                self._slots(o)
                self._follow(o, was)
            for k in ("prompt", "action"):
                if k in vals:
                    o[k] = str(vals[k])[:20000]
            if "defect" in vals:
                i, on = vals["defect"]
                o["off"] = [x for x in o["off"] if x != i] + ([] if on else [i])
                for d in o["defects"]:
                    d["on"] = d["id"] not in o["off"]
            for i, k, w in vals.get("add") or []:
                if k in ("who", "take", "leave") and 0 <= int(i) < len(o["adds"]):
                    o["adds"][int(i)][k] = " ".join(str(w).split())[:30 if k == "who" else 200]
            if "type" in vals:                                        # 끌어다 놓은 첨부가 무엇인지
                i, typ = int(vals["type"][0]), vals["type"][1]
                a = o["adds"][i]
                if a["type"] != "orig" and typ in regen.ADD and regen.ADD[typ][1] in (a["kind"], "any") and typ != "orig":
                    a.update(type=typ, take=regen.ADD[typ][2], leave=regen.ADD[typ][3])
                    a.pop("line", None)
            for i, w in vals.get("answer") or []:
                if 0 <= int(i) < len(o["answers"]):
                    o["answers"][int(i)] = str(w)[:400]
            if "unqa" in vals:
                o["qa"].pop(int(vals["unqa"]))
            if "swap" in vals:                                     # 원래 첨부 → 이번 첨부 번호
                old, new = vals["swap"]
                if new in {x["token"] for x in regen.items(o)}:
                    o["text"] = regen.swap(o["text"], old, new)
            if "text" in vals:
                o["text"] = str(vals["text"])[:30000]
                o["how"] = vals.get("how") or o["how"] or "hand"
            if had is not None:                                     # 원래 프롬프트를 바탕으로 쓴 글은 시작·끝 화면이 들고 날 때도 번호를 맞춘다
                self._follow(o, had)
            self._store()
        return self.view()

    def attach(self, typ, path):
        """첨부 더하기 (캐릭터 시트·장소·소품·동작 영상·목소리·소리·직접 적기)."""
        o = self._need()
        name, want, take, leave, _en, _ex = regen.ADD[typ]
        ext = os.path.splitext(path)[1].lower()
        kind = next((k for k, v in EXTS.items() if ext in v), "")
        if not kind or (want != "any" and kind != want):
            k = want if want != "any" else None
            raise ValueError(f"{name}에는 {'·'.join(x[1:] for v in ([EXTS[k]] if k else EXTS.values()) for x in v)} 파일을 넣을 수 있습니다")
        twin = next((x for x in o["adds"] if x["path"] == path), None)
        if twin:
            if twin.get("off"):
                return self.toggle(twin["uid"], True)
            raise ValueError("이미 넣은 파일입니다")
        a = {"type": typ, "kind": kind, "path": path, "name": os.path.basename(path), "who": "", "take": take, "leave": leave, "uid": f"n{int(time.time() * 1000):x}{len(o['adds'])}"}
        self._put_file(a, path)
        names, tag = {x["tag"] for x in o["adds"]}, os.path.splitext(a["name"])[0]
        a["tag"] = tag if tag not in names else f"{tag} ({len(names)})"
        if sum(x["kind"] == kind for x in regen.items(dict(o, model="seedance"))) >= regen.ADD_MAX[kind]:
            raise ValueError(f"{regen.KIND_KO[kind]}는 {regen.ADD_MAX[kind]}개까지 넣을 수 있습니다")
        was = regenrefs.tokens(o)
        o["adds"].append(a)
        if o["text"].strip():
            self._follow(o, was)
        self._store()
        return self.view()

    # ── 프롬프트 ──
    @staticmethod
    def _shown(a):
        """AI에게 보일 첨부: 장소·소품·동작과, 원래 레퍼런스 가운데 파일을 바꾼 것 (시트와 소리는 보내지 않는다)."""
        return not a.get("off") and bool(a["path"]) and a["kind"] != "audio" and a["type"] != "sheet" and (a["type"] != "orig" or bool(a.get("swapped")))

    def _put(self, text, how, about="", ask=()):
        o = self._need()
        if o["text"].strip() and o["text"] != text:
            o["back"] = {k: o[k] for k in BACK}      # '이전 글로'
        self._sync()
        o.update(text=text, how=how, about=about, ask=list(ask), answers=[""] * len(ask), made=self._basis(o), review=None)
        self._store()
        return self.view()

    def base(self):
        o = self._need()
        o["drafts"] = []
        self._sync()
        o["form"] = ""
        r = self._put(regenrefs.settle(regen.base(o), o) if any(a["type"] == "orig" for a in o["adds"]) else regen.base(o), "base")
        o["used"], o["fresh"], o["calm"], o["mend"] = [], [], [], None      # 틀로 채운 글은 사전을 참고한 글이 아니다
        self._store()
        return dict(r, refs=self._refs(o), check=self.checks())

    def refit(self):
        o = self._need()
        o["text"] = regen.refit(o["text"], o)
        self._store()
        return self.view()

    def back(self):
        """AI나 기본 틀로 바꾸기 전의 글로 (한 번 더 누르면 다시 새 글로)."""
        o = self._need()
        if not o["back"]:
            raise ValueError("되돌릴 글이 없습니다")
        o["back"], b = {k: o[k] for k in BACK}, o["back"]
        o.update({"made": None, "review": None, "mend": None, **b})
        self._store()
        return self.view()

    def draft(self, i):
        o = self._need()
        d, made = o["drafts"][int(i)], o["made"]
        self._put(d["prompt"], d["who"], d["about"], d["ask"])
        o["made"], o["review"], o["used"], o["fresh"] = made, d.get("review"), d.get("used") or [], d.get("fresh") or []
        o["calm"] = d.get("calm") or []              # 두 안은 같은 바탕에서 썼다
        self._store()
        return self.view()

    def parts(self):
        """AI에게 보낼 글과 작은 화면들 (파일 이름·경로 없음)."""
        o = self._need()
        self._sync()
        edit = o["form"] == "orig"
        out = [regen.brief(o, o["need"], edit)]
        w = regenwhy.told(o["why"].get("codes"), o["why"].get("note")) if o["kind"] == "redo" else ""
        if w:
            out[0] += "\n\n" + w

        def add(label, s, t):
            out.append(label)
            out.append(aiapi.make_image(still(s["path"], s["size"], t, min(1280, s["size"][0]) // 2 * 2), 768))
        for x in regen.items(o):
            if x["id"] in ("prev", "prevlast", "nextfirst", "first"):
                add(f"{x['token']}{'의 마지막 화면' if x['id'] == 'prev' else ''} ({x['title']})", *self._shot(o, x["id"]))
        if o["now"]:
            a, b, p = o["now"]["a"], o["now"]["b"], regen.part(o)
            for r in (.04, .27, .5, .73, .96) if p else (.25, .55, .85):
                add(f"지금 컷 {(b - a) * r:.1f}초" + (f" = 원본 {p[0] + (b - a) * r:.1f}초 (이 구간의 화면)" if p else " (다시 만들 화면 — 결함이 있을 수 있음)"), o["now"], a + (b - a) * r)
            if p and not o["part"].get("made"):                     # 구간 밖은 어느 동작을 뺄지 알아보는 데만
                for t in [x for x in (a - min(1.0, a / 2 + .05), b + min(1.0, (p[2] - b) / 2 + .05)) if .1 < x < p[2] - .1 and not a <= x <= b]:
                    add(f"구간 밖: 원본 {t:.1f}초 (새 영상에 나오지 않는 화면)", o["now"], t)
        left = SEND_MAX
        for x in regen.items(o):                                    # 더 넣은 첨부: 장소·소품·동작 (시트와 소리는 보내지 않는다)
            a = o["adds"][x["add"]] if "add" in x else None
            if not a or not self._shown(a) or left <= 0:
                continue
            for i, q in enumerate((.1, .5, .9) if a["kind"] == "video" else (0,)):
                f = still(a["path"], a["size"], a["dur"] * q, min(1280, a["size"][0]) // 2 * 2) if a["kind"] == "video" else cv2.imdecode(np.fromfile(a["path"], np.uint8), cv2.IMREAD_COLOR)
                out += [f"{x['token']} ({x['title']})" + (f" {a['dur'] * q:.1f}초" if a["kind"] == "video" else ""), aiapi.make_image(f, 512 if a["kind"] == "video" else 768)]
                left -= 1
        return out

    def _finish(self, g):
        """AI의 답을 쓸 수 있게: 첨부의 영어 줄을 받아 두고 머리줄·첨부 묶음을 맞춘다."""
        o = self._need()
        for x in regen.to_line(o):
            ln = " ".join(re.sub(r"^@\S+\s*\d+\s*[—:\-]*\s*", "", g["lines"].get(x["token"], "")).split())
            if len(ln) > 8 and not regen.TOKEN.search(ln):
                a = o["adds"][x["add"]]
                a.update(line=ln, line_of=regen.mark(a))
        g["prompt"] = regen.web(g["prompt"]).strip() if o["form"] == "orig" else regen.refit(g["prompt"], o)
        return g

    def ai(self):
        """AI로 쓰기 → AI가 다시 읽기 → 고칠 것이 있으면 그것만 알려 한 번 더 고쳐 쓰게 한다."""
        o = self._need()
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        if regenrefs.editing(o):
            was = o["form"]
            try:
                return self._edit(o)
            except Exception:
                o["form"] = was
                raise
        o["form"] = ""
        parts, got = self.parts(), []
        api, made = self.api, self._basis(o)
        hint, see, usd = self._judge_now(o)
        if hint:
            parts[0] += "\n\n" + hint
        st, u = self._study(o)
        usd += u
        more = self._extra(o, st)
        self._say("프롬프트를 쓰는 중")
        for r in self._ask([parts[0], *more, *parts[1:]], room=4200):
            usd += r.get("usd") or 0
            try:
                got.append(dict(regen.read(r["text"]), who=r["who"]))
            except aiapi.AIError:
                api._log.warning("연결 컷 생성: 답을 읽지 못함 (%s)", r["who"])
        if not got:
            raise ValueError("AI의 답을 읽지 못했습니다")
        for g in got:
            self._finish(g)
            self._say("다 쓴 프롬프트를 다시 읽는 중")
            warns = self._warns(g["prompt"], o)
            wrong, u, keep = self._reread(parts, g, warns)
            real = [c for i, c in enumerate(warns) if keep is not None and i in keep]                  # 이 컷에 맞는 주의는 고치고
            g["calm"] = [[c["t"], c["hit"]] for i, c in enumerate(warns) if keep is not None and i not in keep]      # 상관없는 주의는 접어 둔다
            usd += u
            g["used"] = [x for x in g["used"] if x["id"] in {p["id"] for p in [*st["pick"], *(st.get("mine") or [])]}]
            bad = [c for c in regen.check(g["prompt"], o) if c["lv"] == "bad"]
            fixed, left = [], list(wrong or [])
            if bad or wrong or real:
                self._say("어긋난 곳을 고치는 중")
                say = [f"- {c['t']}" + (f" ({c['hit']})" if c["hit"] else "") for c in bad + real] + [f"- {x['why']}" + (f" (\"{x['hit']}\")" if x["hit"] else "") + (f" → {x['fix']}" if x["fix"] else "") for x in wrong or []]
                more = parts + ["방금 쓴 프롬프트\n" + g["prompt"], "다시 읽어 찾은 고칠 점\n" + "\n".join(say) + "\n이것만 고쳐 같은 형식으로 다시 답해 주세요. 나머지 문장은 그대로 둡니다."]
                for r in self._ask(more, g["who"]):
                    usd += r.get("usd") or 0
                    try:
                        n = self._finish(regen.read(r["text"]))
                        k = len([c for c in regen.check(n["prompt"], o) if c["lv"] == "bad"])
                        if k < len(bad) or (k == len(bad) and (wrong or real)):
                            g.update({k: v for k, v in n.items() if k not in ("used", "fresh") and (v or k not in ("about", "ask"))})      # 고칠 때는 사전을 다시 보내지 않으므로, 참고한 것은 처음 답의 것
                            fixed, left = left, []
                    except aiapi.AIError:
                        pass
            g["review"] = {"of": _of(g["prompt"]), "fixed": fixed + ([{"why": c["t"].split(" → ")[0], "hit": c["hit"], "fix": ""} for c in real if (c["t"], c["hit"]) not in {(x["t"], x["hit"]) for x in self._warns(g["prompt"], o)}]), "left": left} if wrong is not None else None
        if self.o is not o:
            raise ValueError("창을 닫아 답을 쓰지 않았습니다")
        o["drafts"] = got if len(got) > 1 else []
        api._log.info("연결 컷 생성 AI: %s · %s초 · 정한 것 %d · 다시 읽고 고친 곳 %d · 약 $%.3f", regen.method(o), o["sec"], len(o["fixes"]), sum(len((g["review"] or {}).get("fixed") or []) for g in got), usd)
        self._put(got[0]["prompt"], got[0]["who"], got[0]["about"], got[0]["ask"])
        o["made"], o["review"], o["used"], o["fresh"] = made, got[0]["review"], got[0]["used"], got[0]["fresh"]
        o["calm"], o["mend"] = got[0]["calm"], see
        self._store()
        return dict(self.view(), usd=round(usd, 4))

    def _say(self, text):
        """AI가 일하는 동안 창에 보일 말."""
        try:
            self.api._notify({"type": "takes", "busy": text})
        except Exception:      # noqa: BLE001
            pass

    def answer(self):
        """AI의 질문에 사용자가 적은 답을 넣어, 지금 글에서 관련된 곳만 고쳐 쓴다."""
        o = self._need()
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        qa = [{"q": q, "a": " ".join(a.split())} for q, a in zip(o["ask"], o["answers"])]
        if not any(x["a"] for x in qa):
            raise ValueError("답을 한 가지라도 적어 주세요")
        asks = [regen.FIXUP, "지금 프롬프트\n" + regen.web(o["text"]), "질문과 사용자의 답\n" + "\n".join(f"- {x['q']} → {x['a'] or '(답 없음)'}" for x in qa)]
        only = o["how"] if self.api.ai_use() == "both" and o["how"] in ("claude", "openai") else None
        before = o["text"]
        g, usd = self._rewrite(before, asks, only)
        lines = regen.changed(before, g["prompt"])
        o["drafts"], made = [], o["made"]
        self._put(g["prompt"], g["who"], g["about"])
        o["made"] = made                                            # 답과 관련된 줄만 고쳤으니, ①이 바뀐 글이면 그대로 바뀐 글이다
        o["qa"] = (o["qa"] + [x for x in qa if x["a"]])[-12:]
        self._store()
        self.api._log.info("연결 컷 생성 AI 고쳐 쓰기: 답 %d개 · %d줄 바뀜 · 약 $%.3f", sum(bool(x["a"]) for x in qa), lines, usd)
        return dict(self.view(), usd=round(usd, 4), lines=lines)

    # ── 만든 영상과 견주어 그 부분만 고치기 (중간본 60) ──
    def _clip_shots(self, path, a=0.0, b=None):
        """만든 영상(또는 그 안의 a~b초)에서 고르게 뽑은 작은 화면들 [글, 그림, …]."""
        m = media.probe(path, self.api._ed.timeline.fps)
        b = min(m.dur / TPS, b if b is not None else 1e9)
        size, out, n = list(m.size), [], min(regenwhy.SHOTS, max(5, round((b - a) * 1.6)))
        for k in range(n):
            t = min(b - .08, max(a + .02, a + (b - a) * k / (n - 1)))
            out += [f"{t - a:.1f}초", aiapi.make_image(still(path, size, t, min(1280, size[0]) // 2 * 2), 768)]
        return out

    def _judge(self, src, w, sec, shots, take, label, was=None, part=None):
        """영상과 그때 쓴 프롬프트를 견준다 → (결과, 쓴 돈). 같은 글·같은 이유면 전에 견준 것을 쓴다."""
        key = _of(src + json.dumps(w, sort_keys=True) + (f"{part[0]:.2f}-{part[1]:.2f}" if part else ""))
        if was and was.get("key") == key:
            return was, 0.0
        self._say("영상과 프롬프트를 견주는 중")
        d, usd, j = self.api._dict.drafts, 0.0, None
        known = d.known()
        for x in self._ask([regenwhy.ask(src, w["codes"], w["note"], sec, known, part), "만든 영상의 화면들", *shots()], "claude" if self.api.ai_use() == "both" else None, regenwhy.JUDGE, regenwhy.JUDGE_SCHEMA, 3000):
            usd += x.get("usd") or 0
            try:
                j = dict(regenwhy.read(x["text"], src, len(known)), key=key)
            except aiapi.AIError:
                self.api._log.warning("영상과 견주기: 답을 읽지 못함")
        if not j:
            raise ValueError("AI의 답을 읽지 못했습니다. 한 번 더 눌러 주세요")
        if j["lesson"] and self.api._records.on("prompt"):
            j["draft"] = d.note(j["lesson"], take, label, known[j["same"] - 1]["id"] if j["same"] else None)
        self.api._log.info("영상과 견주기: 이유 %s · %s · 문장 %d개 가운데 어긋남 %d · 약 $%.3f", ",".join(w["codes"]) or "글", j["cause"], len(j["marks"]), sum(m["got"] in ("no", "part") for m in j["marks"]), usd)
        return j, usd

    @staticmethod
    def _found(j, w, take, n=None):
        """창에 보일 것."""
        return dict({k: j[k] for k in ("marks", "cause", "say", "fixes")}, take=take, n=n, why=w["codes"], draft=j.get("draft", ""), was=[], new=[])

    def _judge_now(self, o):
        """이 컷 다시 만들기: 지금 컷과 원래 프롬프트를 견준다 → (쓰는 AI에게 줄 글, 창에 보일 것, 쓴 돈)."""
        w = {"codes": o["why"].get("codes") or [], "note": o["why"].get("note", "")}
        if not self._can_judge(o):
            return "", None, 0.0
        now, was = o["now"], o["why"].get("judge")
        j, usd = self._judge(regen.web(o["prompt"]).strip(), w, round(now["b"] - now["a"], 1), lambda: self._clip_shots(now["path"], now["a"], now["b"]), "now:" + o["key"], self.short(), was, regen.part(o))
        o["why"]["judge"] = j
        if regenrefs.editing(o):                                    # 견준 것은 원래 글의 번호이고, 고칠 글은 이번 번호다
            j = regenrefs.renumber(j, o)
        return "지금 컷과 원래 프롬프트를 견준 결과\n" + (regenwhy.fix_text(j) if j["fixes"] else j["say"] + "\n" + regenwhy.fix_text(j)), self._found(j, w, "now"), usd

    @staticmethod
    def _can_judge(o):
        return bool(o["kind"] == "redo" and o["prompt"].strip() and (o["why"].get("codes") or o["why"].get("note")))

    @staticmethod
    def _judged(o):
        j, w = o["why"].get("judge"), {"codes": o["why"].get("codes") or [], "note": o["why"].get("note", "")}
        return bool(j) and j.get("key") == _of(regen.web(o["prompt"]).strip() + json.dumps(w, sort_keys=True) + ("{:.2f}-{:.2f}".format(*regen.part(o)) if regen.part(o) else ""))

    def mend(self, tid, why, note="", force=False):
        """이유 + 영상 + 그때 쓴 프롬프트 → 지켜지지 않은 문장만 고친 글. 글이 문제가 아니면 고치지 않는다 (force면 고침)."""
        o, api = self._need(), self.api
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        if not regenwhy.codes(why) and not str(note or "").strip():
            raise ValueError("이유를 하나 이상 골라 주세요")
        r = api._takes.row(tid)
        if r["st"] != "done" or not os.path.exists(r["path"]):
            raise ValueError("영상 파일을 찾을 수 없습니다")
        src = regen.web((r.get("trace") or {}).get("prompt") or o["text"]).strip()
        if not src:
            raise ValueError("이 영상을 만든 프롬프트가 없습니다. ② 프롬프트 칸에 넣어 주시면 견줄 수 있습니다")
        w = self.blame(tid, why, note)["why_not"]
        j, usd = self._judge(src, w, r.get("sec") or o["sec"], lambda: self._clip_shots(r["path"]), r["id"], r.get("label") or self.short(), r.get("judge"))
        r["judge"], lines, see = j, 0, self._found(j, w, r["id"], r.get("n"))
        self.note_try(r, r.get("logged") or "blame")
        api._takes._save()
        if self.o is not o:
            raise ValueError("창을 닫아 답을 쓰지 않았습니다")
        if j["cause"] == "prompt" or force:
            if not j["fixes"]:                                      # 글이 맞다고 했지만 고치기로 하심: 어긋난 문장을 더 분명하게
                j = dict(j, fixes=[{"text": m["text"], "how": "몇 초에 화면 어디에 무엇이 보이는지로 더 분명하게 쓴다"} for m in j["marks"] if m["got"] in ("no", "part")][:3] or
                         [{"text": "", "how": f"{regenwhy.names(w['codes'])} {w['note']} — 이 점이 나아지도록 한 문장을 더한다"}])
            self._say("그 문장만 고치는 중")
            g, u = self._rewrite(src, [regenwhy.FIX, "지금 프롬프트\n" + src, regenwhy.fix_text(j)], "claude" if api.ai_use() == "both" else None)
            usd, lines = usd + u, regen.changed(src, g["prompt"])
            a, b = ([x for x in t.splitlines() if x.strip()] for t in (src, g["prompt"]))
            see["was"], see["new"] = [x for x in a if x not in b][:6], [x for x in b if x not in a][:6]
            o["drafts"] = []
            self._put(g["prompt"], g["who"], g["about"])
            o["mend"] = see
            self._store()
            api._log.info("그 부분만 고쳐 쓰기: %d줄 · 약 $%.3f", lines, usd)
        return dict(self.view(), usd=round(usd, 4), found=see, lines=lines)

    def _rewrite(self, before, asks, only=None):
        """지금 글의 일부만 고쳐 받기 (검사에 새로 걸리면 한 번 더) → (답, 쓴 돈)."""
        o, usd, best = self._need(), 0.0, None
        parts = self.parts() + asks
        old = {(c["t"], c["hit"]) for c in regen.check(before, o) if c["lv"] == "bad" and not c.get("gone")}
        for _n in range(2):
            rs = self._ask(parts, only)
            usd += sum(r.get("usd") or 0 for r in rs)
            try:
                g = self._finish(regen.read(rs[0]["text"]))
            except (aiapi.AIError, IndexError):
                self.api._log.warning("연결 컷 생성: 고친 답을 읽지 못함")
                break
            bad = [c for c in regen.check(g["prompt"], o) if c["lv"] == "bad" and (c["t"], c["hit"]) not in old]
            if best is None or len(bad) < best[1]:
                best = (dict(g, who=rs[0]["who"]), len(bad))
            if not bad:
                break
            parts = parts + ["방금 고친 프롬프트\n" + g["prompt"], "프로그램이 검사해서 찾은 고칠 점\n" + "\n".join(f"- {c['t']}" + (f" ({c['hit']})" if c["hit"] else "") for c in bad) + "\n이것만 고쳐 같은 형식으로 다시 답해 주세요."]
        if not best:
            raise ValueError("AI의 답을 읽지 못했습니다")
        if self.o is not o:
            raise ValueError("창을 닫아 답을 쓰지 않았습니다")
        return best[0], usd

    # ── 거부된 글 (중간본 59-1): 처음에는 직접적인 말을 그대로 쓰고, 거부된 뒤에만 중립적인 말로 바꾼다 ──
    def refuse(self):
        """요청을 보내자마자 내용 때문에 거부됨."""
        o = self._need()
        o["denied"] = regen.sent(o)
        self._store()

    def _denied(self, o):
        """지금 글이 거부된 글인지 → {n: 거부된 영상 수, words: 직접적인 말들} | None."""
        t = regen.sent(o) if o["text"].strip() else ""
        desk = getattr(self.api, "_takes", None)
        n = desk.denied(o["root"], t) if t and desk else 0
        if not t or not (n or o["denied"] == t):
            return None
        return {"n": n, "words": [{"w": w, "how": h} for w, h in regen.blunt(o["text"])]}

    def soften(self):
        """거부된 글에서 직접적인 표현만 중립적인 말로 고친다. 생성은 하지 않는다."""
        o = self._need()
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        before, was, words = o["text"], o["softer"], regen.blunt(o["text"])
        if not before.strip():
            raise ValueError("프롬프트가 비어 있습니다")
        only = o["how"] if self.api.ai_use() == "both" and o["how"] in ("claude", "openai") else ("claude" if self.api.ai_use() == "both" else None)
        o["softer"] = True
        try:
            g, usd = self._rewrite(before, [regen.SOFTEN, "지금 프롬프트 (내용 때문에 거부됨)\n" + regen.web(before)] + (["프로그램이 찾은 직접적인 말\n" + "\n".join(f"- {w} → {h}" for w, h in words)] if words else []), only)
        except Exception:
            o["softer"] = was
            raise
        lines, made, ask, ans = regen.changed(before, g["prompt"]), o["made"], o["ask"], o["answers"]
        o["drafts"], o["softer"] = [], was                          # '이전 글로'를 누르면 바꾸기 전으로
        self._put(g["prompt"], g["who"], g["about"], ask)
        o["softer"], o["made"], o["answers"] = True, made, ans
        self._store()
        self.api._log.info("연결 컷 생성: 거부된 글을 중립적인 말로 고침 · %d줄 바뀜 · 약 $%.3f", lines, usd)
        return dict(self.view(), usd=round(usd, 4), lines=lines)

    def _ask(self, parts, only=None, system=None, schema=None, room=3500):
        api, done, box = self.api, threading.Event(), {}

        def run(ctx):
            try:
                box["rs"] = api.ai_ask(LABEL, "", max_tokens=room, system=system or regen.SYS, ctx=ctx, parts=parts, schema=schema or regen.SCHEMA, feature="order", only=only)
            except aiapi.AIError as e:
                box["err"] = str(e)
            except Exception as e:      # noqa: BLE001
                box["err"] = str(e) or "AI에 묻지 못했습니다"
                raise
            finally:
                done.set()
        api._q.add("ai", run, lane="net", prio=8, label=LABEL)
        if not done.wait(300):
            raise ValueError("AI의 답을 받지 못했습니다 (시간이 너무 오래 걸림)")
        if "rs" not in box:
            raise ValueError(box.get("err") or "AI에 묻지 못했습니다")
        return box["rs"]

    def copy(self, form="web"):
        """복사할 글: web = @이미지 1 · mcp = <<<image_1>>> · ask = AI에게 넘길 글."""
        o = self._need()
        self._sync()
        if form == "ask":
            return regen.handoff(o, o["need"], self._extra(o, self._study(o, ai=False)[0]))
        return (regen.mcp if form == "mcp" else regen.web)(o["text"])

    # ── 폴더 만들기 ──
    def _root(self):
        p = self.api._ed.path
        if p:
            return os.path.join(os.path.dirname(p), clean(os.path.splitext(os.path.basename(p))[0]) + "_연결컷")
        s = self.o["now"] or self.o["prev"]
        return os.path.join(os.path.dirname(os.path.abspath(s["path"])), "NFC_연결컷")

    def _home(self):
        """이 컷의 폴더 (모델마다 그 안에 하나씩)."""
        o = self._need()
        name = o["now"]["name"] if o["now"] else f"{o['prev']['name']} - {o['next']['name']} 사이"
        return os.path.join(self._root(), clean(name))

    def make(self):
        """첨부 파일·프롬프트·첨부 목록을 폴더 하나에. → 파일마다 확인한 것."""
        o = self._need()
        bad = [c for c in regen.check(o["text"], o) if c["lv"] == "bad"]
        if not o["text"].strip():
            raise ValueError("프롬프트가 비어 있습니다")
        d = os.path.join(self._home(), regen.MODELS[o["model"]]["name"])
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            raise ValueError("이 자리에 폴더를 만들 수 없습니다: " + self._root()) from None
        for f in ours(d):                                           # 지난번에 만든 첨부가 남아 번호가 섞이지 않게 (직접 넣으신 파일은 둔다)
            os.remove(os.path.join(d, f))
        names = {x["token"][1:].lower() for x in regen.items(o)}
        mine = [f for f in os.listdir(d) if os.path.splitext(f)[0].lower() in names]
        if mine:
            raise ValueError(f"폴더에 직접 넣으신 '{mine[0]}'이 있어 이름이 겹칩니다. '+ 첨부 추가'로 넣으시거나 그 파일을 다른 곳으로 옮겨 주세요")
        rows, lst = [], ["첨부 목록 (이 순서대로 넣습니다)", ""]
        for x in regen.items(o):
            out, info, ok = self._file(o, x, d)
            rows.append({"token": x["token"], "file": os.path.basename(out), "info": info, "ok": ok})
            lst += [f"{x['token']}  ←  {os.path.basename(out)}", f"  무엇: {x['title']}", f"  가져올 것: {x['take']}", f"  가져오지 않을 것: {x['leave']}", ""]
        md = regen.MODELS[o["model"]]
        lst += [f"만드는 방법: {md['name']} · {regen.METHODS[regen.method(o)][0]}", f"길이 {o['sec']}초 · 해상도 {o['res']} · 화면비 {o['ratio']}" + (f" · 소리 {'켬' if o['sound'] else '끔'}" if md["sound"] else "")]
        for f, t in ((_PROMPT, regen.web(o["text"]) + "\n"), (_LIST, "\n".join(lst) + "\n")):
            with open(os.path.join(d, f), "w", encoding="utf-8-sig") as h:
                h.write(t)
        o["folder"] = self._home()
        self._store()
        self.api._log.info("연결 컷 생성 폴더: 첨부 %d개 · 확인 %s", len(rows), all(r["ok"] for r in rows))
        return {"folder": d, "files": rows, "bad": len(bad), "beside": bool(self.api._ed.path)}

    def _file(self, o, x, d):
        """첨부 하나를 만들고 원래 화면과 같은지 확인 → (경로, 설명, 맞음)."""
        if "add" in x:
            add = o["adds"][x["add"]]
            src = add["path"]
            if not src:
                return "", "파일이 비어 있습니다" if not add.get("media") else "Higgsfield에 올라가 있는 파일이라 폴더에는 모을 수 없습니다", False
            out = os.path.join(d, x["token"][1:] + os.path.splitext(src)[1].lower())
            shutil.copyfile(src, out)
            if x["kind"] == "image":
                f = cv2.imdecode(np.fromfile(out, np.uint8), cv2.IMREAD_COLOR)
                return out, f"{f.shape[1]}×{f.shape[0]} · 원본 그대로", True
            return out, (f"{add['size'][0]}×{add['size'][1]} · " if add.get("size") else "") + f"{add['dur']:.1f}초 · 원본 그대로", True
        s, t = self._shot(o, x["id"])
        ref = still(s["path"], s["size"], t, 480)
        if x["kind"] == "image":
            out = os.path.join(d, x["token"][1:] + ".png")
            f = still(s["path"], s["size"], t)
            ok, buf = cv2.imencode(".png", f)
            buf.tofile(out)
            same = float(np.abs(cv2.resize(f, ref.shape[1::-1], interpolation=cv2.INTER_AREA).astype(np.int16) - ref).mean()) < 2.5
            return out, f"{f.shape[1]}×{f.shape[0]} PNG" + ("" if same else " · 화면이 타임라인과 다릅니다"), same
        a, end = self._span(o)
        out = os.path.join(d, x["token"][1:] + ".mp4")
        snd = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "256k"] if o["sound"] and s["sound"] else ["-an"]
        _run(["-ss", f"{a:.5f}", "-i", s["path"], "-t", f"{end - a:.5f}", "-map", "0:v:0", *snd, "-vf", f"fps={FPS}", "-c:v", "libx264", "-preset", "medium", "-crf", "12", "-pix_fmt", "yuv420p",
              "-movflags", "+faststart", out])
        got = last_of(out, s["size"], 480)
        gap = float(np.abs(cv2.resize(got, ref.shape[1::-1]).astype(np.int16) - ref).mean())
        ok = gap < 3
        return out, f"{s['size'][0]}×{s['size'][1]} · {end - a:.1f}초 · 마지막 화면이 {'타임라인과 같음' if ok else '타임라인과 다릅니다'}", ok

    # ── 새 영상 확인 ──
    def add_new(self, paths):
        """웹에서 만들어 내려받은 영상들 → 목록에 넣고 첫째를 고른다."""
        got = self.api._takes.add(paths)
        return self.pick(got[0]["id"])

    def check_new(self, path):
        return self.add_new([path])

    def _measure(self, path):
        """새로 만든 영상이 앞 컷·뒤 컷과 맞는지 잰다."""
        o = self._need()
        m = media.probe(path, self.api._ed.timeline.fps)
        if m.kind != "video" or not m.size:
            raise ValueError("영상 파일을 골라 주세요")
        dur, rows = m.dur / TPS, []
        out = {"path": path, "name": os.path.basename(path), "dur": round(dur, 2), "size": list(m.size), "join": None, "end": None}
        if regen.cont(o, "before") and o["prev"]:
            s, t = self._shot(o, "prev")
            a = still(s["path"], s["size"], t, FIT_W)
            bs = frames(path, 0, min(FIT_SEARCH, dur), size=m.size)
            if not len(bs):
                raise ValueError("새 영상의 화면을 읽지 못했습니다")
            if bs[0].shape != a.shape:
                bs = [cv2.resize(b, a.shape[1::-1], interpolation=cv2.INTER_AREA) for b in bs]
            j = out["join"] = fit(a, bs)
            j["img"] = [_jpg(a, 480), _jpg(bs[0], 480)] + ([_jpg(bs[j["cut"]], 480)] if j["cut"] else [])
            say = {"same": ("ok", "첫 화면이 앞 컷의 마지막 화면과 맞습니다"), "fix": ("warn", f"첫 화면이 앞 컷보다 {j['say']} 시작합니다. 넣은 뒤 컷 연결의 '크기·위치 고정'으로 맞출 수 있는 정도입니다"),
                   "jump": ("bad", f"첫 화면이 튑니다: 앞 컷보다 {j['say']}"), "unknown": ("bad", "첫 화면이 앞 컷과 너무 달라 견줄 수 없습니다. 이어진 영상이 아닌 것 같습니다")}[j["st"]]
            rows.append(say)
            if j["cut"]:
                rows.append(("fix", f"앞의 {j['cut'] / FPS:.2f}초({j['cut']}장)를 잘라 내면 크기와 위치가 맞습니다. '완료'를 누르면 이만큼 자르고 넣습니다. 그사이 움직인 팔이나 몸은 이어 보고 확인하셔야 합니다"))
            elif j["st"] == "jump":
                rows.append(("bad", f"앞 {FIT_SEARCH}초 안에서 맞는 자리를 찾지 못했습니다. 다시 만드는 편이 낫습니다"))
        if regen.cont(o, "after") and o["next"]:
            s, t = self._shot(o, "nextfirst")
            b = still(s["path"], s["size"], t, FIT_W)
            a = last_of(path, m.size, FIT_W)
            a = cv2.resize(a, b.shape[1::-1], interpolation=cv2.INTER_AREA) if a.shape != b.shape else a
            back = [a]
            if dur > FIT_SEARCH + 1:
                fs = list(frames(path, dur - FIT_SEARCH, FIT_SEARCH, size=m.size))
                back += [cv2.resize(x, b.shape[1::-1], interpolation=cv2.INTER_AREA) if x.shape != b.shape else x for x in fs[:-1][::-1]]
            j = out["end"] = fit_end(back, b)
            j["img"] = [_jpg(a, 480), _jpg(b, 480)] + ([_jpg(back[j["cut"]], 480)] if j["cut"] else [])
            rows.append({"same": ("ok", "마지막 화면이 뒤 컷의 첫 화면과 맞습니다"), "fix": ("warn", f"마지막 화면에서 뒤 컷으로 넘어갈 때 {j['say']} 어긋납니다. 컷 연결의 '크기·위치 고정'으로 맞출 수 있는 정도입니다"),
                         "jump": ("bad", f"마지막 화면에서 뒤 컷으로 넘어갈 때 튑니다 ({j['say']})"), "unknown": ("bad", "마지막 화면이 뒤 컷의 첫 화면과 너무 다릅니다")}[j["st"]] if not j["cut"] else
                        ("warn", f"마지막 화면은 뒤 컷과 {j['say']} 어긋나 있습니다"))
            if j["cut"]:
                rows.append(("fix", f"끝의 {j['cut'] / FPS:.1f}초({j['cut']}장)를 자르면 맞습니다. '완료'를 누르면 이만큼 자르고 넣습니다"))
                if m.audio and talk(path, dur - j["cut"] / FPS, dur):
                    rows.append(("warn", "잘리는 끝부분에 말소리 같은 큰 소리가 있습니다. 이어 보고 확인해 주세요"))
            elif j["st"] == "jump":
                rows.append(("bad", f"끝 {FIT_SEARCH}초 안에서 맞는 자리를 찾지 못했습니다. 다시 만드는 편이 낫습니다"))
        if o["need"]:
            left = dur - sum((out[k] or {}).get("cut") or 0 for k in ("join", "end")) / FPS
            rows.append(("ok", f"길이 {dur:.1f}초 — 필요한 {o['need']:.1f}초를 채웁니다") if left >= o["need"] - regen.SLACK else ("bad", f"길이가 모자랍니다: 쓸 수 있는 {left:.1f}초, 필요한 {o['need']:.1f}초"))
        out["rows"] = [{"lv": a, "t": b} for a, b in rows]
        self.api._log.info("새 영상 확인: %s", {k: (out[k] or {}).get("st") for k in ("join", "end")})
        return out

    # ── 완료: 타임라인에 넣기 · 폴더 정리 · 성공한 프롬프트 남기기 ──
    def _plan(self):
        """새 영상을 어떻게 넣을지 (타임라인은 바꾸지 않는다) → {start, room(지금 자리의 길이), dur(넣을 길이), src(새 영상에서 시작하는 곳), ca, cb, old(갈아 끼울 클립)} 단위 틱."""
        o = self._need()
        n, tl = o["new"], self.api._ed.timeline
        if not n:
            raise ValueError("먼저 새 영상을 골라 주세요")
        f = tl.frame
        by = self.api._ed.project.media_by_id()
        snap = lambda sec: int(round(sec * TPS / f)) * f                                               # noqa: E731
        ca, cb = (snap(x) for x in self._cuts(o))
        old = o["mid"] or (o["now"]["id"] if o["now"] else None)
        try:
            if o["mid"]:
                c0 = tl.find(old)[1]
                if self._twin(by[c0.media], n["path"], n["dur"], n["size"], n.get("take")):
                    return {"start": c0.start, "room": c0.dur, "dur": c0.dur, "src": c0.src_in, "ca": 0, "cb": 0, "old": old, "p": o["prev"]["id"], "q": o["next"]["id"], "twin": True, "tl": tl}
                tl = self._bare(tl, old)
            p, q = (tl.find(o[k]["id"])[1] if o[k] else None for k in ("prev", "next"))
            c = tl.find(old)[1] if old else None
        except KeyError:
            raise ValueError("그사이 타임라인의 컷이 바뀌었습니다. 창을 닫고 다시 열어 주세요") from None
        for side, clip in ((o["prev"], p), (o["next"], q), (o["now"], c if o["now"] else None)):
            if side and (by[clip.media].sig != side["sig"] or abs(clip.src_in / TPS - side["a"]) > .001 or abs((clip.src_in + clip.dur) / TPS - side["b"]) > .001):
                raise ValueError("그사이 타임라인의 컷이 바뀌었습니다. 창을 닫고 다시 열어 주세요")
        start, room = (c.start, c.dur) if c else (p.end - ca, ca + cb)
        src = ((n["join"] or {}).get("cut") or 0) * f
        have = snap(n["dur"]) - src - ((n["end"] or {}).get("cut") or 0) * f
        dur = have
        if room and (have - room <= 2 * f and have > room or (o["now"] and not regen.cont(o, "after") and have > room)):
            dur = room                                              # 한두 장 남는 것, 뒤 컷과 이어지지 않는 컷의 남는 끝은 쓰지 않는다
        if dur < f:
            raise ValueError("새 영상이 너무 짧습니다")
        return {"start": start, "room": room, "dur": dur, "src": src, "ca": ca, "cb": cb, "old": old, "p": p and p.id, "q": q and q.id, "tl": tl}

    def _plan_text(self):
        """'완료'를 누르면 무엇이 바뀌는지 한두 줄."""
        try:
            g = self._plan()
        except ValueError as e:
            return str(e)
        out, n = [], self._need()["new"]
        if g.get("twin"):
            return "지금 넣어 둔 초안과 같은 영상이라 화질만 바꿉니다. 자른 자리와 고르신 이음새 방법은 그대로 두고, 이음새 화면은 새 화질로 다시 만듭니다." + (" 모아 둔 폴더는 휴지통으로 보냅니다." if self._mess() else "")
        ends = [f"{t} {(n[k] or {}).get('cut') / FPS:.1f}초" for k, t in (("join", "앞"), ("end", "끝")) if (n[k] or {}).get("cut")]
        if ends:
            out.append(f"새 영상의 {'와 '.join(ends)}를 자르고 넣습니다.")
        if g["old"]:
            out.append("지금 컷과 갈아 끼웁니다. 원래 영상은 미디어 목록에 남습니다.")
        elif g["ca"] or g["cb"]:
            out.append(f"앞 컷 끝 {g['ca'] / TPS:.1f}초와 뒤 컷 시작 {g['cb'] / TPS:.1f}초를 덜어 내고 그 자리에 넣습니다.")
        else:
            out.append("두 컷 사이에 끼우고 뒤를 밉니다.")
        d = (g["dur"] - g["room"]) / TPS
        if abs(d) > .001:
            out.append(f"전체 길이가 {abs(d):.1f}초 {'늘어납니다' if d > 0 else '줄어듭니다'}." if abs(d) >= .05 else "")
        if self._mess():
            out.append("모아 둔 폴더는 휴지통으로 보냅니다.")
        return " ".join(x for x in out if x)

    def _homes(self):
        return [d for d in dict.fromkeys([self._need()["folder"], self._home()]) if d and os.path.isdir(d)]

    def _mess(self):
        """이 컷으로 모아 둔 폴더들에서 NFC가 만든 것 [(폴더, [파일 이름])]."""
        out = []
        for h in self._homes():
            for d in [h] + [x.path for x in os.scandir(h) if x.is_dir()]:
                fs = ours(d)
                if fs:
                    out.append((d, fs))
        return out

    def tidy(self):
        """모아 둔 폴더를 휴지통으로. 직접 넣으신 파일(새 영상 등)이 있으면 그 폴더는 남기고 NFC가 만든 파일만 보낸다. → {"n", "left", "ok"}"""
        bin_dir, n, left, ok = os.path.join(self.api._data, "trash"), 0, False, True
        homes = self._homes()
        for d, fs in self._mess():
            rest = [f for f in os.listdir(d) if f not in fs]
            if rest:
                left = True
            ok &= recycle.trash([os.path.join(d, f) for f in fs] if rest else [d], bin_dir)
            n += len(fs)
        for h in homes:                                             # 비었으면 위 폴더도
            for d in (h, os.path.dirname(h)):
                try:
                    if (os.path.basename(d).endswith("_연결컷") or d == h) and not os.listdir(d):
                        os.rmdir(d)
                except OSError:
                    pass
        return {"n": n, "left": left, "ok": bool(ok)}

    def done(self):
        """새 영상을 제자리에 넣고(되돌리기 한 번), 프롬프트를 남기고, 폴더를 치운다. → 화면에 알릴 말."""
        o, api = self._need(), self.api
        g, n = self._plan(), o["new"]
        ed = api._ed
        path = os.path.abspath(n["path"])
        m = next((x for x in ed.project.media if x.path == path), None)
        fresh = m is None
        if fresh:
            m = api._look(path)
        m = replace(m, prompt=regen.web(o["text"]) or m.prompt, origin={"order": o["key"], "kind": o["kind"], "root": o["root"], "model": o["model"]})
        f = ed.timeline.frame
        g["dur"] = min(g["dur"], (m.dur - g["src"]) // f * f)       # 프레임을 정리한 뒤의 길이를 넘지 않게
        with api._lock:
            proj, tl = ed.project, g["tl"]                          # 갈아 끼울 때는 컷 연결이 자른 앞뒤를 되돌린 타임라인
            old_ids = {c.id for _t, c in tl.clips()}
            dur0 = ed.media_dur() | {m.id: m.dur}
            tid = tl.find(g["old"] or g["p"])[0].id
            link, kept, stop = new_id("l") if m.audio else None, False, g["start"] + g["dur"]
            if g.get("twin"):
                return self._swap(g, m, fresh, n)
            if g["old"]:
                c = tl.find(g["old"])[1]
                snd = [(t.id, x) for t, x in tl.clips() if t.kind == "audio" and x.link and x.link == c.link and x.media == c.media]
                tl = ops.delete_clips(tl, [c.id] + ([x.id for _t, x in snd] if m.audio else []), linked=False)
                if snd and not m.audio:                             # 새 영상에 소리가 없으면 원래 소리를 두고 새 영상과 묶는다 (새 영상보다 길면 끝만 자름)
                    kept, link, mine = True, new_id("l"), {x.id for _t, x in snd}
                    tl = replace(tl, tracks=tuple(replace(t, clips=tuple(replace(x, link=link, dur=max(f, min(x.end, stop) - x.start)) if x.id in mine else x for x in t.clips)) for t in tl.tracks))
            else:
                if g["ca"]:
                    tl = ops.trim(tl, g["p"], "out", tl.find(g["p"])[1].end - g["ca"], media_dur=dur0)
                if g["cb"]:
                    tl = ops.trim(tl, g["q"], "in", tl.find(g["q"])[1].start + g["cb"], media_dur=dur0)
                snd = [(t.id, x) for t, x in tl.clips() if t.kind == "audio" and x.link and x.link in (tl.find(g["p"])[1].link, tl.find(g["q"])[1].link)]
            aid = snd[0][0] if snd else tl.first("audio").id
            d = g["dur"] - g["room"]
            if d:
                tl = self._slide(tl, g["start"] + g["room"], d)
            cid = new_id("c")
            tl = ops.place(tl, tid, Clip(cid, g["start"], g["dur"], media=m.id, src_in=g["src"], link=link))
            quiet = False
            if m.audio:
                tr = tl.track(aid)                                  # 옆 컷의 소리가 넘어와 있으면 그 사이만큼만
                lo = max([x.end for x in tr.clips if x.start < g["start"] + g["dur"] // 2 and x.end > g["start"]] + [g["start"]])
                hi = min([x.start for x in tr.clips if x.end > g["start"] + g["dur"] // 2 and x.start < g["start"] + g["dur"]] + [g["start"] + g["dur"]])
                if hi - lo >= f and not tr.lock:
                    tl = ops.place(tl, aid, Clip(new_id("c"), lo, hi - lo, media=m.id, src_in=g["src"] + lo - g["start"], link=link))
                else:
                    quiet = True
            tl = ops.pack(tl)
            ops.check(tl, dur0)
            media_ = proj.media + (m,) if fresh else tuple(m if x.id == m.id else x for x in proj.media)
            ed.history.commit(replace(proj, media=media_, timeline=tl), DONE)
            api._seams.watch_import(ed.project, old_ids)             # 새로 생긴 이음매는 컷 체크리스트에 (영상을 불러올 때와 같게)
        self._keep(n)
        if n.get("take"):
            for x in api._takes.of(o["root"]):
                x["placed"] = x["id"] == n["take"]
            api._takes._save()
        t = self.tidy()
        api._log.info("연결 컷 넣기: %s · %.2f초 · 앞뒤에서 %.2f/%.2f초 덜어 냄 · 길이 변화 %.2f초 · 폴더 %s", o["kind"], g["dur"] / TPS, g["ca"] / TPS, g["cb"] / TPS, d / TPS, t)
        say = ["타임라인에 넣었습니다 (되돌리기: Ctrl+Z)"]
        if kept:
            say.append("새 영상에 소리가 없어 원래 소리를 그대로 두었습니다")
        if quiet:
            say.append("소리를 놓을 자리가 없어 영상만 넣었습니다")
        if t["n"]:
            say.append("폴더를 휴지통으로 보내지 못했습니다. 폴더는 그대로 있습니다" if not t["ok"] else "NFC가 만든 첨부 파일은 휴지통으로 보냈고, 직접 넣으신 파일은 폴더에 남겨 두었습니다" if t["left"] else "모아 둔 폴더는 휴지통으로 보냈습니다")
        self.o = None
        return {"say": say, "clip": cid, "fresh": m if fresh else None, "at": g["start"]}

    def _swap(self, g, m, fresh, n):
        """초안을 같은 영상의 고화질로: 자리·길이·이음새는 그대로 두고 소재만 바꾼 뒤, 이음새 화면을 새 화질로 다시 만든다."""
        o, api = self.o, self.api
        ed = api._ed
        proj, tl = ed.project, ed.timeline
        c = tl.find(g["old"])[1]
        f = tl.frame
        was = c.media

        def change(x):
            if x.media != was or not (x.id == c.id or (c.link and x.link == c.link)):
                return x
            if x.id != c.id and not m.audio:
                return x
            return replace(x, media=m.id, dur=min(x.dur, max(f, (m.dur - x.src_in) // f * f)))
        tl = replace(tl, tracks=tuple(replace(t, clips=tuple(change(x) for x in t.clips)) for t in tl.tracks))
        ops.check(tl, ed.media_dur() | {m.id: m.dur})
        mk = "swap-" + new_id("m")
        media_ = proj.media + (m,) if fresh else tuple(m if x.id == m.id else x for x in proj.media)
        ed.history.commit(replace(proj, media=media_, timeline=tl), DONE, merge=mk)
        k = api._seams.renew([(s.left, s.right) for s in tl.seams if s.kind == "nfc" and c.id in (s.left, s.right)], mk)
        self._keep(n)
        if n.get("take"):
            for x in api._takes.of(o["root"]):
                x["placed"] = x["id"] == n["take"]
            api._takes._save()
        t = self.tidy()
        api._log.info("초안을 고화질로 바꿈: %s → %s · 다시 만들 이음새 %d곳", was, m.name if hasattr(m, "name") else m.id, k)
        say = ["고화질로 바꿨습니다 (되돌리기: Ctrl+Z)"] + ([f"이음새 {k}곳은 고르신 방법 그대로 새 화질로 다시 만들고 있습니다"] if k else [])
        if t["n"] and not t["left"] and t["ok"]:
            say.append("모아 둔 폴더는 휴지통으로 보냈습니다")
        self.o = None
        return {"say": say, "clip": c.id, "fresh": m if fresh else None, "at": c.start}

    @staticmethod
    def _slide(tl, t, d):
        """t부터 시작하는 것을 모두 d만큼 민다 (잠긴 트랙 제외). 당길 때 앞에서 넘어온 클립에 막히면:
        영상과 묶인 소리 트랙은 넘어온 쪽을 그만큼 줄이고(뒤의 입 모양이 어긋나지 않게), 음악 같은 따로 노는 트랙은 닿는 데까지만 당긴다."""
        if d >= 0:
            return ops._shift_after(tl, t, d)
        out = []
        for tr in tl.tracks:
            back = [c for c in tr.clips if c.start >= t]
            if tr.lock or not back:
                out.append(tr)
                continue
            front, k, first = [c for c in tr.clips if c.start < t], d, back[0].start
            if front and front[-1].end > first + d:
                if any(c.link for c in back) and front[-1].start < first + d:
                    front[-1] = replace(front[-1], dur=first + d - front[-1].start)
                else:
                    k = min(0, max(d, front[-1].end - first))
            out.append(replace(tr, clips=tuple(front + [replace(c, start=c.start + k) for c in back])))
        return ops._no_overlap(ops._set_tracks(tl, out))

    # ── 성공한 프롬프트 (내 PC에만) ──
    def _good(self):
        return os.path.join(self._dir(), "good.jsonl")

    def goods(self):
        out = []
        try:
            st = os.stat(self._good())
            if self._goods and self._goods[0] == (st.st_mtime_ns, st.st_size):
                return list(self._goods[1])
            with open(self._good(), encoding="utf-8") as f:
                for ln in f:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
            self._goods = ((st.st_mtime_ns, st.st_size), out)
        except OSError:
            pass
        return list(out)

    def _write(self, rows):
        try:
            os.makedirs(self._dir(), exist_ok=True)
            with open(self._good() + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
            os.replace(self._good() + ".tmp", self._good())
        except OSError:
            self.api._log.warning("성공한 프롬프트를 저장하지 못했습니다")

    def _keep(self, n):
        """'완료'한 프롬프트 한 줄 (파일 이름·경로 없음). 같은 컷을 다시 만들어 넣으면 새것만 남긴다."""
        o, j = self.o, n["join"] or {}
        if not o["text"].strip():
            self.past, self.next_ = self.past + [None], []          # 되돌리기 순서가 어긋나지 않게 자리만
            return
        row = {"at": time.strftime("%Y-%m-%d %H:%M"), "id": o["root"], "kind": o["kind"], "model": regen.MODELS[o["model"]]["name"], "method": regen.METHODS[regen.method(o)][0], "sec": o["sec"], "res": o["res"], "ratio": o["ratio"],
               "how": o["how"], "refs": [f"{x['token']} {x['title']}" for x in regen.items(o)], "defects": sorted({d["code"] for d in o["defects"] if d["on"]}), "action": o["action"], "qa": o["qa"],
               "join": {k: j[k] for k in ("st", "s", "dx", "dy", "cut") if k in j} or None, "dict": o["used"], "must": o["must"], "prompt": regen.web(o["text"])}
        desk = getattr(self.api, "_takes", None)
        if desk:
            desk.passed(o["root"], o["pick"])
            x = next((x for x in desk.of(o["root"]) if x["id"] == o["pick"]), None)
            did = (x or {}).get("trace", {}) and x["trace"].get("draft")
            if did:                                                 # 교훈 초안대로 고친 글로 만든 영상을 넣었다
                self.api._dict.drafts.worked(did)
        rows, x = self.goods(), None
        if self.api._records.on("prompt"):
            x = {"row": row, "old": next((r for r in rows if r.get("id") == row["id"]), None), "hit": True}
            self._write([r for r in rows if r.get("id") != row["id"]] + [row])
        self.past, self.next_ = self.past + [x], []

    # ── 넣지 않은 영상의 기록 (중간본 59-2, 내 PC에만): 무엇이 통하지 않았는지도 남겨야 다음에 나아진다 ──
    TRIES = 500

    def _try_p(self):
        return os.path.join(self._dir(), "tries.jsonl")

    def tries(self):
        out = []
        try:
            with open(self._try_p(), encoding="utf-8") as f:
                for ln in f:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
        except OSError:
            pass
        return out

    def clear_tries(self):
        if os.path.exists(self._try_p()):
            os.remove(self._try_p())
        self.api._dict.drafts.clear()

    def trace(self):
        """영상을 만들 때의 바탕 (파일 이름·경로 없음): 어떤 글로, 사전의 무엇을 참고해 만들었는지."""
        o = self._need()
        return {"kind": o["kind"], "model": regen.MODELS[o["model"]]["name"], "method": regen.METHODS[regen.method(o)][0], "sec": o["sec"], "res": o["res"], "how": o["how"], "action": o["action"],
                "fixes": regenscan.lines(o["fixes"]), "dict": o["used"], "must": o["must"], "prompt": regen.web(o["text"]), "draft": (o["mend"] or {}).get("draft", "")}

    def blame(self, tid, why, note=""):
        """만든 영상이 마음에 안 드는 이유를 그 영상에 붙인다."""
        r = self.api._takes.row(tid)
        r["why_not"] = {"codes": regenwhy.codes(why), "note": " ".join(str(note or "").split())[:200]}
        self.note_try(r, r.get("logged") or "blame")
        self.api._takes._save()
        return r

    def note_try(self, r, st):
        """넣지 않은 영상 하나. st: other(다른 것을 골라 넣음) · drop(목록에서 뺌) · refused(내용 때문에 거부됨) · blame(이유만 남김). 같은 영상은 한 줄로 고쳐 쓴다. → 적었는지"""
        more = {k: r[k] for k in ("why_not", "judge") if r.get(k)}
        if not r.get("trace") or not self.api._records.on("prompt") or (r.get("logged") == st and r.get("logged_more") == more):
            return False
        r["logged"], r["logged_more"] = st, more
        try:
            os.makedirs(self._dir(), exist_ok=True)
            rows = [x for x in self.tries() if x.get("take") != r["id"] or not r["id"]][-(self.TRIES - 1):] + [{"at": time.strftime("%Y-%m-%d %H:%M"), "id": r["root"], "take": r["id"], "st": st, **more, **r["trace"]}]
            with open(self._try_p() + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
            os.replace(self._try_p() + ".tmp", self._try_p())
        except OSError:
            self.api._log.warning("넣지 않은 영상의 기록을 저장하지 못했습니다")
        return True

    def after_undo(self, label, redo=False):
        """'연결 컷 넣기'를 되돌리면 그 프롬프트를 성공 목록에서 빼고, 다시 하면 되돌려 놓는다. 그사이 사용자가 지운 것은 되살리지 않는다."""
        if label != DONE:
            return
        a, b = (self.next_, self.past) if redo else (self.past, self.next_)
        if not a:
            return
        x = a.pop()
        b.append(x)
        if not x:                                                   # 기록을 꺼 두었을 때 넣은 것
            return
        rows, out, new = self.goods(), *((x["old"], x["row"]) if redo else (x["row"], x["old"]))
        if redo and not x["hit"]:
            return
        if not redo:
            x["hit"] = out in rows
            if not x["hit"]:
                return
        self._write([r for r in rows if r != out] + ([new] if new else []))

    def goods_text(self):
        """성공한 프롬프트 모두를 글 하나로 (사전 업데이트에 쓰기 좋게)."""
        rows = self.goods()
        if not rows:
            raise ValueError("아직 '완료'한 프롬프트가 없습니다")
        out = [f"NO FRAME CAT — 성공한 프롬프트 {len(rows)}개", ""]
        for i, x in enumerate(rows, 1):
            out += ["=" * 60, f"{i}. {'두 컷 사이 연결 컷' if x['kind'] == 'link' else '다시 만든 컷'} · {x['at']}", f"모델: {x['model']} · {x['method']} · {x['sec']}초 · {x['res']} · {x['ratio']}",
                    "첨부: " + " / ".join(x["refs"])] + ([f"일어날 일: {x['action']}"] if x.get("action") else []) + [f"정한 것: {q['q']} → {q['a']}" for q in x.get("qa") or []] + ["", x["prompt"], ""]
        return "\n".join(out)

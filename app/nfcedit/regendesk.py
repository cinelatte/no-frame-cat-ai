"""연결 컷 생성 일감 (중간본 53): 다시 만들 컷(또는 두 컷 사이)의 첨부 파일을 꺼내 폴더에 모으고, 프롬프트를 쓰고, 새로 만든 영상이 앞 컷과 맞는지 잰다.

- 생성은 사용자가 Higgsfield에서 직접 한다. 여기서는 준비와 확인만 한다. 타임라인은 바꾸지 않는다.
- 첨부는 색을 맞추기 전 원본 화면이다 (생성 모델이 본 그 화면이어야 이어진다). 색은 새 영상을 넣은 뒤 컷 연결이 맞춘다.
- 컷마다 자료 폴더 orders/<열쇠>.json 에 기억하고, 결과 기록은 orders/log.jsonl 한 줄씩 (내 PC에만. 파일 이름은 적지 않는다).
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

import cv2
import numpy as np

from nfcore.time import TPS

from . import aiapi, gencheck, media, prep, regen, seamfit, seamkind

LABEL = "연결 컷 프롬프트"
FPS = 24
PREV_MAX = 10.0          # 이어 만들 원본으로 넣는 앞 컷의 길이 (초). 넘으면 끝에서 이만큼
KEEP_MIN = 1.0           # 연결 컷 자리를 내느라 자를 때 컷마다 남길 길이 (초)
SAVE = ("model", "sec", "res", "sound", "before", "after", "prompt", "action", "sheets", "off", "room", "text", "how", "about", "ask", "drafts")
FIT_W = 640
FIT_OK = (.008, .006)    # 맞음: 크기 ±0.8%, 위치 0.6%(화면 너비)
FIT_SEARCH = 1.5         # 튀면 앞에서 이만큼 안에서 맞는 자리를 찾는다 (초)
_OURS = re.compile(r"^(이미지|동영상) \d+\.(png|jpe?g|webp|mp4)$", re.I)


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
        out.append(f"{'오른쪽' if dx > 0 else '왼쪽'}{' 아래' if dy > .3 else ' 위' if dy < -.3 else ''}로 {np.hypot(dx, dy):.1f}%" if abs(dx) >= .3 else f"{'아래' if dy > 0 else '위'}로 {abs(dy):.1f}%")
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


def clean(name):
    """폴더 이름에 쓸 수 있는 글자만."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w .\-]", " ", name)).strip(" .")[:60] or "컷"


def _jpg(f, edge, q=86):
    raw = aiapi.make_image(f, edge, q)[0]
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode()


class OrderDesk:
    def __init__(self, api):
        self.api = api
        self.o = None                # 지금 열린 것 (regen의 o + 저장하지 않는 것들)
        self._lock = threading.RLock()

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
        cs = []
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
            if self._touch(tl, by, prev)[1] is not nxt:
                raise ValueError("서로 맞닿아 있는 두 컷 사이에만 연결 컷을 만들 수 있습니다")
        P, N = (self._side(x, by) if x else None for x in (prev, nxt))
        size = (now or P)["size"]
        g = np.gcd(*size)
        ratio = f"{size[0] // g}:{size[1] // g}"
        near = [("16:9", 16 / 9), ("9:16", 9 / 16), ("21:9", 21 / 9), ("4:3", 4 / 3), ("3:4", 3 / 4), ("1:1", 1.0)]
        ratio = min(near, key=lambda r: abs(np.log(r[1] / (size[0] / size[1]))))[0] if ratio not in dict(near) else ratio
        sigs = [now["sig"], f"{now['a']:.2f}", f"{now['b']:.2f}"] if now else [P["sig"], N["sig"]]
        key = hashlib.sha1("|".join([kind, *sigs]).encode()).hexdigest()[:16]
        need = now["b"] - now["a"] if now else None
        o = {"kind": kind, "key": key, "ratio": ratio, "need": need, "now": now, "prev": P, "next": N, "auto": [before, after], "before": before, "after": after,
             "model": "seedance", "res": "480p", "sound": True, "prompt": (now or P)["prompt"] or "", "action": "", "sheets": [], "off": [], "room": "keep",
             "text": "", "how": "", "about": "", "ask": [], "drafts": [], "cuts": 0, "new": None, "folder": ""}
        o["sec"] = regen.ask_sec("seedance", need or 4)
        o["defects"] = self._defects(ids[0]) if now else []
        try:
            with open(os.path.join(self._dir(), key + ".json"), encoding="utf-8") as f:
                d = json.load(f)
            o.update({k: d[k] for k in SAVE if k in d})
            o["sheets"] = [s for s in o["sheets"] if os.path.exists(s.get("path", ""))]
            if not P:
                o["before"] = "none"
            if not N:
                o["after"] = "none"
        except (OSError, ValueError):
            pass
        for d in o["defects"]:
            d["on"] = d["id"] not in o["off"]
        if now:
            try:
                o["cuts"] = len(gencheck.cuts_of(self._small(now)))
            except ValueError:
                pass
        with self._lock:
            self.o = o
        self.api._log.info("연결 컷 생성 열기: %s · 앞 %s · 뒤 %s · 결함 %d", kind, before, after, len(o["defects"]))
        return self.view()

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

    # ── 자리 ──
    def _cuts(self, o):
        """연결 컷: (앞 컷에서 잘라 낼 초, 뒤 컷에서 잘라 낼 초). 전체 길이를 지키려면 새 영상 길이만큼 앞뒤에서 덜어 낸다."""
        if o["kind"] != "link" or o["room"] != "keep":
            return 0.0, 0.0
        la, lb = (max(0.0, x["b"] - x["a"] - KEEP_MIN) for x in (o["prev"], o["next"]))
        a = min(o["sec"] / 2, la)
        b = min(o["sec"] - a, lb)
        a = min(o["sec"] - b, la)
        a, b = (round(x * FPS) / FPS for x in (a, b))
        return (a, b) if a + b >= o["sec"] - 1.5 / FPS else (0.0, 0.0)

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
        usd = sum(aiapi.price(pv, api._feat_model("order", pv), *regen.SIZE) for pv in (["claude", "openai"] if use == "both" else [use]) if (api._settings.get(pv) or {}).get("on"))
        return {"on": True, "why": "", "usd": round(usd, 3)}

    def view(self):
        o = self._need()
        m = regen.method(o)
        ca, cb = self._cuts(o)
        its = [{k: x[k] for k in ("id", "kind", "token", "title", "take", "leave")} | ({"sheet": x["sheet"]} if "sheet" in x else {}) for x in regen.items(o)]
        for x in its:
            if x["id"] == "prev":
                a, b = self._span(o)
                x["note"] = f"{b - a:.1f}초" + (f" (끝 {PREV_MAX:.0f}초만)" if a > o["prev"]["a"] else " 전체" if not ca else "")
            elif "sheet" in x:
                x["note"] = o["sheets"][x["sheet"]]["name"]
        start_bad = bool(o["now"]) and m != "extend" and not regen.cont(o, "before") and any(d["on"] and d["at"] < .15 for d in o["defects"])
        notes = regen.notes(o, o["need"], start_bad)
        place = ""
        if o["kind"] == "link":
            if ca or cb:
                place = f"앞 컷 끝 {ca:.1f}초와 뒤 컷 시작 {cb:.1f}초 자리에 들어갑니다. 전체 길이는 그대로입니다."
            else:
                place = f"두 컷 사이에 끼워 넣습니다. 전체 길이가 {o['sec']}초 늘어납니다." + (" (컷이 짧아 자리를 덜어 낼 수 없습니다)" if o["room"] == "keep" else "")
        md = regen.MODELS[o["model"]]
        name = o["now"]["name"] if o["now"] else f"{o['prev']['name']} → {o['next']['name']}"
        return {"kind": o["kind"], "name": name, "prev": o["prev"] and o["prev"]["name"], "next": o["next"] and o["next"]["name"], "need": o["need"],
                "models": [[k, v["name"]] for k, v in regen.MODELS.items()], "model": o["model"], "res": o["res"], "ress": md["res"], "secs": [md["min"], md["max"]], "sec": o["sec"],
                "can_sound": md["sound"], "sound": o["sound"], "ratio": o["ratio"], "before": o["before"], "after": o["after"], "auto": o["auto"], "room": o["room"], "place": place, "cut": [ca, cb],
                "method": regen.METHODS[m][0], "method_why": regen.METHODS[m][1] if m != "frames" or regen.cont(o, "before") else "이 컷의 첫 화면에서 시작합니다.",
                "items": its, "sheets": [{"name": s["name"], "who": s.get("who", "")} for s in o["sheets"]], "sheet_ok": m != "frames", "notes": notes,
                "defects": o["defects"], "prompt": o["prompt"], "action": o["action"], "text": o["text"], "how": o["how"], "about": o["about"], "ask": o["ask"],
                "drafts": [d["who"] for d in o["drafts"]], "check": regen.check(o["text"], o), "left": regen.leftovers(o["text"]), "ai": self.ai_info(), "new": o["new"], "folder": o["folder"], "tries": self.tries(), "saved": bool(self.api._ed.path)}

    def picture(self, iid):
        """첨부의 작은 그림. 앞 컷 영상은 마지막 화면."""
        o = self._need()
        if iid.startswith("sheet"):
            f = cv2.imdecode(np.fromfile(o["sheets"][int(iid[5:])]["path"], np.uint8), cv2.IMREAD_COLOR)
            if f is None:
                raise ValueError("이미지를 열지 못했습니다")
            return _jpg(f, 480)
        s, t = self._shot(o, iid)
        return _jpg(still(s["path"], s["size"], t, min(480, s["size"][0]) // 2 * 2), 480)

    # ── 고치기 ──
    def set(self, vals):
        o = self._need()
        with self._lock:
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
                o["room"] = vals["room"]
            for k in ("prompt", "action"):
                if k in vals:
                    o[k] = str(vals[k])[:20000]
            if "defect" in vals:
                i, on = vals["defect"]
                o["off"] = [x for x in o["off"] if x != i] + ([] if on else [i])
                for d in o["defects"]:
                    d["on"] = d["id"] not in o["off"]
            if "who" in vals:
                i, w = vals["who"]
                o["sheets"][int(i)]["who"] = str(w).strip()[:30]
            if "drop" in vals:
                o["sheets"].pop(int(vals["drop"]))
            if "swap" in vals:                                     # 원래 첨부 → 이번 첨부 번호
                old, new = vals["swap"]
                if new in {x["token"] for x in regen.items(o)}:
                    o["text"] = regen.swap(o["text"], old, new)
            if "text" in vals:
                o["text"] = str(vals["text"])[:30000]
                o["how"] = vals.get("how") or o["how"] or "hand"
            self._store()
        return self.view()

    def sheet(self, path):
        """캐릭터 시트(이미지) 더하기."""
        o = self._need()
        f = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if f is None:
            raise ValueError("이미지를 열지 못했습니다")
        h, w = f.shape[:2]
        if w / h < .4:
            raise ValueError("세로로 너무 긴 이미지는 Higgsfield에 올라가지 않습니다 (가로가 세로의 0.4배 이상이어야 합니다)")
        if len(o["sheets"]) >= regen.SHEET_MAX:
            raise ValueError(f"캐릭터 시트는 {regen.SHEET_MAX}장까지 넣을 수 있습니다")
        if any(s["path"] == path for s in o["sheets"]):
            raise ValueError("이미 넣은 이미지입니다")
        o["sheets"].append({"path": path, "name": os.path.basename(path), "who": ""})
        self._store()
        return self.view()

    # ── 프롬프트 ──
    def _put(self, text, how, about="", ask=()):
        o = self._need()
        o.update(text=text, how=how, about=about, ask=list(ask))
        self._store()
        return self.view()

    def base(self):
        o = self._need()
        o["drafts"] = []
        return self._put(regen.base(o), "base")

    def refit(self):
        o = self._need()
        o["text"] = regen.refit(o["text"], o)
        self._store()
        return self.view()

    def draft(self, i):
        d = self._need()["drafts"][int(i)]
        return self._put(d["prompt"], d["who"], d["about"], d["ask"])

    def parts(self):
        """AI에게 보낼 글과 작은 화면들 (파일 이름·경로 없음)."""
        o = self._need()
        out = [regen.brief(o, o["need"])]

        def add(label, s, t):
            out.append(label)
            out.append(aiapi.make_image(still(s["path"], s["size"], t, min(1280, s["size"][0]) // 2 * 2), 768))
        for x in regen.items(o):
            if x["id"] in ("prev", "prevlast", "nextfirst", "first"):
                add(f"{x['token']}{'의 마지막 화면' if x['id'] == 'prev' else ''} ({x['title']})", *self._shot(o, x["id"]))
        if o["now"]:
            a, b = o["now"]["a"], o["now"]["b"]
            for r in (.25, .55, .85):
                add(f"지금 컷 {(b - a) * r:.1f}초 (다시 만들 화면 — 결함이 있을 수 있음)", o["now"], a + (b - a) * r)
        return out

    def ai(self):
        """AI로 쓰기. 검사에서 고칠 것이 남으면 그것만 알려 한 번 더 고쳐 쓰게 한다."""
        o = self._need()
        i = self.ai_info()
        if not i["on"]:
            raise ValueError(i["why"])
        parts, usd, got = self.parts(), 0.0, []
        for r in self._ask(parts):
            usd += r.get("usd") or 0
            try:
                got.append(dict(regen.read(r["text"]), who=r["who"]))
            except aiapi.AIError:
                self.api._log.warning("연결 컷 생성: 답을 읽지 못함 (%s)", r["who"])
        if not got:
            raise ValueError("AI의 답을 읽지 못했습니다")
        for g in got:
            g["prompt"] = regen.refit(g["prompt"], o)
            bad = [c for c in regen.check(g["prompt"], o) if c["lv"] == "bad"]
            if bad:
                more = parts + ["방금 쓴 프롬프트\n" + g["prompt"], "프로그램이 검사해서 찾은 고칠 점\n" + "\n".join(f"- {c['t']}" + (f" ({c['hit']})" if c["hit"] else "") for c in bad) + "\n이것만 고쳐 같은 형식으로 다시 답해 주세요."]
                for r in self._ask(more, g["who"]):
                    usd += r.get("usd") or 0
                    try:
                        n = regen.read(r["text"])
                        n["prompt"] = regen.refit(n["prompt"], o)
                        if len([c for c in regen.check(n["prompt"], o) if c["lv"] == "bad"]) < len(bad):
                            g.update(n)
                    except aiapi.AIError:
                        pass
        if self.o is not o:
            raise ValueError("창을 닫아 답을 쓰지 않았습니다")
        o["drafts"] = got if len(got) > 1 else []
        self.api._log.info("연결 컷 생성 AI: %s · %s초 · 약 $%.3f", regen.method(o), o["sec"], usd)
        return dict(self._put(got[0]["prompt"], got[0]["who"], got[0]["about"], got[0]["ask"]), usd=round(usd, 4))

    def _ask(self, parts, only=None):
        api, done, box = self.api, threading.Event(), {}

        def run(ctx):
            try:
                box["rs"] = api.ai_ask(LABEL, "", max_tokens=3500, system=regen.SYS, ctx=ctx, parts=parts, schema=regen.SCHEMA, feature="order", only=only)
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
        return regen.handoff(o, o["need"]) if form == "ask" else (regen.mcp if form == "mcp" else regen.web)(o["text"])

    # ── 폴더 만들기 ──
    def _root(self):
        p = self.api._ed.path
        if p:
            return os.path.join(os.path.dirname(p), clean(os.path.splitext(os.path.basename(p))[0]) + "_연결컷")
        s = self.o["now"] or self.o["prev"]
        return os.path.join(os.path.dirname(os.path.abspath(s["path"])), "NFC_연결컷")

    def make(self):
        """첨부 파일·프롬프트·첨부 목록을 폴더 하나에. → 파일마다 확인한 것."""
        o = self._need()
        bad = [c for c in regen.check(o["text"], o) if c["lv"] == "bad"]
        if not o["text"].strip():
            raise ValueError("프롬프트가 비어 있습니다")
        name = o["now"]["name"] if o["now"] else f"{o['prev']['name']} - {o['next']['name']} 사이"
        root = self._root()
        d = os.path.join(root, clean(name), regen.MODELS[o["model"]]["name"])
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            raise ValueError("이 자리에 폴더를 만들 수 없습니다: " + root) from None
        for f in os.listdir(d):
            if _OURS.match(f):                                      # 지난번에 만든 첨부가 남아 번호가 섞이지 않게
                os.remove(os.path.join(d, f))
        rows, lst = [], ["첨부 목록 (이 순서대로 넣습니다)", ""]
        for x in regen.items(o):
            out, info, ok = self._file(o, x, d)
            rows.append({"token": x["token"], "file": os.path.basename(out), "info": info, "ok": ok})
            lst += [f"{x['token']}  ←  {os.path.basename(out)}", f"  무엇: {x['title']}", f"  가져올 것: {x['take']}", f"  가져오지 않을 것: {x['leave']}", ""]
        md = regen.MODELS[o["model"]]
        lst += [f"만드는 방법: {md['name']} · {regen.METHODS[regen.method(o)][0]}", f"길이 {o['sec']}초 · 해상도 {o['res']} · 화면비 {o['ratio']}" + (f" · 소리 {'켬' if o['sound'] else '끔'}" if md["sound"] else "")]
        for f, t in (("프롬프트.txt", regen.web(o["text"]) + "\n"), ("첨부 목록.txt", "\n".join(lst) + "\n")):
            with open(os.path.join(d, f), "w", encoding="utf-8-sig") as h:
                h.write(t)
        o["folder"] = d
        self.api._log.info("연결 컷 생성 폴더: 첨부 %d개 · 확인 %s", len(rows), all(r["ok"] for r in rows))
        return {"folder": d, "files": rows, "bad": len(bad), "beside": bool(self.api._ed.path)}

    def _file(self, o, x, d):
        """첨부 하나를 만들고 원래 화면과 같은지 확인 → (경로, 설명, 맞음)."""
        if "sheet" in x:
            src = o["sheets"][x["sheet"]]["path"]
            out = os.path.join(d, x["token"][1:] + os.path.splitext(src)[1].lower())
            shutil.copyfile(src, out)
            f = cv2.imdecode(np.fromfile(out, np.uint8), cv2.IMREAD_COLOR)
            return out, f"{f.shape[1]}×{f.shape[0]} · 원본 그대로", True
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
    def check_new(self, path):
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
            say = {"same": ("ok", "첫 화면이 앞 컷의 마지막 화면과 맞습니다"), "fix": ("warn", f"첫 화면이 앞 컷보다 {j['say']} 시작합니다. 타임라인에 넣고 컷 연결을 하면 '크기·위치 고정'으로 맞출 수 있는 정도입니다"),
                   "jump": ("bad", f"첫 화면이 튑니다: 앞 컷보다 {j['say']}"), "unknown": ("bad", "첫 화면이 앞 컷과 너무 달라 견줄 수 없습니다. 이어진 영상이 아닌 것 같습니다")}[j["st"]]
            rows.append(say)
            if j["cut"]:
                rows.append(("fix", f"앞의 {j['cut'] / FPS:.2f}초({j['cut']}장)를 잘라 내면 크기와 위치가 맞습니다. 그사이 움직인 팔이나 몸은 이어 보고 확인하셔야 합니다"))
            elif j["st"] == "jump":
                rows.append(("bad", f"앞 {FIT_SEARCH}초 안에서 맞는 자리를 찾지 못했습니다. 다시 만드는 편이 낫습니다"))
        if regen.cont(o, "after") and o["next"]:
            s, t = self._shot(o, "nextfirst")
            b = still(s["path"], s["size"], t, FIT_W)
            a = last_of(path, m.size, FIT_W)
            a = cv2.resize(a, b.shape[1::-1], interpolation=cv2.INTER_AREA) if a.shape != b.shape else a
            j = out["end"] = fit(a, [b])
            j["img"] = [_jpg(a, 480), _jpg(b, 480)]
            rows.append({"same": ("ok", "마지막 화면이 뒤 컷의 첫 화면과 맞습니다"), "fix": ("warn", f"마지막 화면에서 뒤 컷으로 넘어갈 때 {j['say']} 어긋납니다. 컷 연결의 '크기·위치 고정'으로 맞출 수 있는 정도입니다"),
                         "jump": ("bad", f"마지막 화면에서 뒤 컷으로 넘어갈 때 튑니다 ({j['say']})"), "unknown": ("bad", "마지막 화면이 뒤 컷의 첫 화면과 너무 다릅니다")}[j["st"]])
        if o["need"]:
            left = dur - ((out["join"] or {}).get("cut") or 0) / FPS
            rows.append(("ok", f"길이 {dur:.1f}초 — 필요한 {o['need']:.1f}초를 채웁니다") if left >= o["need"] - regen.SLACK else ("bad", f"길이가 모자랍니다: 쓸 수 있는 {left:.1f}초, 필요한 {o['need']:.1f}초"))
        out["rows"] = [{"lv": a, "t": b} for a, b in rows]
        o["new"] = dict(out, said="")
        self.api._log.info("새 영상 확인: %s", {k: (out[k] or {}).get("st") for k in ("join", "end")})
        return self.view()

    # ── 결과 기록 ──
    def _log_file(self):
        return os.path.join(self._dir(), "log.jsonl")

    def tries(self):
        """이 컷으로 지금까지 기록한 결과 {"n", "good"}."""
        n = good = 0
        try:
            with open(self._log_file(), encoding="utf-8") as f:
                for ln in f:
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if d.get("id") == self.o["key"]:
                        n, good = n + 1, good + (d.get("say") == "good")
        except OSError:
            pass
        return {"n": n, "good": good}

    def verdict(self, say):
        """쓸 만함(good) / 다시(again). 프롬프트와 잰 값만 남긴다 (파일 이름·경로 없음)."""
        o = self._need()
        if say not in ("good", "again") or not o["new"]:
            raise ValueError("먼저 새 영상을 넣어 주세요")
        if o["new"]["said"]:
            raise ValueError("이 영상은 이미 기록했습니다")
        j = o["new"]["join"] or {}
        row = {"at": time.strftime("%Y-%m-%d %H:%M"), "id": o["key"], "try": self.tries()["n"] + 1, "say": say, "kind": o["kind"], "model": o["model"], "method": regen.method(o), "sec": o["sec"], "res": o["res"],
               "how": o["how"], "defects": sorted({d["code"] for d in o["defects"] if d["on"]}), "join": {k: j[k] for k in ("st", "s", "dx", "dy", "cut") if k in j} or None, "prompt": regen.web(o["text"])}
        try:
            os.makedirs(self._dir(), exist_ok=True)
            with open(self._log_file(), "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            raise ValueError("기록을 저장하지 못했습니다") from None
        o["new"]["said"] = say
        return self.view()

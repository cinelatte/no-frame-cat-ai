"""생성 결함 찾기 일감 (중간본 50): 버튼을 눌렀을 때만, 고른 컷(또는 전체)을 AI에게 보여 주고 찾은 것을 모아 둔다.

- 자동으로 돌지 않고, 찾은 것을 자동으로 고치지도 않는다. 묻는 글·화면은 gencheck.py.
- 원본 화면을 본다 (색 맞춤·확대 전). 결과는 소재의 시간으로 남겨서, 나중에 자르거나 나누어도 다시 묻지 않는다.
- 결과는 캐시 폴더의 gen/ 에 소재마다 한 파일 (장면·파일 이름·키 없음).
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import threading

import numpy as np

from nfcore import punch
from nfcore.time import TPS

from . import aiapi, gencheck as gc, media, prep

LABEL = "생성 결함 찾기"
SHORT = .4               # 이보다 짧은 컷은 볼 것이 없다 (초)
SLACK = .1               # 이미 본 구간보다 이만큼 넓어진 것은 다시 보지 않는다
HIDE_MAX = 1.35          # '확대해서 가리기'로 권할 가장 큰 배율
FPS = 24


def grab(path, size, times, a):
    """소재의 a초부터 times의 화면들 [(초, 화면)] — 한 번만 풀어서 꺼낸다. 큰 영상은 1080으로."""
    if not times:
        return []
    lo = max(0.0, a - .02)
    idx = sorted({max(0, int(round((t - lo) * FPS))) for t in times})
    w = min(1920, size[0]) // 2 * 2
    h = int(round(size[1] * w / size[0])) // 2 * 2
    sel = "+".join(f"eq(n\\,{i})" for i in idx)
    r = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-ss", f"{lo:.4f}", "-t", f"{max(times) - lo + .3:.3f}", "-i", path, "-an", "-vf",
                        f"fps={FPS},select='{sel}',scale={w}:{h}:flags=area", "-fps_mode", "passthrough", "-frames:v", str(len(idx)),
                        "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, **prep.NOWIN)
    n = len(r.stdout) // (w * h * 3)
    fs = np.frombuffer(r.stdout[:n * w * h * 3], np.uint8).reshape(n, h, w, 3)
    return [(round(lo + i / FPS, 2), f) for i, f in zip(idx, fs)]


def small(path, a, b):
    """장면이 바뀌는 자리를 재려고 작게 푼 화면들 (초당 12장)."""
    r = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-ss", f"{a:.4f}", "-t", f"{b - a:.3f}", "-i", path, "-an", "-vf",
                        "fps=12,scale=96:54:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, **prep.NOWIN)
    n = len(r.stdout) // (96 * 54)
    return np.frombuffer(r.stdout[:n * 96 * 54], np.uint8).reshape(n, 54, 96)


def hide(box):
    """화면 가장자리의 결함을 화면 밖으로 밀어내는 가장 작은 확대 → (배율, 기준점 x, y) 또는 None."""
    x0, y0, x1, y1 = box
    m = .015
    rows = []
    for keep, at in ((1 - x1 - m, ("x", 1.0)), (x0 - m, ("x", 0.0)), (1 - y1 - m, ("y", 1.0)), (y0 - m, ("y", 0.0))):
        if keep > .5:
            rows.append((1 / keep, at))
    if not rows:
        return None
    z, (ax, v) = min(rows)
    if z > HIDE_MAX:
        return None
    z = max(1.02, np.ceil(z * 100) / 100)
    return round(float(z), 2), v if ax == "x" else .5, v if ax == "y" else .4


class GenDesk:
    def __init__(self, api):
        self.api = api
        self.data = {}           # 소재 sig → {"looks": [{a, b, ver, by, cuts, found: [...]}]}
        self.run = None          # {"left": {열쇠}, "n", "done", "usd", "err", "ids"}
        self.pics = {}
        self.rev = 0
        self._lock = threading.RLock()

    # ── 저장 ──
    def _file(self, sig):
        return os.path.join(self.api._cache, "gen", f"{sig}.json")

    def _load(self, sig):
        with self._lock:
            if sig not in self.data:
                try:
                    with open(self._file(sig), encoding="utf-8") as f:
                        d = json.load(f)
                    self.data[sig] = d if isinstance(d.get("looks"), list) else {"looks": []}
                except (OSError, ValueError, AttributeError):
                    self.data[sig] = {"looks": []}
            return self.data[sig]

    def _save(self, sig):
        f = self._file(sig)
        try:
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f + ".tmp", "w", encoding="utf-8") as h:
                json.dump(self.data[sig], h, ensure_ascii=False)
            os.replace(f + ".tmp", f)
        except OSError:
            self.api._log.warning("생성 결함 결과를 저장하지 못했습니다")

    # ── 대상 ──
    def clips(self, ids=None):
        """볼 수 있는 영상 컷 [(클립, 소재, a초, b초)] 타임라인 순."""
        p = self.api._ed.project
        by, out = p.media_by_id(), []
        for tr, c in p.timeline.clips():
            m = by.get(c.media)
            if tr.kind != "video" or c.kind != "media" or not m or m.kind != "video" or not m.size or ids is not None and c.id not in ids:
                continue
            a, b = c.src_in / TPS, (c.src_in + c.dur) / TPS
            if b - a >= SHORT:
                out.append((c, m, a, b))
        return sorted(out, key=lambda q: q[0].start)

    def _seen(self, m, a, b):
        """이 구간을 이미 본 결과 (없으면 None)."""
        return next((k for k in reversed(self._load(m.sig)["looks"]) if k.get("ver") == gc.VER and k["a"] <= a + SLACK and k["b"] >= b - SLACK), None)

    def _why(self):
        if not (self.api._settings.get("ai_feat") or {}).get("gen", {}).get("on", True):
            return "AI API 칸에서 '생성 결함 찾기'가 꺼져 있습니다"
        return self.api.ai_why() or ""

    def _cost(self, a, b):
        """한 컷의 예상 비용: 화면 수에 맞춘 토큰 + 다시 보기 몫."""
        n = len(gc.times(a, b))
        size = (1100 + n * (gc.IMG_TOK + gc.FACE_TOK) + gc.KEY_TOK + gc.AGAIN_TOK, gc.SIZE[1])
        use = self.api.ai_use()
        return sum(aiapi.price(pv, self.api._feat_model("gen", pv), *size)
                   for pv in (["claude", "openai"] if use == "both" else [use]) if (self.api._settings.get(pv) or {}).get("on"))

    def info(self, ids=None):
        """누르기 전에 보일 것: 컷 수, 새로 볼 컷 수, 예상 비용, 쓸 수 없는 이유."""
        why = self._why()

        def part(rows):
            new, every = {}, {}
            for c, m, a, b in rows:
                k = (m.sig, round(a, 2), round(b, 2))
                every[k] = self._cost(a, b) if not why else 0
                if not self._seen(m, a, b):
                    new[k] = every[k]
            return {"n": len(rows), "new": len(new), "usd": round(sum(new.values()), 3), "usd_all": round(sum(every.values()), 3)}
        return {"why": why, "all": part(self.clips()), "some": part(self.clips(set(ids or ())))}

    # ── 찾기 ──
    def start(self, ids=None, again=False):
        """again: 이미 본 컷도 다시 (고른 AI·모델을 바꾼 뒤에)."""
        why = self._why()
        if why:
            raise ValueError(why)
        with self._lock:
            if self.run and self.run["left"]:
                raise ValueError("이미 찾는 중입니다")
            todo = {}
            for c, m, a, b in self.clips(None if ids is None else set(ids)):
                if again or not self._seen(m, a, b):
                    todo.setdefault(f"gen:{m.sig}:{a:.2f}:{b:.2f}", (m, a, b))
            self.run = {"left": set(todo), "n": len(todo), "done": 0, "usd": 0.0, "err": ""}
        for key, (m, a, b) in todo.items():
            self.api._q.add("ai", lambda ctx, key=key, m=m, a=a, b=b: self._one(ctx, key, m, a, b), lane="net", prio=2, key=key, label=LABEL)
        self._push()
        return len(todo)

    def stop(self, err=""):
        """그만: 기다리는 컷은 모두 뺀다. 이미 찾은 것은 남는다."""
        with self._lock:
            if not self.run:
                return
            left, self.run["left"] = set(self.run["left"]), set()
            self.run["err"] = err or self.run["err"]
            self.run["stop"] = not err
        for j in self.api._q.pending():
            if j.key in left:
                self.api._q.cancel(job_id=j.id)
        self._push()

    def on_drop(self, key):
        """그 일이 그만두어짐 (멈춰 있는 것처럼 남지 않게)."""
        with self._lock:
            if self.run and key in self.run["left"]:
                self.run["left"].discard(key)
                self.run["n"] -= 1
        self._push()

    def _one(self, ctx, key, m, a, b):
        try:
            look, usd = self.look(m.path, m.size, a, b, ctx)
        except aiapi.AIError as e:
            self.api._log.warning("생성 결함 찾기 못 함: %s", e)
            return self.stop(str(e))
        except Exception as e:      # noqa: BLE001
            if type(e).__name__ == "Cancelled":
                raise
            self.api._log.exception("생성 결함 찾기 실패")
            with self._lock:
                if self.run:
                    self.run["bad"] = self.run.get("bad", 0) + 1
            look, usd = None, 0.0
        with self._lock:
            if look:
                d = self._load(m.sig)
                old = [k for k in d["looks"] if not (look["a"] <= k["a"] + SLACK and look["b"] >= k["b"] - SLACK)]
                d["looks"] = old + [look]
                self._save(m.sig)
            r = self.run
            if r and key in r["left"]:
                r["left"].discard(key)
                r["done"] += 1
            if r:
                r["usd"] += usd
            end = r and not r["left"] and r["done"] == r["n"]
        self.api._log.info("생성 결함 찾기: %.1f초 컷 · 찾음 %s · 약 $%.3f", b - a, [(x["code"], x["from"], x["sure"]) for x in look["found"]] if look else "실패", usd)
        self._push(end=bool(end))

    def look(self, path, size, a, b, ctx=None):
        """한 컷을 본다 (훑어보기 → 의심되는 것만 다시 보기). → (결과, 든 돈)."""
        from .outfitdesk import finder
        try:
            find = finder().find
        except ValueError:
            find = None                                  # 얼굴 찾기를 못 써도 나머지로 본다
        cuts = [round(a + t, 2) for t in gc.cuts_of(small(path, a, b))]
        shots = grab(path, size, gc.times(a, b), a)
        if len(shots) < 2:
            raise ValueError("화면을 꺼내지 못했습니다")
        if ctx:
            ctx.check()
        ask = self.api.ai_ask
        rs = ask(LABEL, "", max_tokens=1500, system=gc.SYS, ctx=ctx, parts=gc.parts(shots, cuts, find), schema=gc.SCHEMA, feature="gen")
        del shots
        usd, reads = sum(r.get("usd") or 0 for r in rs), []
        for r in rs:
            try:
                reads.append(gc.read(r["text"])["defects"])
            except aiapi.AIError:
                self.api._log.warning("생성 결함 찾기: 답을 읽지 못함 (%s)", r["who"])
        if not reads:
            raise ValueError("AI의 답을 읽지 못했습니다")
        found = []
        for d in gc.worth(gc.merge(reads)):
            ds = grab(path, size, gc.dense_times(d, a, b), a)
            if len(ds) < 2:
                continue
            rs = ask(LABEL, "", max_tokens=700, system=gc.SYS2, ctx=ctx, parts=gc.dense_parts(ds, d, cuts), schema=gc.SCHEMA2, feature="gen")
            usd += sum(r.get("usd") or 0 for r in rs)
            got = []
            for r in rs:
                try:
                    got.append(gc.settle(d, gc.read2(r["text"]), a, b))
                except aiapi.AIError:
                    self.api._log.warning("생성 결함 다시 보기: 답을 읽지 못함 (%s)", r["who"])
            yes = [g for g in got if g]
            if yes:
                g = max(yes, key=lambda q: q["sure"])
                g["split"] = len(yes) < len(got)         # 두 AI의 판단이 다름
                g["id"] = f"{g['code']}{g['from']:.2f}{g['box'][0]:.2f}{g['box'][1]:.2f}"
                found.append(g)
        return {"a": round(a, 3), "b": round(b, 3), "ver": gc.VER, "cuts": cuts, "found": found}, usd

    # ── 보여 주기 ──
    def view(self):
        """화면으로: 진행 상황과 컷마다의 결과. 결함은 타임라인 시간으로."""
        r, rows, seen = self.run, [], 0
        n = 0
        for c, m, a, b in self.clips():
            n += 1
            k = self._seen(m, a, b)
            if not k:
                continue
            seen += 1
            for d in k["found"]:
                if d.get("skip") or d["to"] < a or d["from"] > b:
                    continue
                s, e = max(a, d["from"]), min(b, d["to"])
                at = lambda t: c.start + int(round(t * TPS)) - c.src_in                  # noqa: E731
                f = self.api._ed.timeline.frame
                p = punch.params(c)
                rows.append({"id": f"{c.id}|{d['id']}", "clip": c.id, "t0": at(s) // f * f, "t1": max(at(e), at(s) + f), "code": d["code"], "name": gc.GEN_CODES[d["code"]],
                             "what": d["what"] or d["where"], "where": d["where"], "severity": d["severity"], "sure": d["sure"], "split": bool(d.get("split")),
                             "box": d["box"], "hide": None if gone(d["box"], p, s, e) else hide(d["box"]), "gone": gone(d["box"], p, s, e)})
        return {"rev": self.rev, "cuts": n, "seen": seen, "rows": rows,
                "run": r and {"n": r["n"], "done": r["done"], "busy": len(r["left"]), "usd": round(r["usd"], 3), "err": r["err"], "bad": r.get("bad", 0),
                              "stop": bool(r.get("stop"))}}

    def _find(self, rid):
        cid, did = rid.split("|", 1)
        for c, m, a, b in self.clips({cid}):
            k = self._seen(m, a, b)
            for d in (k or {}).get("found", []):
                if d["id"] == did:
                    return c, m, a, b, d
        raise ValueError("이 결함은 이제 타임라인에 없습니다")

    def skip(self, rid):
        """무시: 이 소재의 이 결함은 다시 보이지 않는다."""
        with self._lock:
            _c, m, _a, _b, d = self._find(rid)
            d["skip"] = True
            self._save(m.sig)
            self.rev += 1

    def unskip(self):
        """무시한 것을 모두 다시 보이기 (타임라인에 있는 소재만)."""
        with self._lock:
            for _c, m, _a, _b in self.clips():
                ks = self._load(m.sig)["looks"]
                if any(d.pop("skip", None) for k in ks for d in k["found"]):
                    self._save(m.sig)
            self.rev += 1

    def cover(self, rid):
        """확대해서 가리기: 그 클립 전체를 결함이 화면 밖으로 나갈 만큼만 확대 (되돌리기 한 번)."""
        c, _m, _a, _b, d = self._find(rid)
        h = hide(d["box"])
        if not h:
            raise ValueError("화면 가장자리의 결함만 확대해서 가릴 수 있습니다")
        with self.api._lock:
            self.api._ed.batch([("set_punch", dict(clip_id=c.id, mode="hold", z=h[0], x=h[1], y=h[2]))], "확대해서 가리기")
        return h[0]

    def picture(self, rid):
        """결함이 보이는 화면 한 장에 자리를 네모로 표시해서."""
        import cv2
        _c, m, a, b, d = self._find(rid)
        k = (m.sig, d["id"])
        if k not in self.pics:
            t = min(max((d["from"] + d["to"]) / 2, a), b - .05)
            got = grab(m.path, m.size, [t], max(a, t - .5))
            if not got:
                return ""
            f = got[0][1]
            h, w = f.shape[:2]
            f = cv2.resize(f, (720, round(h * 720 / w)), interpolation=cv2.INTER_AREA)
            h, w = f.shape[:2]
            x0, y0, x1, y1 = [int(round(v)) for v in (d["box"][0] * w, d["box"][1] * h, d["box"][2] * w, d["box"][3] * h)]
            p, q = (max(2, x0 - 4), max(2, y0 - 4)), (min(w - 3, x1 + 4), min(h - 3, y1 + 4))
            cv2.rectangle(f, p, q, (0, 0, 0), 5)
            cv2.rectangle(f, p, q, (60, 210, 255), 2)
            self.pics[k] = "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 86])[1].tobytes()).decode()
            while len(self.pics) > 60:
                self.pics.pop(next(iter(self.pics)))
        return self.pics[k]

    def _push(self, end=False):
        with self._lock:
            self.rev += 1
            v = self.view()
        self.api._notify({"type": "gen", "gen": v, "end": end})


def gone(box, p, a, b):
    """지금 걸린 확대로 결함 자리가 이미 화면 밖인지 (처음부터 끝까지)."""
    if not p:
        return False
    for t in (a, (a + b) / 2, b):
        z, x, y = punch.zoom_at(p, t * TPS)
        x0, y0 = (1 - 1 / z) * x, (1 - 1 / z) * y
        if box[2] > x0 + .001 and box[0] < x0 + 1 / z - .001 and box[3] > y0 + .001 and box[1] < y0 + 1 / z - .001:
            return False
    return True

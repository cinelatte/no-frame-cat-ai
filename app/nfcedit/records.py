"""기록 관리 (중간본 58): 이음새 기록과 성공한 프롬프트를 한 곳에서 보고 · 끄고 · 지우고 · 파일로 꺼낸다. 모두 이 PC 안에만 있다.

- 이음새: 고르거나 바꾸거나 되돌린 일(labels/picks.jsonl, seampick.Notes)에 더해, 영상을 내보낼 때 타임라인의 이음새마다 '마지막으로 쓴 것'을
  labels/final.jsonl 에 한 줄씩 남긴다(note_all). 추천이 좋았던 자리도 남아야 치우치지 않는다. 같은 자리는 새것으로 바꿔 적는다.
- 같은 자리: 두 영상의 표식과 처리 전 자른 자리가 같은 것 (key_of).
- 꺼내는 파일에는 적어 둔 이름의 숫자만 골라 담는다(pack). 파일 이름·경로·화면·소리는 처음부터 담지 않는다. 영상의 표식은 이 PC의 무작위 값과 섞어 바꾼다.
"""
import hashlib
import json
import os
import secrets
import shutil
import time

from nfcore import resolve
from nfcore.time import TPS

from . import seampick
from . import seamwork as sw

FORM = 1                 # 꺼내는 파일의 형식 번호
KINDS = ("seam", "clips", "prompt")
METHOD = {**seampick.EASY, "crossfade": "디졸브"}
SCORE = ("total", "pop", "wobble", "jerk", "blur", "tone", "drift")
CHECK = ("ratio", "peak", "base", "spike", "pass")
INFO = ("shape_px", "ghost_px", "move_px", "speed")
SCENE = ("move", "bright", "contrast", "sharp", "talk_a", "talk_b")
MEAN = {"state": "as 추천 그대로 · change 바꿈 · undo 되돌림", "feel": "자연스러움(good)·어색함(bad)을 누른 것", "rec": "NFC가 추천한 방법 번호", "used": "쓴 방법 번호 (없으면 직접 옮기거나 되돌린 자리)",
        "shown": "보고 고르게 한 방법 번호", "scene": "장면 성격: move 움직임 크기 · bright 밝기 · contrast 명암 차이 · sharp 선명도 · talk 자르는 자리에 말소리가 있는지 · still 멈춘 화면의 길이(초). a는 앞 영상, b는 뒤 영상",
        "methods": "시험한 방법마다: 점수 · 검사 · ghost 두 겹 넓이와 장수 · jump 한 군데 튀는 정도 · cut_a, cut_b 앞뒤에서 자른 초 · pre, post 이음 앞뒤에서 처리한 초"}


def key_of(sigs, orig):
    flat = [int(x) for p in orig for x in (p if isinstance(p, (list, tuple)) else [p])]
    return hashlib.sha1("|".join([*map(str, sigs), *map(str, flat)]).encode()).hexdigest()[:16]


def _num(d, keys):
    """적어 둔 이름의 숫자·참거짓만."""
    out = {}
    for k in keys:
        v = (d or {}).get(k)
        if isinstance(v, bool):
            out[k] = v
        elif isinstance(v, (int, float)):
            out[k] = round(v, 3)
    return out


def _spot(row, i):
    """방법 번호 → 그 방법이 무엇인지 (분석을 다시 하면 번호가 달라지므로 내용으로 견준다)."""
    for m in row.get("methods") or []:
        if m.get("vi") == i and i is not None:
            return m["key"], m.get("a_end"), m.get("b_start")
    return None


def _size(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs)


class Desk:
    def __init__(self, api):
        self.api = api
        self.text = {}                 # 꺼내기 전에 보여 준 글 (보여 준 그대로 저장한다)

    # ── 자리 ──
    @property
    def notes(self):
        return self.api._seams.notes

    def _p(self, *a):
        return os.path.join(self.notes.dir, *a)

    def on(self, what):
        return bool((self.api._settings.get("notes") or {}).get(what, True))

    def set(self, what, on):
        if what not in KINDS:
            raise ValueError("알 수 없는 기록입니다")
        self.api._settings["notes"] = dict(self.api._settings.get("notes") or {}, **{what: bool(on)})
        self.api._save_settings()
        return self.view()

    @staticmethod
    def _read(p):
        out = []
        try:
            with open(p, encoding="utf-8") as f:
                for ln in f:
                    try:
                        x = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(x, dict):
                        out.append(x)
        except OSError:
            pass
        return out

    @staticmethod
    def _write(p, rows):
        if not rows:
            if os.path.exists(p):
                os.remove(p)
            return
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
        os.replace(p + ".tmp", p)

    def _gone(self):
        try:
            with open(self._p("gone.json"), encoding="utf-8") as f:
                return set(json.load(f))
        except (OSError, ValueError):
            return set()

    # ── 내보낼 때: 이음새마다 마지막으로 쓴 것 ──
    def note_all(self, p, rng=None):
        """p: 내보낸 프로젝트, rng: 내보낸 구간(틱) 또는 None. → 남긴 이음새 수"""
        if not self.on("seam"):
            return 0
        desk, tl, by, rows = self.api._seams, p.timeline, p.media_by_id(), []
        for tr in tl.tracks:
            if tr.kind != "video":
                continue
            cs = sorted((c for c in tr.clips if c.media), key=lambda c: c.start)
            for a, b in zip(cs, cs[1:]):
                if a.start + a.dur != b.start or (rng and not rng[0] < b.start < rng[1]):
                    continue
                s = desk.seam_of(tl, a, b)
                if not s:
                    continue
                res, _ = desk.found(tl, by, a, b, s)
                if not res or not res.get("variants") or (res.get("kind") or {}).get("hardcut"):
                    continue
                ar, br = desk.orig(tl, a, b)
                ma, mb = by[a.media], by[b.media]
                live = resolve.nfc_live(s, a, b)
                vi = desk.used(res, s) if live else None
                rows.append({"what": "final", "t": time.strftime("%Y%m%d-%H%M%S"), "ver": desk.ver, "sigs": [ma.sig, mb.sig], "names": [os.path.basename(ma.path), os.path.basename(mb.path)],
                             "orig": [*ar, *br], "vi": vi, "rec": desk.rec_of(by, a, ar, b, br, s, res), "hand": not live, "method": s.p.get("method"),
                             "seen": {k: res.get(k) for k in ("kind", "scene")}, "methods": seampick.method_rows(res)})
        if not rows:
            return 0
        with self.notes.lock:
            gone = self._gone()
            rows = [sw._clean(r) for r in rows if key_of(r["sigs"], r["orig"]) not in gone]
            new = {key_of(r["sigs"], r["orig"]) for r in rows}
            self._write(self._p("final.jsonl"), [r for r in self._read(self._p("final.jsonl")) if key_of(r["sigs"], r["orig"]) not in new] + rows)
        return len(rows)

    # ── 이음새마다 하나로 모으기 ──
    def seams(self):
        """→ [{key, t, names, st, feel, rec, now, row, clips}] 새것부터."""
        by = {}
        for r in self._read(self._p("picks.jsonl")) + self._read(self._p("final.jsonl")):
            if r.get("sigs") and r.get("orig") and r.get("t"):
                by.setdefault(key_of(r["sigs"], r["orig"]), []).append(r)
        out = []
        for key, rs in by.items():
            rs.sort(key=lambda r: r["t"])               # 같은 초면 적힌 순서대로 (내보낸 것이 뒤)
            rec = used = None
            hand = undone = False
            feel, clips, shown = "", "", set()
            for r in rs:
                rec = _spot(r, r.get("rec")) or rec
                shown |= {x for x in (_spot(r, i) for i in r.get("shown") or []) if x}
                if r["what"] == "undo":
                    used, hand, undone = _spot(r, r.get("now")), False, r.get("now") is None
                    feel = ""
                else:
                    if r["what"] in ("good", "bad"):
                        feel = r["what"]
                    elif r["what"] != "final":
                        feel = ""
                    used, hand, undone = _spot(r, r.get("vi")), bool(r.get("hand")), False
                if r.get("clips") and os.path.isdir(self._p("seams", os.path.basename(r["clips"]))):
                    clips = os.path.basename(r["clips"])
            last = rs[-1]
            own = METHOD.get(last.get("method") or "", "") if last["what"] == "final" else ""
            out.append({"key": key, "t": last["t"], "names": last.get("names") or ["", ""], "st": "undo" if undone else "as" if used and used == rec and not hand else "change", "feel": feel, "hand": hand,
                        "rec": METHOD.get(rec[0], rec[0]) if rec else "", "now": "" if undone else METHOD.get(used[0], used[0]) if used else own, "recs": rec, "used": used, "shown": shown, "row": last, "clips": clips,
                        "crow": next((r for r in reversed(rs) if r.get("clips") and os.path.basename(r["clips"]) == clips), None) if clips else None,
                        "same": bool(rec and used and rec != used and rec[0] == used[0])})
        out.sort(key=lambda x: x["t"], reverse=True)
        return out

    # ── 화면 ──
    def view(self):
        ss, cd = self.seams(), self._p("seams")
        n = {k: sum(x["st"] == k for x in ss) for k in ("as", "change", "undo")}
        gs = self.api._order.goods()
        good = self.api._order._good()
        return {"seam": {"on": self.on("seam"), "n": len(ss), "size": sum(_size(self._p(f)) for f in ("picks.jsonl", "final.jsonl") if os.path.exists(self._p(f))), **n},
                "clips": {"on": self.on("clips"), "n": len(os.listdir(cd)) if os.path.isdir(cd) else 0, "size": _size(cd) if os.path.isdir(cd) else 0, "max": seampick.KEEP},
                "prompt": {"on": self.on("prompt"), "n": len(gs), "size": _size(good) if os.path.exists(good) else 0, "tries": len(self.api._order.tries())}}

    def list(self, what):
        if what == "prompt":
            return [{"key": self._gkey(x), "t": x.get("at", ""), "kind": x.get("kind", ""), "model": x.get("model", ""), "sec": x.get("sec"), "res": x.get("res", ""), "refs": x.get("refs") or [], "text": x.get("prompt", "")}
                    for x in reversed(self.api._order.goods())]
        keep = ("key", "t", "names", "st", "feel", "hand", "rec", "now", "same")
        return [dict({k: x[k] for k in keep}, clips=bool(x["clips"])) for x in self.seams()]

    def clips(self, key):
        """그때 본 후보 영상들."""
        x = next((x for x in self.seams() if x["key"] == key and x["clips"]), None)
        if not x:
            raise ValueError("남아 있는 화면이 없습니다")
        d, r, out = self._p("seams", x["clips"]), x["crow"], []
        for f in sorted(os.listdir(d)):
            i = os.path.splitext(f)[0]
            m = next((m for m in r["methods"] if str(m["vi"]) == i), None)
            if m:
                sp = _spot(r, m["vi"])
                out.append({"name": METHOD.get(m["key"], m["key"]), "rec": sp == x["recs"], "now": sp == x["used"], "src": seampick.load(os.path.join(d, f))})
        return out

    # ── 지우기 ──
    @staticmethod
    def _gkey(x):
        return f"{x.get('id', '')}|{x.get('at', '')}"

    def delete(self, what, key=None):
        if what == "prompt":
            o = self.api._order
            o._write([x for x in o.goods() if self._gkey(x) != key] if key else [])
            if not key:
                o.clear_tries()
        elif what == "clips":
            with self.notes.lock:
                shutil.rmtree(self._p("seams"), ignore_errors=True)
        elif what == "seam" and not key:
            with self.notes.lock:
                for f in ("picks.jsonl", "final.jsonl", "seam.jsonl", "still.jsonl", "gone.json"):
                    if os.path.exists(self._p(f)):
                        os.remove(self._p(f))
                shutil.rmtree(self._p("seams"), ignore_errors=True)
            self.api._seams.labels.clear()
        elif what == "seam":
            with self.notes.lock:
                for f in ("picks.jsonl", "final.jsonl", "seam.jsonl"):
                    rows = self._read(self._p(f))
                    out = [r for r in rows if r.get("sigs") and r.get("orig") and key_of(r["sigs"], r["orig"]) == key]
                    for r in out:
                        if r.get("clips"):
                            shutil.rmtree(self._p("seams", os.path.basename(r["clips"])), ignore_errors=True)
                    if out:
                        self._write(self._p(f), [r for r in rows if r not in out])
                gone = self._gone() | {key}                  # 하나만 지운 자리는 다시 내보내도 남기지 않는다
                os.makedirs(self.notes.dir, exist_ok=True)
                with open(self._p("gone.json"), "w", encoding="utf-8") as f:
                    json.dump(sorted(gone), f)
        else:
            raise ValueError("알 수 없는 기록입니다")
        self.text.clear()
        return self.view()

    # ── 파일로 꺼내기 ──
    def _me(self):
        """기록 묶음을 구별하는 무작위 번호 (누구인지는 알 수 없다)."""
        p = self._p("me.txt")
        try:
            with open(p, encoding="utf-8") as f:
                v = f.read().strip()
            if len(v) == 32:
                return v
        except OSError:
            pass
        v = secrets.token_hex(16)
        os.makedirs(self.notes.dir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(v)
        return v

    def _row(self, x, me):
        r = x["row"]
        o = [int(v) for p in r["orig"] for v in (p if isinstance(p, (list, tuple)) else [p])]
        ms = r.get("methods") or []
        no = {_spot(r, m["vi"]): i for i, m in enumerate(ms)}
        kd = (r.get("seen") or {}).get("kind") or {}
        scene = {**_num((r.get("seen") or {}).get("scene"), SCENE), **{"still_" + k[0]: v for k, v in _num(kd.get("still"), ("a_sec", "b_sec")).items()}}
        return {"id": hashlib.sha1((me + x["key"]).encode()).hexdigest()[:12], "state": x["st"], "feel": x["feel"], "hand": x["hand"], "ver": r.get("ver"), "rec": no.get(x["recs"]), "used": no.get(x["used"]),
                "shown": sorted(no[s] for s in x["shown"] if s in no), "scene": scene,
                "methods": [{"key": m["key"] if m["key"] in METHOD else "", **_num(m.get("score"), SCORE), **_num(m.get("check"), CHECK), "ghost": [round(float(v), 1) for v in ((m.get("ghost") or {}).get("area", 0), (m.get("ghost") or {}).get("n", 0))],
                             **_num(m, ("jump", "spoken")), "pre": round(m["pre"] / TPS, 3), "post": round(m["post"] / TPS, 3), "cut_a": round((o[1] - m["a_end"]) / TPS, 3), "cut_b": round((m["b_start"] - o[2]) / TPS, 3), **_num(m.get("info"), INFO)} for m in ms]}

    def pack(self, what):
        """꺼낼 글 → {text, n}. 보여 준 이 글을 그대로 저장한다(save)."""
        if what == "prompt":
            text, n = self.api._order.goods_text(), len(self.api._order.goods())
        elif what == "seam":
            xs = self.seams()
            if not xs:
                raise ValueError("아직 쌓인 이음새 기록이 없습니다")
            me = self._me()
            head = {"app": "NO FRAME CAT", "form": FORM, "from": hashlib.sha1(me.encode()).hexdigest()[:12], "seams": len(xs), "mean": MEAN}
            text, n = "\n".join([json.dumps(head, ensure_ascii=False, indent=1).replace("\n", " ")] + [json.dumps(self._row(x, me), ensure_ascii=False) for x in xs]) + "\n", len(xs)
        else:
            raise ValueError("알 수 없는 기록입니다")
        self.text[what] = (text, n)
        return {"text": text, "n": n}

    def save(self, what, path):
        text, n = self.text.get(what) or (lambda p: (p["text"], p["n"]))(self.pack(what))
        with open(path, "w", encoding="utf-8-sig" if what == "prompt" else "utf-8", newline=None) as f:
            f.write(text)
        return n

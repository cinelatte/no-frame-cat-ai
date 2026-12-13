"""편집기의 이음매 처리 담당: 찾기 → 바로 적용 → 표시·바꾸기 → 재생용 화면 만들기.

- 기본 영상 트랙에서 서로 다른 소재가 맞닿은 자리마다 엔진(seamwork)으로 후보를 찾고,
  처음 보는 자리면 가장 나은 방법을 바로 적용한다 (되돌리기 한 번에 풀림).
- 적용한 것은 이음매(kind='nfc')로 남고, 처리 구간 화면과 뒤 클립 색감 맞춤은 뒤에서 만든다.
- 무거운 일은 한 번에 하나씩 (앞 이음매의 색감 맞춤이 뒤 이음매 계산에 들어가므로 시간 순서대로).
"""
from __future__ import annotations

import json
import os
import threading
import time

from nfcore import ops, resolve
from nfcore.resolve import cache_key
from nfcore.time import TPS

from . import prep
from . import seamwork as sw

SEAM_VER = 2


def _rng(c):
    return [c.src_in, c.src_in + c.dur]


class SeamDesk:
    def __init__(self, api):
        self.api = api
        self.res = {}            # 분석 열쇠 → 결과 {"cands", "kind", "methods", "raw"}
        self.seen = set()        # 이미 자동 처리했거나 처음부터 있던 자리 (left, right)
        self.busy = None         # 지금 돌고 있는 이음매 작업의 열쇠
        self.fails = {}          # 열쇠 → 실패 횟수 (같은 것을 계속 다시 하지 않게)
        self.note = {}           # (left, right) → 화면에 띄울 짧은 상태
        self.errors = {}         # (left, right) → 분석하지 못한 까닭
        self.busy_pair = None
        self.toasts = []
        self._toast_timer = None
        self.ok = sw.ready()
        self.auto = os.environ.get("NFC_SEAM_AUTO", "1") != "0"     # 시험할 때 끌 수 있게
        self.rife = False
        if self.ok:
            try:
                from .media import tools
                ff, fp = tools()
                home = os.environ.get("NFC_HOME")
                self.rife = sw.setup(os.path.join(home, "tools") if home else None, ff, fp)
            except Exception:      # noqa: BLE001
                self.api._log.exception("이음매 엔진 준비 실패")
                self.ok = False
        self.api._log.info("이음매 엔진: %s, RIFE: %s", "사용" if self.ok else "없음", self.rife)

    # ── 자리 찾기 ──────────────────────────────────────────
    @property
    def root(self):
        return self.api._cache

    def boundaries(self, tl, by):
        """기본 영상 트랙에서 서로 다른 소재(영상)가 맞닿은 자리들 (시간 순)."""
        pair = ops.base_pair(tl)
        if not pair:
            return []
        tr = tl.track(pair[0])
        out = []
        for a, b in zip(tr.clips, tr.clips[1:]):
            if a.end != b.start or a.kind != "media" or b.kind != "media" or a.media == b.media:
                continue
            if any(s.left == a.id and s.right == b.id and s.kind not in ("nfc", "cut") for s in tl.seams):
                continue        # 전환을 넣은 자리는 사용자가 고른 것이라 건드리지 않는다
            ma, mb = by.get(a.media), by.get(b.media)
            if not ma or not mb or ma.kind != "video" or mb.kind != "video":
                continue
            out.append((a, b))
        return out

    def seam_of(self, tl, a, b):
        return next((s for s in tl.seams if s.left == a.id and s.right == b.id and s.kind == "nfc"), None)

    def akey(self, by, a_media, a_rng, b_media, b_rng):
        return cache_key("seamA", SEAM_VER, by[a_media].sig, list(a_rng), by[b_media].sig, list(b_rng))

    def orig(self, tl, a, b):
        s = self.seam_of(tl, a, b)
        if s and s.p.get("orig"):
            o = s.p["orig"]
            return [o[0], o[1]], [o[2], o[3]]
        return _rng(a), _rng(b)

    def res_path(self, key):
        return os.path.join(self.root, "seam", key + ".json")

    def load_res(self, key):
        if key in self.res:
            return self.res[key]
        p = self.res_path(key)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    self.res[key] = json.load(f)
                return self.res[key]
            except (OSError, ValueError):
                pass
        return None

    # ── 편집할 때마다 ──────────────────────────────────────
    def mark_all_seen(self, tl, by):
        """프로젝트를 열면: 이미 처리한 자리는 다시 자동 처리하지 않는다."""
        for a, b in self.boundaries(tl, by):
            if self.seam_of(tl, a, b):
                self.seen.add((a.id, b.id))

    def scan(self, p):
        """할 일을 하나만 넣는다: 처음 보는 자리의 분석+자동 적용, 그다음 처리 구간·색감 화면 만들기."""
        if not self.ok:
            return
        tl, by = p.timeline, p.media_by_id()
        if self.busy:
            return
        for a, b in (self.boundaries(tl, by) if self.auto else []):
            if (a.id, b.id) in self.seen or self.seam_of(tl, a, b):
                continue
            if not (os.path.exists(by[a.media].path) and os.path.exists(by[b.media].path)):
                continue
            ar, br = _rng(a), _rng(b)
            key = self.akey(by, a.media, ar, b.media, br)
            if self.fails.get(key, 0) >= 2:
                continue
            self._queue_analyze(tl, by, a, b, ar, br, key, auto=True)
            return
        self._queue_renders(p)

    def _a_fx(self, a):
        """앞 클립에 걸린 효과(앞 이음매의 색감 맞춤 등) → 프레임 함수. 계산 파일이 없으면 다시 만든다."""
        try:
            return sw.fx_chain(self.root, a.fx)
        except KeyError:
            self._regrade(a)
            return sw.fx_chain(self.root, a.fx)

    def _queue_analyze(self, tl, by, a, b, ar, br, key, auto=False, then=None):
        """분석 (자동이면 가장 나은 방법까지 정해 둔다)."""
        pa, pb = by[a.media].path, by[b.media].path
        pair = (a.id, b.id)
        self.busy, self.busy_pair = key, pair
        self.note[pair] = "분석 중"

        def run(ctx):
            t0 = time.time()
            sj = sw.SeamJob(pa, ar, pb, br, a_fx=self._a_fx(a))
            try:
                ctx.progress(0.03, "이음매 후보 찾는 중")
                res = sj.analyze(cancel=_Cancel(ctx))
                t1 = time.time()
                data = {"cands": res["cands"], "kind": res["kind"], "n": res["n"],
                        "raw": [sw._clean(c) for c in sj._raw]}
                data["variants"] = self._trials(sj, data, ar, br, ctx)
                data["methods"] = self._ranking(data["variants"], res["kind"])
                os.makedirs(os.path.dirname(self.res_path(key)), exist_ok=True)
                with open(self.res_path(key) + ".part", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                os.replace(self.res_path(key) + ".part", self.res_path(key))
                self.res[key] = data
                log = self.api._log
                log.info("이음매 분석 %s: 후보 %s · %.1f초 + 시험 %.1f초 (RIFE %s)", pair,
                         [(c["kind"], c.get("a"), c.get("b"), c.get("grade")) for c in res["cands"]],
                         t1 - t0, time.time() - t1, self.rife)
                for m in data["methods"]:
                    log.info("  %s %s 점수 %.2f (%s)", "추천" if m.get("best") else "    ", m["label"], m["score"], m["desc"])
                dec = None
                if auto:
                    dec = data["variants"][data["methods"][0]["vi"]]["dec"]
                return {"pair": pair, "key": key, "dec": dec, "auto": auto, "ranges": (ar, br)}
            finally:
                sj.close()
        self.api._q.add("seam", run, lane="seam", prio=9, key="seam-" + key, label="이음매 분석")
        self.api._push_jobs()

    def _decide(self, sj, data, m, ar, br, full=False):
        """방법 m으로 계획 → 타임라인에 적용할 값 (색감 맞춤은 파일로 저장)."""
        cand = data["raw"][m["pick"]] if m.get("pick") is not None else sw.hardcut_cand(sj)
        if m["key"] == "plain":
            out = {"method": "plain", "a_end": ar[1], "b_start": br[0], "pre": 0, "post": 0, "grade": None,
                   "p": {"method": "plain", "orig": ar + br}, "info": {}}
            return (out, sj.decide(sw.hardcut_cand(sj), {"color": False})) if full else out
        if m["key"] == "hardcut":
            cand = sw.hardcut_cand(sj) if cand.get("kind") != "hardcut" else cand
        dec = sj.decide(cand, m.get("opts") or {})
        g = sj.b_grade(dec)
        grade = {"gk": sw.save_obj(self.root, g.grade), "base": g.base, "b": g.b} if g else None
        p = {"method": m["key"], "pick": m.get("pick"), "opts": dec["opts"], "cand": sw._clean(cand),
             "orig": ar + br, "ramp": dec["ramp"]}
        out = {"method": m["key"], "a_end": dec["a_end"], "b_start": dec["b_start"], "pre": dec["pre"],
               "post": dec["post"], "grade": grade, "p": p, "info": dec["info"]}
        if full:
            return out, dec
        return out

    def _trials(self, sj, data, ar, br, ctx):
        """잇기 방법을 하나씩 시험으로 이어 보고 매끄러움 점수를 잰다. 각 방법의 적용 값도 미리 만들어 둔다.
        같은 자를 지점의 모핑·디졸브·바로 붙이기는 계획 한 번과 보정 프레임을 같이 쓴다."""
        from . import seamscore as sc
        method = sw.best_method()
        sj.keep_frames()
        vs = sw.variants(data)
        out, fams = [], {}
        for i, v in enumerate(vs):
            ctx.progress(0.25 + 0.7 * i / len(vs), f"잇기 방법 시험 중 ({i + 1}/{len(vs)})")
            try:
                if v["key"] in ("morph", "dissolve", "cut"):
                    if v["pick"] not in fams:
                        sj.forget()
                        fams.clear()
                        fams[v["pick"]] = sj.decide_family(data["raw"][v["pick"]])
                    full = fams[v["pick"]][v["key"]]
                    dec = self._storable(sj, v, full, data["raw"][v["pick"]], ar, br)
                else:
                    dec, full = self._decide(sj, data, v, ar, br, full=True)
                plain = v["key"] == "plain"
                fr, z0, z1 = sj.timeline_frames(full, pad=24, method=method, plain=plain)
                score = sc.score([sc.small(f) for f in fr], z0, z1)
            except Exception as e:      # noqa: BLE001  한 방법이 안 되면 그 방법만 뺀다
                self.api._log.warning("이음매 방법 시험 실패 %s: %s", v["label"], e)
                continue
            dec["p"]["vi"] = len(out)
            dec["info"]["score"] = score["total"]
            out.append(dict(v, dec=dec, score=score))
        sj.forget()
        return out

    def _storable(self, sj, m, dec, cand, ar, br):
        g = sj.b_grade(dec)
        grade = {"gk": sw.save_obj(self.root, g.grade), "base": g.base, "b": g.b} if g else None
        p = {"method": m["key"], "pick": m.get("pick"), "opts": dec["opts"], "cand": sw._clean(cand),
             "orig": ar + br, "ramp": dec["ramp"]}
        return {"method": m["key"], "a_end": dec["a_end"], "b_start": dec["b_start"], "pre": dec["pre"],
                "post": dec["post"], "grade": grade, "p": p, "info": dec["info"]}

    @staticmethod
    def _ranking(variants, kind=None):
        """점수 순 (거의 같으면 엔진 기본 순서: 앞 후보, 모핑 → 디졸브 → 바로 붙이기).
        엔진이 서로 다른 숏(하드컷)이라고 본 자리는 일부러 끊은 컷이므로 하드컷을 맨 앞에 둔다
        — 점수는 화면이 이어지는지를 재므로, 끊는 게 맞는 자리에서는 하드컷이 낮게 나온다."""
        from . import seamscore as sc
        hard = bool((kind or {}).get("hardcut"))
        order = sorted(range(len(variants)), key=lambda i: (
            0 if hard and variants[i]["key"] == "hardcut" else 1,
            round(variants[i]["score"]["total"] / 0.15), i))
        out = []
        for r, i in enumerate(order):
            v = variants[i]
            desc = sc.describe(v["score"])
            why = f"{v['where']} · {desc}"
            if hard and v["key"] == "hardcut":
                why = "서로 다른 숏이라 끊어 잇고 색감만 맞춥니다 (이어지는 화면이 아니므로 점수보다 앞에 둠)"
            out.append({"vi": i, "key": v["key"], "pick": v.get("pick"), "opts": v["opts"], "label": v["label"],
                        "score": v["score"]["total"], "desc": desc, "why": why, "best": r == 0,
                        "pinned": hard and v["key"] == "hardcut"})
        return out

    # ── 작업이 끝났을 때 (작업 일꾼 스레드에서 불림) ─────────
    def on_done(self, job):
        if job.kind not in ("seam", "seamapply", "seamprep"):
            return
        r = job.result
        pair = r["pair"]
        if r.get("auto"):
            self.seen.add(pair)
        if job.kind == "seamprep":
            self.busy = None
            self.note.pop(pair, None)
            self._apply(pair, r["dec"], r["ranges"], auto=r.get("auto"))
        elif r.get("dec") is not None:
            self._prepare(pair, r["dec"], r["ranges"], auto=r.get("auto"))   # busy는 그대로 이어 받음
        else:
            self.busy = None
            self.note.pop(pair, None)
        self.api._notify({"type": "seams"})

    def on_error(self, job):
        if job.kind not in ("seam", "seamapply", "seamprep"):
            return
        self.busy = None
        key = (job.key or "").replace("seam-", "").replace("apply-", "").replace("prep-", "")
        self.fails[key] = self.fails.get(key, 0) + 1
        self.note.clear()
        if self.busy_pair:
            self.seen.add(self.busy_pair)              # 같은 자리를 자꾸 다시 하지 않게
            self.errors[self.busy_pair] = str(job.error)[:200]
        self.api._notify({"type": "error", "text": f"이음매를 처리하지 못했습니다: {job.error}"})

    def _still(self, tl, pair, ranges):
        """분석한 뒤 그 자리가 그대로인지. 그대로면 (a, b), 바뀌었으면 None."""
        try:
            (ta, a), (tb, b) = tl.find(pair[0]), tl.find(pair[1])
        except KeyError:
            return None
        ar, br = ranges
        s = self.seam_of(tl, a, b)
        expect = (s.p.get("a_end"), s.p.get("b_start")) if s else (ar[1], br[0])
        if ta.id != tb.id or a.end != b.start or (a.src_in + a.dur, b.src_in) != tuple(expect):
            return None
        return a, b

    def _prepare(self, pair, dec, ranges, auto=False):
        """적용하기 전에 처리 구간 화면·뒤 클립 색감 화면·24fps 사본을 먼저 다 만든다.
        다 되면 한 번에 적용 → 덜 된 화면(자르기만 한 모습)이 재생되지 않는다. 그동안은 바꾸기 전 모습 그대로."""
        api = self.api
        with api._lock:
            p = api._ed.project
            tl, by = p.timeline, p.media_by_id()
            if not self._still(tl, pair, ranges):
                self.busy = None
                self.note.pop(pair, None)
                api._log.info("이음매 적용 건너뜀 (그사이 바뀜) %s", pair)
                return
            try:
                tl2 = ops.set_nfc_seam(tl, pair[0], pair[1], dec["a_end"], dec["b_start"], pre=dec["pre"],
                                       post=dec["post"], p=dec["p"], info=dec["info"], grade=dec["grade"],
                                       media_dur=api._ed.media_dur())
            except ops.EditError as e:
                self.busy = None
                self.note.pop(pair, None)
                api._log.warning("이음매 적용 실패 %s: %s", pair, e)
                api._notify({"type": "error", "text": f"이음매를 적용하지 못했습니다: {e}"})
                return
            todo = self._needed(p, tl2, pair)
        if not todo:
            self.busy = None
            self.note.pop(pair, None)
            self._apply(pair, dec, ranges, auto)
            return
        key = "prep-" + "-".join(pair) + "-" + str(dec["p"].get("vi", dec["method"]))
        self.busy, self.busy_pair = key, pair
        self.note[pair] = "처리 화면 만드는 중"
        names = ", ".join(t[0] for t in todo)

        def run(ctx):
            t0 = time.time()
            for i, (_, fn) in enumerate(todo):
                ctx.progress(i / len(todo), "이음매 처리 화면 만드는 중")
                fn(ctx)
            api._log.info("이음매 처리 화면 준비 끝 %s (%s, %.1f초) → 적용", pair, names, time.time() - t0)
            return {"pair": pair, "dec": dec, "ranges": ranges, "auto": auto}
        api._q.add("seamprep", run, lane="seam", prio=11, key=key, label="이음매 처리 화면")
        api._push_jobs()
        api._notify({"type": "seams"})

    def _needed(self, p, tl, pair):
        """이 타임라인을 틀 때 이음매 자리에 필요한데 아직 없는 파일들 → [(이름, 만들기 함수)]."""
        by = p.media_by_id()
        sigs = {m.id: m.sig for m in p.media}
        a, b = tl.find(pair[0])[1], tl.find(pair[1])[1]
        out = []
        for c in (a, b):                       # 24fps로 정리한 사본 (30fps 등)
            m = by.get(c.media)
            if m and prep.needs_proxy(m) and prep.needs_conform(m):
                px = prep.proxy_path(self.root, m)
                if not os.path.exists(px):
                    out.append(("24fps 사본", lambda ctx, m=m: prep.make_proxy(self.root, m, ctx)))
        s = self.seam_of(tl, a, b)
        if s and (s.pre or s.post) and s.p.get("cand"):
            k = resolve.seam_key(s, a, b, sigs, (tl.fps, tl.size))
            zout = prep.render_path(self.root, k)
            if not os.path.exists(zout):
                out.append(("처리 구간", lambda ctx, s=s, a=a, b=b, zout=zout:
                            self._render_zone(ctx, s, a, b, by, zout)))
        for c in (a, b):                       # 클립 전체 색감 맞춤
            k = resolve.fx_key(sigs.get(c.media, c.media), c.fx)
            if k and any(x.kind in ("grade", "color_match") and x.on for x in c.fx):
                fout = prep.render_path(self.root, k)
                if not os.path.exists(fout):
                    out.append(("색감 화면", lambda ctx, c=c, fout=fout:
                                self._render_fx(ctx, c, by[c.media].path, fout)))
        return out

    def _apply(self, pair, dec, ranges, auto=False):
        api = self.api
        with api._lock:
            tl = api._ed.timeline
            ab = self._still(tl, pair, ranges)
            if not ab:
                self.api._log.info("이음매 적용 건너뜀 (그사이 바뀜) %s", pair)
                return
            a, b = ab
            ar, br = ranges
            try:
                api._ed.do("set_nfc_seam", left=a.id, right=b.id, a_end=dec["a_end"], b_start=dec["b_start"],
                           pre=dec["pre"], post=dec["post"], p=dec["p"], info=dec["info"], grade=dec["grade"],
                           media_dur=api._ed.media_dur())
            except ops.EditError as e:
                api._log.warning("이음매 적용 실패 %s: %s", pair, e)
                api._notify({"type": "error", "text": f"이음매를 적용하지 못했습니다: {e}"})
                return
        self.seen.add(pair)
        api._log.info("이음매 적용 %s: %s%s, 앞 끝 %s · 뒤 시작 %s, 처리 구간 %d/%d프레임", pair, dec["method"],
                      " (자동)" if auto else "", dec["a_end"], dec["b_start"], dec["pre"] // sw.FRAME, dec["post"] // sw.FRAME)
        self._toast(self.summary(dec, ar, br, auto))
        api._changed_async()

    def summary(self, dec, ar, br, auto):
        f = sw.FRAME
        ca = (ar[1] - dec["a_end"]) // f
        cb = (dec["b_start"] - br[0]) // f
        parts = []
        if ca > 0:
            parts.append(f"앞 영상 끝 {ca}프레임")
        elif ca < 0:
            parts.append(f"앞 영상 끝 {-ca}프레임 늘림")
        if cb > 0:
            parts.append(f"뒤 영상 앞 {cb}프레임")
        elif cb < 0:
            parts.append(f"뒤 영상 앞 {-cb}프레임 늘림")
        txt = " · ".join(parts) + (" 잘림" if (ca > 0 or cb > 0) else "")
        extra = []
        if dec.get("grade"):
            extra.append("색감 맞춤")
        if dec["p"].get("ramp"):
            extra.append("속도 맞춤")
        name = sw.METHOD_NAMES.get(dec["method"], dec["method"])
        return f"{name}" + (f": {txt}" if txt else "") + ("" if not extra else (", " if txt else ": ") + ", ".join(extra))

    def _toast(self, line):
        self.toasts.append(line)
        if self._toast_timer:
            self._toast_timer.cancel()

        def flush():
            lines, self.toasts = self.toasts, []
            if not lines:
                return
            head = f"이음매 {len(lines)}곳 정리" if len(lines) > 1 else "이음매 정리"
            self.api._notify({"type": "toast", "text": head + " — " + " / ".join(lines[:3]) +
                              (f" 외 {len(lines) - 3}곳" if len(lines) > 3 else "") + "  (Ctrl+Z로 되돌리기)"})
        self._toast_timer = threading.Timer(0.8, flush)
        self._toast_timer.daemon = True
        self._toast_timer.start()

    # ── 화면 (표시·자세히·바꾸기) ─────────────────────────
    def badges(self, tl, by):
        out = []
        for a, b in self.boundaries(tl, by):
            s = self.seam_of(tl, a, b)
            pair = (a.id, b.id)
            d = {"left": a.id, "right": b.id, "t": a.end}
            if pair in self.note:
                d.update(state="busy", label=self.note[pair])
            elif s:
                live = resolve.nfc_live(s, a, b)
                m = s.p.get("method", "")
                d.update(state="done" if live else "stale", method=m, label=sw.METHOD_NAMES.get(m, m),
                         pre=s.pre, post=s.post)
            elif not self.ok:
                d.update(state="off", label="이음매 엔진 없음")
            elif pair in self.errors:
                d.update(state="error", label="분석 못 함", error=self.errors[pair])
            else:
                d.update(state="none", label="처리 안 함")
            out.append(d)
        return out

    def detail(self, left, right):
        """자세히 보기: 방법별 순위·이유, 후보 목록, 지금 고른 것. 분석이 없으면 분석부터 넣는다."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        ar, br = self.orig(tl, a, b)
        key = self.akey(by, a.media, ar, b.media, br)
        res = self.load_res(key)
        s = self.seam_of(tl, a, b)
        cur = None
        if s:
            cur = {"method": s.p.get("method"), "pick": s.p.get("pick"), "opts": s.p.get("opts") or {}, "vi": s.p.get("vi"),
                   "info": s.info, "live": resolve.nfc_live(s, a, b), "pre": s.pre, "post": s.post,
                   "cut_a": (ar[1] - s.p.get("a_end", ar[1])) // sw.FRAME,
                   "cut_b": (s.p.get("b_start", br[0]) - br[0]) // sw.FRAME,
                   "grade": any(x.kind == "grade" and x.on for x in b.fx)}
        out = {"left": left, "right": right, "names": [os.path.basename(by[a.media].path), os.path.basename(by[b.media].path)],
               "current": cur, "rife": self.rife, "busy": (left, right) in self.note}
        if res is None:
            if not self.busy and self.ok:
                self._queue_analyze(tl, by, a, b, ar, br, key)
            out["analyzing"] = True
            return out
        out["methods"] = res["methods"]
        out["kind"] = res["kind"]
        out["cands"] = [dict(c, i=i) for i, c in enumerate(res["cands"])][:8]
        return out

    def choose(self, left, right, method, pick=None, opts=None, vi=None):
        """다른 방법·후보·옵션으로 바꾼다. 미리 시험해 둔 방법(vi)은 바로, 옵션을 바꾼 것은 계산한 뒤 적용."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        ar, br = self.orig(tl, a, b)
        key = self.akey(by, a.media, ar, b.media, br)
        res = self.load_res(key)
        m = {"key": method, "pick": pick, "opts": dict(opts or {})}
        if vi is not None and res and 0 <= vi < len(res.get("variants", [])):
            if self.busy:
                raise ValueError("다른 이음매를 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
            v = res["variants"][vi]
            self.api._log.info("이음매 방법 바꿈 %s → %s", (left, right), v["label"])
            self._prepare((left, right), v["dec"], (ar, br))
            return {"pending": (left, right) in self.note}
        if self.busy:
            raise ValueError("다른 이음매를 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
        if method == "plain":
            dec = {"method": "plain", "a_end": ar[1], "b_start": br[0], "pre": 0, "post": 0, "grade": None,
                   "p": {"method": "plain", "orig": ar + br}, "info": {}}
            self._prepare((left, right), dec, (ar, br))
            return {"pending": (left, right) in self.note}
        if res is None:
            raise ValueError("아직 분석이 끝나지 않았습니다")
        if method in ("morph", "dissolve") and pick is None:
            pick = next((x["pick"] for x in res["methods"] if x["key"] == method), None)
            m["pick"] = pick
        if method in ("morph", "dissolve"):
            m["opts"].setdefault("blend", method)
        if method == "overlap" and pick is None:
            m["pick"] = next((x["pick"] for x in res["methods"] if x["key"] == "overlap"), None)
        pa, pb = by[a.media].path, by[b.media].path
        jkey = "apply-" + key
        self.busy, self.busy_pair = jkey, (left, right)
        self.note[(left, right)] = "적용 중"

        def run(ctx):
            sj = sw.SeamJob(pa, ar, pb, br, a_fx=self._a_fx(a))
            try:
                sj._raw = res["raw"]
                return {"pair": (left, right), "key": key, "dec": self._decide(sj, res, m, ar, br),
                        "auto": False, "ranges": (ar, br)}
            finally:
                sj.close()
        api._q.add("seamapply", run, lane="seam", prio=10, key=jkey, label="이음매 적용")
        api._push_jobs()
        return {"pending": True}

    def reanalyze(self, left, right):
        """가장자리를 손으로 옮겨 풀린 이음매: 지금 자리를 새 기준으로 다시 분석하고 가장 나은 방법을 적용."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        if self.busy:
            raise ValueError("다른 이음매를 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
        ar, br = _rng(a), _rng(b)
        s = self.seam_of(tl, a, b)
        key = self.akey(by, a.media, ar, b.media, br)
        if s:      # 지금 자리를 기준으로 다시: 기존 처리를 기록만 바꿔 둔다 (자르기는 그대로)
            with api._lock:
                api._ed.do("set_nfc_seam", left=a.id, right=b.id, a_end=ar[1], b_start=br[0],
                           p={"method": "plain", "orig": ar + br}, media_dur=api._ed.media_dur())
            tl = api._ed.timeline
            (_, a), (_, b) = tl.find(left), tl.find(right)
        self._queue_analyze(tl, by, a, b, ar, br, key, auto=True)
        return {"pending": True}

    # ── 재생용 화면 만들기 ────────────────────────────────
    def _queue_renders(self, p):
        tl, by = p.timeline, p.media_by_id()
        sigs = {m.id: m.sig for m in p.media}
        pos = {c.id: c for _, c in tl.clips()}
        look = (tl.fps, tl.size)
        api = self.api
        for s in tl.seams:
            if s.kind != "nfc" or not (s.pre or s.post):
                continue
            a, b = pos.get(s.left), pos.get(s.right)
            if not resolve.nfc_live(s, a, b) or not s.p.get("cand"):
                continue
            k = resolve.seam_key(s, a, b, sigs, look)
            out = prep.render_path(self.root, k)
            if os.path.exists(out) or self.fails.get(k, 0) >= 2:
                continue
            o = s.p["orig"]
            pa, pb = by[a.media].path, by[b.media].path
            near = 9 if abs(a.end - api.pos) < 30 * TPS else 7

            def run(ctx, s=s, a=a, b=b, out=out):
                return self._render_zone(ctx, s, a, b, by, out)
            api._q.add("seamzone", run, lane="seam", prio=near, key=k, label="이음매 화면")
        # 뒤 클립 전체 색감 맞춤 (소재 전체를 한 번)
        done = set()
        for t in tl.tracks:
            if t.kind != "video":
                continue
            for c in t.clips:
                if c.kind != "media" or c.media not in by or by[c.media].kind != "video":
                    continue
                k = resolve.fx_key(sigs.get(c.media, c.media), c.fx)
                if not k or k in done or not any(x.kind in ("grade", "color_match") and x.on for x in c.fx):
                    continue
                done.add(k)
                out = prep.render_path(self.root, k)
                if os.path.exists(out) or self.fails.get(k, 0) >= 2:
                    continue
                near = 8 if c.start <= api.pos < c.end else 6

                def run(ctx, c=c, out=out, path=by[c.media].path):
                    return self._render_fx(ctx, c, path, out)
                api._q.add("fxr", run, lane="seam", prio=near, key=k, label="색감 맞춤 화면")

    def _render_zone(self, ctx, s, a, b, by, out):
        """이음매 처리 구간 화면 (엔진으로 다시 계산해 그 구간만)."""
        if os.path.exists(out):
            return out
        o = s.p["orig"]
        sj = sw.SeamJob(by[a.media].path, o[:2], by[b.media].path, o[2:], a_fx=self._a_fx(a))
        try:
            opts = dict(s.p.get("opts") or {})
            if not s.p.get("ramp"):
                opts["speed"] = False
            dec = sj.decide(s.p["cand"], opts)
            if (dec["a_end"], dec["b_start"], dec["pre"], dec["post"]) != (s.p["a_end"], s.p["b_start"], s.pre, s.post):
                self.api._log.warning("이음매 다시 계산한 자리가 다름 %s %s", s.id,
                                      (dec["a_end"], dec["b_start"], dec["pre"], dec["post"]))
            g = self._load_grade(s, b_clip=b)
            if g is not None:
                dec["plan"].grade = g
            t0 = time.time()
            r = sw.render_zone(out, sj, dec, sw.best_method(), ctx)
            self.api._log.info("이음매 처리 화면 완성 %s (%s, %d장, %s, %.1f초)", s.id, s.p.get("method"),
                               len(dec["a_pos"]) + len(dec["b_pos"]), sw.best_method(), time.time() - t0)
            return r
        finally:
            sj.close()

    def _render_fx(self, ctx, c, path, out):
        """클립 전체 색감 맞춤 화면 (소재 전체를 한 번)."""
        if os.path.exists(out):
            return out
        fn = self._a_fx(c)
        if fn is None:
            raise RuntimeError("효과를 계산할 수 없습니다")
        t0 = time.time()
        r = sw.render_fx(out, path, fn, ctx)
        self.api._log.info("색감 맞춤 화면 완성 %s (%.1f초)", os.path.basename(path), time.time() - t0)
        return r

    def _load_grade(self, s, b_clip):
        fx = next((x for x in (b_clip.fx if b_clip else ()) if x.id == ops.SEAM_GRADE), None)
        return sw.load_obj(self.root, fx.p.get("gk")) if fx else None

    def _regrade(self, clip):
        """색감 맞춤 계산 파일이 없어졌을 때: 그 클립 앞 이음매 설정으로 다시 계산해 같은 이름으로 둔다."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        fx = next((x for x in clip.fx if x.id == ops.SEAM_GRADE), None)
        s = next((x for x in tl.seams if x.right == clip.id and x.kind == "nfc"), None)
        if not fx or not s or not s.p.get("cand"):
            raise RuntimeError("색감 맞춤을 다시 계산할 이음매를 찾지 못했습니다")
        _, a = tl.find(s.left)
        o = s.p["orig"]
        sj = sw.SeamJob(by[a.media].path, o[:2], by[clip.media].path, o[2:], a_fx=sw.fx_chain(self.root, a.fx))
        try:
            dec = sj.decide(s.p["cand"], s.p.get("opts") or {})
            g = sj.b_grade(dec)
            if g is None:
                raise RuntimeError("색감 맞춤을 다시 계산하지 못했습니다")
            import pickle
            path = sw.obj_path(self.root, fx.p["gk"])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "wb") as f:
                pickle.dump(g.grade, f, protocol=4)
            os.replace(path + ".part", path)
        finally:
            sj.close()


class _Cancel:
    """엔진의 cancel.is_set() 모양으로 작업 멈춤을 알린다."""

    def __init__(self, ctx):
        self.ctx = ctx

    def is_set(self):
        try:
            self.ctx.check()
            return False
        except Exception:      # noqa: BLE001
            return True

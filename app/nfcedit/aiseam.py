"""① 컷 연결 눈 검사와 다시 고치기 (중간본 42).

컷 체크리스트로 처리한 자리마다: 처리가 끝나 화면이 다 만들어지면 최종 화면에서 고른 장면을 AI에게 보여 주고,
문제라고 하면 NFC가 시험해 둔 다른 방법으로 다시 처리한다 (최대 MAX_TRY번). 그래도 남으면 가장 나은 결과를 두고
컷 체크리스트에 남은 문제를 적는다.

원칙
- AI는 '무엇이 문제인지'만 고른다. 어떤 방법으로 바꿀지와 모든 숫자는 NFC가 잰 값으로 정한다.
- 자체 검사를 통과한 방법만 쓴다. 사용자가 고른 것(다른 숏·색 맞춤·정지 구간)은 바꾸지 않는다.
- AI를 못 쓰면(꺼짐·한도·실패) 아무것도 바꾸지 않고 API 없이 쓰던 때와 같다.
- 두 AI의 판단이 다르면 고치지 않고 '확인 필요'로 남긴다.
- 사용자가 그 자리를 손대면(방법 바꿈·자르기·되돌리기) 바로 손을 뗀다.
"""
from __future__ import annotations

import json
import os
import threading

from nfcore import ops, resolve

from . import aicheck as ac, aiapi, prep, seamwork as sw

MAX_TRY = 2                  # 다시 고치기 최대 횟수
BEFORE, AFTER = 12, 24       # 컷 앞뒤로 볼 장 수 (aicheck.SEAM_OFFSETS 의 양 끝)
LINE_SURE = 0.55             # 가장자리 줄은 약함(1)이어도 이만큼 확신하면 문제로 (2026-12-22 시험: 약함으로 본 11·12·15번이 진짜였다)
RES_VER = 1

# 문제마다 되도록 피할 방법과, NFC가 재어 둔 점수에서 볼 항목
AVOID = {"double": {"dissolve", "overlap", "morph"}, "warp": {"morph"}, "line": set(), "jump": {"cut"},
         "tone": set(), "blur": {"dissolve", "overlap", "morph"}, "sharp": set()}
PART = {"double": "blur", "warp": "wobble", "jump": "pop", "tone": "tone", "blur": "blur"}


# ── 판단 ──────────────────────────────────────────────────
def problems(issues):
    """AI 답에서 문제로 볼 것: 보통 정도 이상 + 확신하는 가장자리 줄."""
    got = ac.found(issues)
    return got + [i for i in issues if i["code"] == "line" and i["severity"] == 1 and i["sure"] >= LINE_SURE]


def combine(reads, over=(False, 0.0)):
    """받은 답들 → {"state": ok|bad|check, "issues", "by"}. reads: [(누구, read_seam 결과)], over: NFC가 잰 과선명."""
    probs = [(w, problems(r["issues"])) for w, r in reads]
    state, issues = "ok", []
    if len(probs) == 2 and not ac.agree(*[[dict(i, severity=max(2, i["severity"])) for i in p] for _w, p in probs]):
        state = "check"
    seen = set()
    for _w, p in probs:
        for i in p:
            if i["code"] not in seen:
                seen.add(i["code"])
                issues.append(i)
    if state == "ok" and issues:
        state = "bad"
    if over[0]:
        issues = issues + [{"code": "sharp", "t": [1, 4], "where": f"앞뒤 원본보다 약 {over[1]:.1f}배", "severity": 2, "sure": 1.0}]
        state = "bad" if state != "check" else state
    return {"state": state, "issues": issues, "by": {w: [i["code"] for i in p] for w, p in probs}}


def badness(rec):
    """남은 문제의 크기 (작을수록 좋음)."""
    return sum({1: 1, 2: 2}.get(i["severity"], 5) for i in rec["issues"])


def choose_next(codes, res, used):
    """다음에 쓸 방법. codes: 문제 항목들, res: 방법 시험 결과, used: 이미 써 본 {(방법, 후보)} — 같은 방법의 다른 후보는 뒤로.
    → (시험 번호 vi, 피하고 싶은 방법뿐인지) 또는 (None, True)."""
    avoid = set().union(*[AVOID.get(c, set()) for c in codes]) if codes else set()
    parts = [PART[c] for c in codes if c in PART]
    tried, best = {k for k, _p in used}, None
    for n, m in enumerate(res.get("methods") or []):
        if m["key"] in ("plain", "hardcut") or not m.get("ok") or (m["key"], m.get("pick")) in used:
            continue
        sc = (res["variants"][m["vi"]].get("score") or {})
        k = (m["key"] in avoid, m["key"] in tried, round(sum(sc.get(p, 0) for p in parts), 1), n)
        if best is None or k < best[0]:
            best = (k, m["vi"])
    return (best[1], best[0][0]) if best else (None, True)


def names(issues):
    return ", ".join(dict.fromkeys(ac.SEAM_CODES[i["code"]] for i in issues))


def describe(rec):
    """컷 체크리스트·패널에 보일 한 줄."""
    if not rec:
        return ""
    st, n = rec["state"], rec.get("tries", 0)
    where = next((i["where"] for i in rec.get("issues") or [] if i.get("where")), "")
    if st == "ok":
        return "AI 검사: 문제 없음" + (f" ({rec['first']} → {n}번 다시 고침)" if rec.get("first") else "")
    if st == "bad":
        return f"AI 검사: 남은 문제 — {names(rec['issues'])}" + (f" ({where})" if where else "") + \
            (f" · 더 고치지 못함: {rec['why']}" if rec.get("why") else f" · {n}번 다시 고쳤지만 남음" if n else "")
    if st == "check":
        who = " · ".join(f"{aiapi.PROVIDERS[w]['name']}: {', '.join(ac.SEAM_CODES[c] for c in cs) or '문제 없음'}"
                         for w, cs in (rec.get("by") or {}).items())
        return f"AI 검사: 확인 필요 — 두 AI의 판단이 다름 ({who})"
    return "AI 검사를 하지 못함" + (f": {rec['why']}" if rec.get("why") else "")


# ── 최종 화면에서 장면 꺼내기 ────────────────────────────────
class Shots:
    """이음매 앞뒤의 '실제로 보게 될 화면'과 같은 자리의 원본. 번호 i: 0..n-1, cut = 뒤 영상 첫 장."""

    def __init__(self, plan):
        from nfc import cadence, io as nio
        self.p = plan
        self.cut, self.n = plan["cut"], plan["n"]
        self._src, self._memo = {}, {}
        self._new = lambda path, raw: nio.FrameSource(path) if raw else cadence.Retimed(nio.FrameSource(path), sw.cadence_of(path))

    def _read(self, path, i, raw):
        k = (path, i)
        if k not in self._memo:
            s = self._src.get(path)
            if s is None:
                s = self._src[path] = self._new(path, raw)
                if not raw:
                    s.method = "opencv"
            f = s.get(i)
            size = sw.view_size(f.shape[1], f.shape[0])
            if (f.shape[1], f.shape[0]) != size:
                import cv2
                f = cv2.resize(f, size, interpolation=cv2.INTER_AREA)
            self._memo[k] = f.copy()
        return self._memo[k]

    def orig(self, i):
        o = i - self.cut
        path, at = (self.p["a"], self.p["a_end"] + o) if o < 0 else (self.p["b"], self.p["b_start"] + o)
        return self._read(path, at, False)

    def get(self, i):
        o, p = i - self.cut, self.p
        if p["zone"] and -p["pre"] <= o < p["post"]:
            return self._read(p["zone"], p["pre"] + o, True)
        fx, at = (p["a_fx"], p["a_end"] + o) if o < 0 else (p["b_fx"], p["b_start"] + o)
        return self._read(fx, at, True) if fx else self.orig(i)

    def close(self):
        for s in self._src.values():
            if hasattr(s, "close"):
                s.close()


def ask_parts(sh, kind):
    ref_a, ref_b = sh.orig(sh.cut - 1), sh.orig(sh.cut)
    parts = ac.seam_layout(sh.get, sh.cut, sh.n, ref_a, ref_b, sh.orig) + ac.seam_ask(kind)
    after = [sh.get(sh.cut + o) for o in (1, 4) if sh.cut + o < sh.n]
    return parts, ac.over_sharp(after, ref_a, ref_b)


# ── 자리마다 검사 → 다시 고치기 ───────────────────────────────
class SeamEye:
    def __init__(self, desk):
        self.desk, self.api = desk, desk.api
        self.want = {}           # (left, right) → 진행 중인 검사
        self.saved = {}          # 화면 열쇠 → 결과 (캐시 폴더에도 남긴다)
        self.last = {}           # (left, right) → (결과, 그때의 처리) — 앞 클립의 색만 바뀌어 화면 열쇠가 달라져도 보이게
        self.sent = {}           # 다시 고치기·되돌리기로 이음매 계산에 넘긴 자리 → {"dead"} (만드는 동안 사용자가 되돌리면 적용하지 않는다)
        self.sum = None          # 이번 묶음의 셈 (다 끝나면 한 번 알림)
        self._lock = threading.RLock()

    def on(self):
        return self.api.ai_feat_on("seam")

    # 시작·그만두기
    def add(self, pair, kind, merge=None, fix=True):
        with self._lock:
            self.want[pair] = {"kind": "cont" if kind == "cont" else "shot", "mk": merge, "tries": 0, "log": [], "used": set(),
                               "busy": False, "key": None, "todo": None, "back": None, "fix": fix, "full": False}
            if self.sum is None:
                self.sum = {"n": 0, "ok": 0, "fixed": 0, "bad": 0, "check": 0, "err": 0, "usd": 0.0}

    def drop(self, pair=None):
        """사용자가 그 자리를 손댐 (pair 없으면 모두) → 손을 뗀다."""
        with self._lock:
            for p in [pair] if pair else list({**self.want, **self.sent}):
                self.want.pop(p, None)
                if p in self.sent:
                    self.sent[p]["dead"] = True
        self._maybe_done()

    def keys(self):
        return {p: (self._now(p) or [None])[-1] for p in list({**self.want, **self.sent})}

    def changed(self, before):
        """되돌리기·다시 하기 뒤: 모습이 달라진 자리는 손을 뗀다 (되돌린 것을 다시 고치지 않게)."""
        now = self.keys()
        for p, k in before.items():
            if now.get(p) != k:
                self.drop(p)

    def stopped(self, pair):
        """desk 가 적용하기 바로 전에 묻는다: 다시 고치는 동안 사용자가 그 자리를 손댔으면 True (적용하지 않음)."""
        x = self.sent.pop(pair, None)
        return bool(x and x["dead"])

    def waits(self, clip_id):
        """이 클립이 뒤 클립인 자리를 아직 검사·다시 고치는 중인지 (그 결과가 이 클립의 모습을 바꿀 수 있다)."""
        return any(p[1] == clip_id for p in self.want)

    # 지금 상태
    def _now(self, pair):
        """→ (p, tl, by, a, b, s, 화면 열쇠) 또는 None (자리가 없거나 풀림)."""
        p = self.api._ed.project
        tl, by = p.timeline, p.media_by_id()
        try:
            (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
        except KeyError:
            return None
        s = self.desk.seam_of(tl, a, b)
        if not s or not resolve.nfc_live(s, a, b):
            return None
        sigs = {m.id: m.sig for m in p.media}
        return p, tl, by, a, b, s, resolve.seam_key(s, a, b, sigs, (tl.fps, tl.size))

    def _busy(self, pair):
        d, tag = self.desk, "-".join(pair)
        return (pair in d.go or pair in d.note or pair in d.after or pair in d.sharp_wait or pair in d.analyzing
                or any(j.tag == tag for j in self.api._q.pending()))

    @staticmethod
    def processed(s, b):
        """AI가 볼 처리가 있는지 (아무것도 하지 않은 그냥 붙이기는 볼 것이 없다)."""
        return s.p.get("method") != "plain" or any(x.id == ops.SEAM_MATCH and x.on for x in b.fx)

    def _plan(self, got):
        """보낼 장면을 읽을 파일들. 아직 만드는 중이면 None."""
        p, tl, by, a, b, s, _k = got
        sigs = {m.id: m.sig for m in p.media}
        root = self.desk.root

        def fx(c):
            k = resolve.fx_key(sigs.get(c.media, c.media), c.fx)
            if not k:
                return None, True
            f = prep.render_path(root, k)
            return f, os.path.exists(f)
        (fa, oka), (fb, okb) = fx(a), fx(b)
        zone = None
        if (s.pre or s.post) and s.p.get("cand"):
            zone = prep.render_path(root, resolve.seam_key(s, a, b, sigs, (tl.fps, tl.size)))
            if not os.path.exists(zone):
                return None
        if not (oka and okb):
            return None
        F = sw.FRAME
        cut, after = min(BEFORE, a.dur // F), min(AFTER + 1, b.dur // F)
        return {"a": by[a.media].path, "b": by[b.media].path, "a_fx": fa, "b_fx": fb, "zone": zone,
                "pre": s.pre // F if zone else 0, "post": s.post // F if zone else 0,
                "a_end": (a.src_in + a.dur) // F, "b_start": b.src_in // F, "cut": cut, "n": cut + after}

    # 할 일 찾기 (편집이 바뀌거나 일이 끝날 때마다)
    def scan(self):
        """준비된 자리의 검사를 넣는다 (net 줄이라 이음매 계산과 함께 돈다)."""
        if not self.want:
            return
        if not self.on():
            for pair, w in list(self.want.items()):
                if not w["busy"] and w["back"] is None and not self._busy(pair):
                    self._no_more(pair, w, self.api.ai_why() or "AI 검사를 껐습니다")
            return
        for pair, w in list(self.want.items()):
            if w["busy"] or w["todo"] or w["back"] is not None or self._busy(pair):
                continue
            with self.api._lock:
                got = self._now(pair)
                if not got or (w["key"] and w["key"] != got[6] and not w.get("moving")) or not self.processed(got[5], got[4]):
                    plan = False                          # 사용자가 바꿨거나 볼 것이 없음
                else:
                    plan = self._plan(got)
            if plan is False:
                self.drop(pair)
            elif plan:
                self._ask(pair, w, got[6], plan)

    def _no_more(self, pair, w, why):
        """도중에 AI를 쓸 수 없게 됨 (한도·끔): 확인하지 못한 다시 고치기는 남기지 않고, 확인한 것 중 가장 나은 결과로."""
        with self.api._lock:
            got = self._now(pair)
        if not got or (w["key"] and w["key"] != got[6] and not w.get("moving")):
            self.drop(pair)
            return
        w["todo"], none = None, {"state": "none", "issues": [], "why": why}
        if w["log"]:
            if w.get("moving"):
                w.update(moving=False, key=got[6])
                w["log"].append({"key": got[6], "rec": none, "bad": 1e9, "m": self._method(pair)})
            self._settle(pair, w, why=why)
        else:
            self._finish(pair, w, none, save=False)

    def _ask(self, pair, w, key, plan):
        w.update(busy=True, key=key, moving=False)
        api = self.api

        def run(ctx):
            sh = Shots(plan)
            try:
                parts, over = ask_parts(sh, w["kind"])
            finally:
                sh.close()
            rs = api.ai_ask("컷 연결 검사", "", max_tokens=1000, system=ac.SEAM_SYS, ctx=ctx, parts=parts,
                            schema=ac.SEAM_SCHEMA, feature="seam")
            reads, usd = [], sum(r.get("usd") or 0 for r in rs)
            for r in rs:
                try:
                    reads.append((r["who"], ac.read_seam(r["text"])))
                except aiapi.AIError:
                    api._log.warning("AI 컷 연결 검사 %s: 답을 읽지 못함 (%s)", pair, r["who"])
            if not reads:
                raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
            return {"rec": combine(reads, over), "usd": usd, "over": over}

        def safe(ctx):
            try:
                return run(ctx)
            except aiapi.AIError as e:
                return {"err": str(e)}
        jkey = "aiseam-" + "-".join(pair)
        api._after[jkey] = lambda job: self._got(pair, w, key, job.result)
        api._q.add("ai", safe, lane="net", prio=5, key=jkey, label="AI 컷 연결 검사")
        api._notify({"type": "seams"})

    def on_fail(self, job):
        """검사 일이 그만두어지거나 예상 밖으로 실패함 → 그 자리는 손을 뗀다."""
        for pair in list(self.want):
            if job.key == "aiseam-" + "-".join(pair):
                self._finish(pair, self.want[pair], {"state": "none", "issues": [], "why": "검사를 마치지 못했습니다"}, save=False)

    # 답이 옴
    def _got(self, pair, w, key, r):
        if self.want.get(pair) is not w:
            return                                        # 그사이 사용자가 손댐
        w["busy"] = False
        if self.sum is not None:
            self.sum["usd"] += r.get("usd") or 0.0
        if r.get("err"):
            self.api._log.warning("AI 컷 연결 검사 못 함 %s: %s", pair, r["err"])
            rec = {"state": "none", "issues": [], "why": r["err"]}
            if w["log"]:                                  # 다시 고친 뒤의 검사를 못 함 → 처음 결과로 되돌린다
                w["log"].append({"key": key, "rec": rec, "bad": 1e9, "m": self._method(pair)})
                self._settle(pair, w, why=r["err"])
            else:
                self._finish(pair, w, rec, save=False)
            return
        rec = r["rec"]
        with self.api._lock:
            got = self._now(pair)
        if not got or got[6] != key:
            self.drop(pair)
            return
        s = got[5]
        m = self._method(pair)
        w["log"].append({"key": key, "rec": rec, "bad": badness(rec), "m": m})
        w["used"].add((m["method"], m["pick"]))
        self.api._log.info("AI 컷 연결 검사 %s (%s, %d번째): %s %s · 과선명 %.2f배", pair, s.p.get("method"), len(w["log"]),
                           rec["state"], [(i["code"], i["severity"], i["sure"]) for i in rec["issues"]], r["over"][1])
        if rec["state"] == "bad" and w["fix"] and w["tries"] < MAX_TRY:
            w["todo"] = [i["code"] for i in rec["issues"]]        # 이음매 계산이 비면 step()이 다시 고친다
            self.api._schedule_reload(0, bg=True)
            self.api._notify({"type": "seams"})
            return
        self._settle(pair, w)

    def _method(self, pair):
        """지금 붙어 있는 방법 (나중에 이 결과로 되돌릴 수 있게)."""
        got = self._now(pair)
        if not got:
            return {"method": None, "pick": None, "sharp": False}
        _p, _tl, _by, _a, b, s, _k = got
        return {"method": s.p.get("method"), "pick": s.p.get("pick"), "opts": dict(s.p.get("opts") or {}),
                "vi": s.p.get("vi"), "aopts": dict(s.p.get("aopts") or {}),
                "sharp": any(x.id == ops.SEAM_MATCH and x.on and (x.p.get("sharp") or 0) > 0 for x in b.fx)}

    # 다시 고치기·되돌리기 (이음매 계산 줄이 비었을 때 하나씩)
    def step(self):
        """다시 고치거나 되돌릴 자리가 있으면 하나 시작하고 True."""
        d = self.desk
        for pair, w in list(self.want.items()):
            if w["busy"] or not (w["todo"] or w["back"] is not None) or d.busy or d.analyzing or self._busy(pair):
                continue
            with self.api._lock:
                got = self._now(pair)
            if not got or got[6] != w["key"]:
                self.drop(pair)
                continue
            if w["back"] is not None:
                best, rec = w["log"][w["back"]], w["rec"]
                try:
                    ok = self._restore(pair, w, best, got)
                except Exception:      # noqa: BLE001
                    self.api._log.exception("AI 검사 뒤 되돌리기 실패 %s", pair)
                    ok = False
                if ok:
                    self.api._log.info("AI 검사 %s: 처음보다 나아지지 않아 %d번째 결과로 되돌림", pair, w["back"] + 1)
                    self._finish(pair, w, rec, key=best["key"])
                    return True
                self._finish(pair, w, dict(w["log"][-1]["rec"], tries=w["tries"], first=rec.get("first", "")))
                continue
            try:
                if self._refix(pair, w, got):
                    return True
            except Exception:      # noqa: BLE001  다시 고치지 못해도 지금 결과는 그대로
                self.api._log.exception("AI 검사 뒤 다시 고치기 실패 %s", pair)
            w["todo"] = None
            self._settle(pair, w)
        return False

    def _refix(self, pair, w, got):
        p, tl, by, a, b, s, _k = got
        d, codes = self.desk, w["todo"]
        cur = self._method(pair)
        if "sharp" in codes and cur["sharp"]:            # 과선명: 따로 건 선명도 맞춤을 뗀다
            w.update(todo=None, tries=w["tries"] + 1, moving=True, nosharp=True)
            self._drop_sharp(pair, w, b)
            return True
        if w["kind"] != "cont":
            return False                                  # 다른 숏은 자르지도 섞지도 않는다 (사용자가 고른 그대로)
        ar, br = d.orig(tl, a, b)
        res = d.load_res(d.rkey(by, a, ar, b, br, s))
        if codes == ["sharp"] and cur["opts"].get("sharp") is not False:
            w.update(todo=None, tries=w["tries"] + 1, moving=True, nosharp=True)
            self._go(pair, w, lambda: d.choose(*pair, cur["method"], cur["pick"], dict(cur["opts"], sharp=False)))
            return True
        vi, poor = choose_next(codes, res, w["used"]) if res else (None, True)
        can_full = not w["full"] and not cur["aopts"].get("no_blend") and (res is None or (res.get("skipped") and not res.get("full")))
        if poor and can_full:                             # 건너뛴 방법까지 시험한 뒤 다시 고른다
            w["full"] = True
            self.api._log.info("AI 검사 %s: %s → 건너뛴 방법까지 시험", pair, codes)
            d.more(*pair)
            return True
        if vi is None:
            return False
        v = res["variants"][vi]
        w.update(todo=None, tries=w["tries"] + 1, moving=True)
        self.api._log.info("AI 검사 %s: %s → '%s'(으)로 다시 고침 (%d/%d)", pair, codes, v["label"], w["tries"], MAX_TRY)
        self._apply(pair, w, v["dec"], (ar, br), sharp=cur["sharp"] and not w.get("nosharp"))
        return True

    def _go(self, pair, w, fn):
        """desk 의 일을 부른다 — 되돌리기 묶음은 컷 체크리스트 작업과 같은 것으로."""
        fn()
        self.sent[pair] = {"dead": False}
        if w["mk"]:
            self.desk.flow[pair] = w["mk"]

    def _apply(self, pair, w, dec, ranges, sharp):
        d = self.desk
        if sharp:
            d.sharp_req[pair] = True
            d.sharp_wait.add(pair)
        if w["mk"]:
            d.flow[pair] = w["mk"]
        self.sent[pair] = {"dead": False}
        d._prepare(pair, json.loads(json.dumps(dec)), ranges, msg="")

    def _drop_sharp(self, pair, w, b):
        fx = next(x for x in b.fx if x.id == ops.SEAM_MATCH)
        with self.api._lock:
            if (fx.p.get("strength") or 0) > 0:           # 색 맞춤은 남기고 선명도만
                from nfcore.model import Fx
                self.api._ed.do("set_fx", merge=w["mk"], clip_id=b.id, fx=Fx("color_match", ops.SEAM_MATCH, p=dict(fx.p, sharp=0.0)))
            else:
                self.api._ed.do("del_fx", merge=w["mk"], clip_id=b.id, fx_id=ops.SEAM_MATCH)
        self.api._log.info("AI 검사 %s: 지나치게 날카로움 → 선명도 맞춤을 뗌", pair)
        self.api._changed_async()

    # 마무리
    def _settle(self, pair, w, why=""):
        """더 고칠 수 없음 → 가장 나은 결과를 남긴다 (지금 것이 아니면 되돌린다)."""
        log = w["log"]
        i = min(range(len(log)), key=lambda k: (log[k]["bad"], k))
        best, now = log[i], log[-1]
        rec = dict(best["rec"], tries=w["tries"], first=names(log[0]["rec"]["issues"]) if w["tries"] else "")
        if why:
            rec["why"] = why
        if best is not now and best["key"] != now["key"]:
            w.update(back=i, rec=rec)                     # 이음매 계산이 비면 step()이 되돌린다
            self.api._schedule_reload(0, bg=True)
            return
        self._finish(pair, w, rec, key=best["key"])

    def _restore(self, pair, w, best, got):
        d, m = self.desk, best["m"]
        _p, tl, by, a, b, _s, _k = got
        ar, br = d.orig(tl, a, b)
        for more in ({}, {"full": True}):
            res = d.load_res(d.akey(by, a.media, ar, b.media, br, dict(m.get("aopts") or {}, **more)))
            v = next((v for v in (res or {}).get("variants") or [] if (v["key"], v.get("pick")) == (m["method"], m["pick"])), None)
            if v:
                self._apply(pair, w, v["dec"], (ar, br), sharp=m["sharp"])
                return True
        return False

    def _finish(self, pair, w, rec, key=None, save=True):
        key = key or w["key"]
        if save and key:
            self._save(key, rec)
        with self._lock:
            if self.want.pop(pair, None) is None:
                return
            got = self._now(pair)
            self.last[pair] = (rec, self._sig(got, key, w) if got else None)
            if self.sum is not None:
                t = self.sum
                t["n"] += 1
                t["fixed" if rec["state"] == "ok" and w["tries"] else {"none": "err"}.get(rec["state"], rec["state"])] += 1
                if rec["state"] == "none":
                    t["why"] = rec.get("why")
        self.api._notify({"type": "seams"})
        self.api._schedule_reload(0, bg=True)             # 기다리던 다음 자리로
        self._maybe_done()

    def _maybe_done(self):
        with self._lock:
            t = self.sum
            if t is None or self.want:
                return
            self.sum = None
        if not t["n"]:
            return
        parts = [f"문제 없음 {t['ok']}곳" if t["ok"] else "", f"찾아서 고침 {t['fixed']}곳" if t["fixed"] else "",
                 f"남은 문제 {t['bad']}곳" if t["bad"] else "", f"확인 필요 {t['check']}곳" if t["check"] else "",
                 f"검사 못 함 {t['err']}곳 ({t.get('why')})" if t["err"] else ""]
        text = f"AI 검사 {t['n']}곳 끝 — " + " · ".join(x for x in parts if x) + f" (약 ${t['usd']:.2f})"
        self.api._log.info(text)
        self.api._notify({"type": "aiseam", "text": text, "left": t["bad"] + t["check"], "err": bool(t["err"])})

    # 결과 보기
    @staticmethod
    def _sig(got, key, w):
        """이 자리 처리의 이름 (앞 클립의 색 등은 빼고). 되돌리는 중이면 아직 바뀌기 전이라 방법으로 적는다."""
        m = w["log"][w["back"]]["m"] if w and w["back"] is not None else None
        return (m["method"], m["pick"]) if m else (got[5].p.get("method"), got[5].p.get("pick"))

    def _path(self, key):
        return os.path.join(self.desk.root, "seam", f"ai{RES_VER}-{key}.json")

    def _save(self, key, rec):
        self.saved[key] = rec
        try:
            os.makedirs(os.path.dirname(self._path(key)), exist_ok=True)
            with open(self._path(key) + ".part", "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False)
            os.replace(self._path(key) + ".part", self._path(key))
        except OSError:
            pass

    def load(self, key):
        if key not in self.saved:
            try:
                with open(self._path(key), encoding="utf-8") as f:
                    self.saved[key] = json.load(f)
            except (OSError, ValueError):
                self.saved[key] = None
        return self.saved[key]

    def view(self, pair):
        """→ {"state": busy|fix|ok|bad|check|none, "text"} 또는 None (검사하지 않은 자리)."""
        w = self.want.get(pair)
        if w:
            if w["todo"] or w.get("moving") or w["back"] is not None:
                return {"state": "fix", "text": f"AI가 찾은 문제를 다시 고치는 중 ({min(MAX_TRY, w['tries'] + (1 if w['todo'] else 0))}/{MAX_TRY})"}
            return {"state": "busy", "text": "AI가 확인하는 중" if w["busy"] else "AI 검사 기다리는 중"}
        got = self._now(pair)
        rec = self.load(got[6]) if got else None
        if rec is None and got and pair in self.last and self.last[pair][1] == (got[5].p.get("method"), got[5].p.get("pick")):
            rec = self.last[pair][0]
        return {"state": rec["state"], "text": describe(rec)} if rec else None

    def look(self, left, right):
        """컷 연결 패널의 'AI로 검사': 지금 화면만 보고 알려 준다 (사용자가 고른 방법은 바꾸지 않음)."""
        pair = (left, right)
        if not self.on():
            raise ValueError("AI 검사가 꺼져 있습니다. 오른쪽 '프로젝트' 칸의 AI API에서 켜 주세요")
        with self.api._lock:
            got = self._now(pair)
        if not got:
            raise ValueError("컷 연결 처리가 적용된 자리에서만 검사할 수 있습니다")
        if not self.processed(got[5], got[4]):
            raise ValueError("그냥 붙인 자리라 검사할 처리가 없습니다")
        if pair in self.want:
            return
        self.saved.pop(got[6], None)
        self.add(pair, got[5].p.get("tkind") or ("shot" if got[5].p.get("method") in ("plain", "hardcut") else "cont"), fix=False)
        self.scan()

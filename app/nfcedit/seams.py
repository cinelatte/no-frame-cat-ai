"""편집기의 컷 연결 처리 담당: 찾기 → 바로 적용 → 표시·바꾸기 → 재생용 화면 만들기.

- 기본 영상 트랙에서 서로 다른 소재가 맞닿은 자리마다 엔진(seamwork)으로 후보를 찾고,
  처음 보는 자리면 가장 나은 방법을 바로 적용한다 (되돌리기 한 번에 풀림).
- 적용한 것은 컷 연결(kind='nfc')로 남고, 처리 구간 화면과 뒤 클립 색감 맞춤은 뒤에서 만든다.
- 무거운 일은 한 번에 하나씩 (앞 컷 연결의 색감 맞춤이 뒤 컷 연결 계산에 들어가므로 시간 순서대로).
"""
from __future__ import annotations

import json
import os
import threading
import time

from nfcore import ops, resolve
from nfcore.jobs import Cancelled
from nfcore.model import Fx
from nfcore.resolve import cache_key
from nfcore.time import TPS

from . import aiseam
from . import prep
from . import seamwork as sw
from . import seamfit, seamkind, seampick, seamshot, stillcut

SEAM_VER = 12           # 12: 장면이 바뀌는 자리에서 잇기 · 생긴 카메라 움직임 · 11: 두 겹이면 불통과 · 잘 맞는 자리 더 시험 · 큰 쪽 해상도로 · 후보 영상 · 10: 선명도 강도를 컷 직후 여러 장으로 · 9: 틀을 1.5초에 걸쳐 원래대로, 손 작업과 같은 선명도·안개 넘기기 · 8           # 8: 인물 선명도·밝기 맞춤, 카메라 따라가기 겹치기(정지 그대로여도) · 7: 검은 띠 안만 고정 보정 · 가벼운 판단 대비 기준 (6: 바로 붙이기가 통과하면 섞는 방법 건너뜀·검사 범위 (5: 컷 체크리스트·클립 안 장면 전환 빼고 재기) (4: 이어진 시점·고정 보정·자체 검사)
# 점수가 거의 같으면 화면을 덜 건드리는 방법을 먼저: 디졸브·모핑은 이만큼 더한 것처럼 견준다
# (사용자 판단: 깔끔하게 이을 수 있으면 모핑·디졸브로 물컹하게 잇지 않는다)
PRIOR = {"dissolve": 0.3, "morph": 0.4, "overlap": 0.2}
SPOKEN = 0.5             # 말소리가 잘리는 자리는 이만큼 더한 것처럼
METHOD_ORDER = {"shot": -1, "cut": 0, "hardcut": 1, "plain": 2, "overlap": 3, "dissolve": 4, "morph": 5}
STILL_VER = 2
STILL_METHODS = ("hardcut", "plain")   # 끊어 잇는 자리에서만 정지 구간 줄이기를 제안한다


def sc_spike():
    from . import seamscore
    return seamscore.SPIKE_X


def _rng(c):
    return [c.src_in, c.src_in + c.dur]


class SeamDesk:
    def __init__(self, api):
        self.api = api
        self.res = {}            # 분석 열쇠 → 결과 {"cands", "kind", "methods", "raw"}
        self.seen = set()        # 이미 자동 처리했거나 처음부터 있던 자리 (left, right)
        self.busy = None         # 지금 돌고 있는 컷 연결 작업의 열쇠
        self.fails = {}          # 열쇠 → 실패 횟수 (같은 것을 계속 다시 하지 않게)
        self.note = {}           # (left, right) → 화면에 띄울 짧은 상태
        self.errors = {}         # (left, right) → 분석하지 못한 까닭
        self.fail_note = {}      # (left, right) → 자동으로 적용하지 않은 까닭과 방법
        self.kinds = {}          # 가벼운 분석 열쇠 → 판단 (seamkind.survey)
        self.sharps = {}         # 클립(소재·보이는 구간) 열쇠 → 선명도 재료 (regionmatch.sharp_stats)
        self.sharp_req = {}      # 컷 체크리스트에서 '이어짐 + 선명도 맞춤'을 고른 자리 → True (붙인 뒤 선명도 맞춤)
        self.sharp_wait = set()  # 선명도 맞춤을 계산 중인 자리
        self.kind_wait = set()
        self.go = {}             # 컷 체크리스트에서 '이어짐'으로 확인한 자리 (left, right) → {"color": bool}
        self.after = {}          # 적용한 뒤 할 정지 구간 처리 (left, right) → [(side, act)]
        self._table_told = None
        self.watch = set()       # 컷 체크리스트에 올릴 자리: 사용자가 영상을 불러오면서 생긴 이음새만 (편집으로 생긴 이음새는 판단·표시 안 함)
        self.announce = False    # 불러온 뒤 판단이 다 끝나면 체크리스트를 한 번 띄우라고 알릴지
        self.done_once = set()   # 컷 체크리스트에서 '이대로 작업'으로 보낸 자리 — watch에서 빼 둔다 (그 뒤 편집에는 관여하지 않음).
                                 # 되돌리기로 그 작업이 풀리면 다시 watch에 (확인 전), 다시 하기면 다시 뺀다
        self.analyzing = set()   # 무거운 분석(seam)을 넣어 둔 자리 — 같은 자리를 겹쳐 분석하지 않게
        self.tried = set()
        self.flow = {}           # 컷 체크리스트 한 번에서 이어지는 자동 작업: 자리 → 되돌리기 묶음 열쇠 (Ctrl+Z 한 번에 풀리게)
        self.choices = {}        # 컷 체크리스트에서 마지막으로 고른 것: 자리 → {kind, color, still{side: {choice, sec, cut}}}
        self._rows_info = {}     # 마지막 컷 체크리스트의 정지 구간 정보 (고른 것을 기억할 때 초를 같이 남기려고)
        self._flow_n = 0       # 컷 체크리스트로 정한 자리 중 사용자가 '방법 시험'을 누른 곳
        self._kinds_at = None
        self.busy_pair = None
        self.toasts = []
        self._toast_timer = None
        self.stills = {}         # 정지 찾기 열쇠 → {"a": 앞 끝 정지, "b": 뒤 시작 정지} (없으면 None)
        self.still_wait = set()
        self._tell_seen = set()
        self.pre = None          # 미리 하고 있는 방법 시험 {"key", "pair", "fast": 이미 '이대로 작업'을 누름}
        self.pre_done, self.pre_bad = set(), set()
        self.labels = {}         # 컷 연결 자리·적용 상태 → 이번에 남긴 느낌 (good/bad)
        self.tag_info = {}       # 클립 쪽 자리 열쇠 → 찾은 정지 (다른 쪽을 줄여 다시 찾는 동안에도 답을 기록하게)
        self.renews = []         # 소재를 고화질로 바꿔, 고른 방법 그대로 다시 만들 자리 [((left, right), 되돌리기 묶음)]
        self.ask = {}            # 후보를 보고 골라 달라고 한 자리 (left, right) → 까닭 (고르거나 다른 것으로 바꾸면 빠짐)
        self.notes = seampick.Notes(api._data)
        self._answers = None     # 알린 것·답한 것 (cache/seam/still_answers.json)
        self.eye = aiseam.SeamEye(self)       # AI 눈 검사와 다시 고치기 (꺼져 있으면 아무 일도 하지 않음)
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
                self.api._log.exception("컷 연결 엔진 준비 실패")
                self.ok = False
        try:                                  # 계산이 모든 코어를 다 차지하지 않게 (편집 화면 몫 하나는 남김, 결과는 같음)
            import cv2
            cv2.setNumThreads(max(1, (os.cpu_count() or 2) - 1))
        except Exception:      # noqa: BLE001
            pass
        self.api._log.info("컷 연결 엔진: %s, RIFE: %s", "사용" if self.ok else "없음", self.rife)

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

    def watch_import(self, p, old_ids, new_ids=None):
        """영상을 불러온 뒤: 새 클립이 한쪽이라도 들어간 이음새를 컷 체크리스트에 올린다. new_ids: 방금 넣은 클립만 볼 때 (미디어 목록에서 넣은 컷, 중간본 58-1)."""
        tl, by = p.timeline, p.media_by_id()
        add = {(a.id, b.id) for a, b in self.boundaries(tl, by) if (new_ids & {a.id, b.id} if new_ids is not None else a.id not in old_ids or b.id not in old_ids)}
        if add:
            self.watch |= add
            self.announce, self._table_told, self._kinds_at = True, None, None

    @staticmethod
    def seam_pairs(tl):
        """컷 연결 자리 (left, right) → 그 컷 연결."""
        return {(s.left, s.right): s for s in tl.seams if s.kind == "nfc"}

    def after_history(self, before, p, redo=False):
        """되돌리기·다시 하기 뒤: 체크리스트로 작업한 자리의 처리가 이번에 풀렸으면 다시 확인 전, 다시 생겼으면 뺀다."""
        now = self.seam_pairs(p.timeline)
        for pair, s in before.items():
            n = now.get(pair)
            if n is None or (n.p.get("method"), n.p.get("vi"), n.p.get("a_end"), n.p.get("b_start")) != (s.p.get("method"), s.p.get("vi"), s.p.get("a_end"), s.p.get("b_start")):
                self.ask.pop(pair, None)
                a, b = (p.timeline.find(i) for i in pair)
                if not redo and s.p.get("vi") is not None and a and b and a[1].start + a[1].dur == b[1].start:      # 클립째 없어졌거나 떨어졌으면 이음새를 되돌린 것이 아니다
                    self._note("undo", p.timeline, p.media_by_id(), pair, s, s.p.get("vi"), now=n)
        for pair in list(self.done_once):
            if pair in before and pair not in now:
                self.watch.add(pair)
            elif pair in now and pair not in before:
                self.watch.discard(pair)

    def seam_of(self, tl, a, b):
        return next((s for s in tl.seams if s.left == a.id and s.right == b.id and s.kind == "nfc"), None)

    def akey(self, by, a_media, a_rng, b_media, b_rng, opts=None):
        k = cache_key("seamA", SEAM_VER, by[a_media].sig, list(a_rng), by[b_media].sig, list(b_rng))
        return (k + ("-c0" if opts and opts.get("color") is False else "") + ("-k" if opts and opts.get("keep_still") else "")
                + ("-f" if opts and opts.get("full") else "") + ("-nb" if opts and opts.get("no_blend") else ""))

    @staticmethod
    def aopts(opts):
        """분석 열쇠에 들어가는 고른 것만 (컷 연결 기록 p["aopts"]에 남겨 패널·바꾸기에서 같은 분석을 찾는다)."""
        o = {}
        if opts and opts.get("color") is False:
            o["color"] = False
        for k in ("keep_still", "full", "no_blend"):
            if opts and opts.get(k):
                o[k] = True
        return o

    def rkey(self, by, a, ar, b, br, s=None):
        """이 자리의 분석 열쇠 (적용한 컷 연결이 있으면 그때 고른 것으로)."""
        o = dict((s.p.get("aopts") if s else None) or {})
        if not o.get("full"):          # '다른 방법도 시험'을 해 두었으면 그 결과로
            fk = self.akey(by, a.media, ar, b.media, br, dict(o, full=True))
            if fk in self.res or os.path.exists(self.res_path(fk)):
                return fk
        return self.akey(by, a.media, ar, b.media, br, o)

    def more(self, left, right):
        """바로 붙이기가 통과해 건너뛴 모핑·디졸브·겹치기까지 모두 시험한다 (적용은 사용자가 고를 때만)."""
        self.flow.pop((left, right), None)
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        if self.busy:
            raise ValueError("다른 컷 연결을 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
        ar, br = self.orig(tl, a, b)
        s = self.seam_of(tl, a, b)
        o = dict((s.p.get("aopts") if s else None) or {}, full=True)
        self._queue_analyze(tl, by, a, b, ar, br, self.akey(by, a.media, ar, b.media, br, o), opts=o)
        return {"pending": True}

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

    # ── 작업 전 컷 체크리스트 ────────────────────────────────────
    def kkey(self, by, a, b, ae=None, bs=None):
        return cache_key("seamK", seamkind.KIND_VER, by[a.media].sig, a.src_in + a.dur if ae is None else ae,
                         by[b.media].sig, b.src_in if bs is None else bs)

    def _kind_path(self, key):
        return os.path.join(self.root, "seam", "kind-" + key + ".json")

    def kind_at(self, tl, by, a, b):
        """처리한 자리도: 처리 전 자리(orig)의 판단."""
        ar, br = self.orig(tl, a, b)
        return self.kind_of(by, a, b, ar[1], br[0])

    def kind_of(self, by, a, b, ae=None, bs=None):
        key = self.kkey(by, a, b, ae, bs)
        if key not in self.kinds and os.path.exists(self._kind_path(key)):
            try:
                with open(self._kind_path(key), encoding="utf-8") as f:
                    self.kinds[key] = json.load(f)
            except (OSError, ValueError):
                pass
        return self.kinds.get(key)

    def pending(self, tl, by):
        """컷 체크리스트에 올릴 자리: 컷 연결 처리가 없고, 컷 체크리스트에서 '이어짐'으로 넘겨 분석 중인 자리도 아닌 곳."""
        if not (self.ok and self.auto):
            return []
        return [(a, b) for a, b in self.boundaries(tl, by)
                if (a.id, b.id) in self.watch and not self.seam_of(tl, a, b) and (a.id, b.id) not in self.go]

    def pending_view(self, tl, by):
        """위 막대·알림 띠: 확인 전 자리 수, 그중 애매한 곳, 컷 체크리스트를 열 수 있는 자리 수."""
        pend = self.pending(tl, by)
        amb = sum(1 for a, b in pend if (self.kind_of(by, a, b) or {}).get("amb"))
        ready = all(self.kind_of(by, a, b) for a, b in pend) if pend else True
        total = (len(pend) + sum(1 for a, b in self.boundaries(tl, by) if (s := self.seam_of(tl, a, b)) and s.kind == "nfc")
                 if self.ok and self.auto else 0)        # 컷 체크리스트에 나오는 줄 수 (편집으로 생긴 이음새는 빼고)
        still = bool(pend and ready and self.announce and not all(self._still_ready(tl, by, a, b) for a, b in pend))      # 정지 구간을 마저 찾는 중 (끝나면 창이 열린다)
        return {"seam_pending": len(pend), "seam_amb": amb, "seam_ready": ready, "seam_wait": still, "seam_total": total}

    def _queue_kinds(self, tl, by):
        for a, b in self.pending(tl, by):
            key = self.kkey(by, a, b)
            if self.kind_of(by, a, b) or key in self.kind_wait or self.fails.get(key, 0) >= 2:
                continue
            ma, mb = by[a.media], by[b.media]
            if not (os.path.exists(ma.path) and os.path.exists(mb.path)):
                continue
            self.kind_wait.add(key)
            ae, bs = (a.src_in + a.dur) / TPS, b.src_in / TPS

            ca = (ma.path, ma.sig, a.src_in, a.dur)
            cb = (mb.path, mb.sig, b.src_in, b.dur)

            def run(ctx, pa=ma.path, pb=mb.path, ae=ae, bs=bs, key=key, pair=(a.id, b.id), ca=ca, cb=cb):
                from .media import tools
                ff = tools()[0]
                kind = seamkind.survey(ff, pa, ae, pb, bs)
                try:                       # 선명도 비교 (컷 체크리스트 '선명도 맞춤' 칸) — 못 재도 판단은 그대로
                    from nfc import regionmatch
                    kind["sharp"] = regionmatch.sharp_gain(self._clip_sharp(ff, *ca), self._clip_sharp(ff, *cb))
                except Exception as e:      # noqa: BLE001
                    self.api._log.warning("선명도 비교 못 함 %s: %s", pair, e)
                return {"key": key, "pair": pair, "kind": kind}
            self.api._q.add("seamkind", run, lane="light", prio=6, key="kind-" + key, label="컷 연결 판단", tag="-".join((a.id, b.id)))

    def _clip_sharp(self, ff, path, sig, src_in, dur):
        """클립(보이는 구간) 하나의 선명도 재료 — 이웃한 두 컷 연결이 같이 쓰므로 한 번만 재서 둔다."""
        key = cache_key("seamSh", 1, sig, src_in, dur)
        if key in self.sharps:
            return self.sharps[key]
        fp = os.path.join(self.root, "seam", "sharp-" + key + ".json")
        try:
            with open(fp, encoding="utf-8") as f:
                self.sharps[key] = json.load(f)
                return self.sharps[key]
        except (OSError, ValueError):
            pass
        st = sw._clean(sw.clip_sharp(ff, path, src_in / TPS, dur / TPS))
        self.sharps[key] = st
        try:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp + ".part", "w", encoding="utf-8") as f:
                json.dump(st, f)
            os.replace(fp + ".part", fp)
        except OSError:
            pass
        return st

    def _on_kind(self, job):
        r = job.result
        self.kind_wait.discard(r["key"])
        self.kinds[r["key"]] = r["kind"]
        try:
            os.makedirs(os.path.dirname(self._kind_path(r["key"])), exist_ok=True)
            with open(self._kind_path(r["key"]) + ".part", "w", encoding="utf-8") as f:
                json.dump(r["kind"], f, ensure_ascii=False)
            os.replace(self._kind_path(r["key"]) + ".part", self._kind_path(r["key"]))
        except OSError:
            pass
        shp = r["kind"].get("sharp") or {}
        self.api._log.info("컷 연결 판단 %s: %s%s (차이 %s, 밝기 %s, 선명도 %s %s)", r["pair"], r["kind"]["kind"],
                           " 애매" if r["kind"].get("amb") else "", r["kind"].get("match"), r["kind"].get("lum"),
                           shp.get("by", "-"), shp.get("gain", "-"))
        self.api._notify({"type": "seams"})
        self._maybe_table()

    def _still_ready(self, tl, by, a, b):
        ctx = self._still_ctx(tl, by, a, b)
        if not ctx:
            return False                    # 24fps 사본을 만드는 중
        key = ctx["key"]
        return key in self.stills or os.path.exists(self._still_path(key)) or self.fails.get(key, 0) >= 2

    def _maybe_table(self):
        """판단과 정지 찾기가 다 끝나면 컷 체크리스트를 열라고 한 번 알린다 (오래 걸리면 3분 뒤에는 그냥 알림)."""
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            rows = self.pending(tl, by)
            kinds = all(self.kind_of(by, a, b) for a, b in rows)
            stills = all(self._still_ready(tl, by, a, b) for a, b in rows)
            told = tuple(sorted((a.id, b.id) for a, b in rows))
            amb = sum(1 for a, b in rows if (self.kind_of(by, a, b) or {}).get("amb"))
        if not rows or not kinds or told == self._table_told or not self.announce:
            return                          # 체크리스트를 저절로 띄우는 것은 영상을 불러온 뒤 한 번만
        if not stills:
            self._kinds_at = self._kinds_at or time.time()
            if time.time() - self._kinds_at < 180:
                return
        self._kinds_at = None
        self._table_told = told
        self.announce = False
        api._notify({"type": "seam_table", "n": len(rows), "amb": amb})

    def _still_row(self, tl, by, a, b):
        st = self.still_info(tl, by, a, b) or {}
        still = {}
        for side in ("a", "b"):
            v = st.get(side)
            if v and not v.get("kept"):
                still[side] = {"sec": round(v["still"] / 24, 1), "cut": round(v["cut"] / 24, 2),
                               "sound": v.get("sound"), "level": v.get("level")}
        return still

    def _row_now(self, tl, by, a, b, s, k):
        """처리한 자리의 '지금 상태'와 그때 고른 것 (기억에 없으면 컷 연결 기록에서 짐작)."""
        pair = (a.id, b.id)
        m = s.p.get("method", "")
        ch = self.choices.get(pair)
        mfx = next((x for x in b.fx if x.id == ops.SEAM_MATCH and x.on), None)
        sharp = bool(mfx and (mfx.p.get("sharp") or 0) > 0)
        if ch:
            kind, color, still = ch["kind"], ch["color"], {sd: dict(v) for sd, v in ch["still"].items()}
            sharp = ch.get("sharp", sharp)
        else:
            kind = s.p.get("tkind") or ("cont" if s.p.get("by") != "table" else
                                        ((k or {}).get("kind") if (k or {}).get("kind") in ("shot", "trans") else "shot"))
            color = (kind == "cont" and (s.p.get("aopts") or {}).get("color") is not False) or (kind != "cont" and m == "hardcut")
            still = {sd: {"choice": "cut", "sec": round(v.get("cut", 0) / 24, 1), "cut": round(v.get("cut", 0) / 24, 2)}
                     for sd, v in (s.p.get("still") or {}).items() if v.get("cut", 0) > 0}
        live = resolve.nfc_live(s, a, b)
        parts = [sw.METHOD_NAMES.get(m, m) + ("" if live else " (손으로 바뀜)")]
        if s.p.get("fail"):
            parts[0] = "원본대로 붙임 (방법 못 찾음)"
        if any(x.id == ops.SEAM_GRADE and x.on for x in b.fx) or (mfx and (mfx.p.get("strength") or 0) > 0):
            parts.append("색 맞춤")
        if mfx and (mfx.p.get("sharp") or 0) > 0:
            parts.append("선명도 맞춤")
        if any(x.id == ops.USER_MATCH and x.on for x in b.fx):
            parts.append("색감만 맞추기(우클릭)")
        if any(x.id == ops.SEAM_FIT and x.on for x in b.fx):
            parts.append("크기·위치 고정")
        cut = [("앞 끝" if sd == "a" else "뒤 시작") + f" 정지 {v['sec']}초 줄임" for sd, v in still.items() if v.get("choice") == "cut"]
        return kind, color, still, " · ".join(parts + cut), sharp

    def table(self, all=False):
        """컷 체크리스트: 자리마다 앱의 판단·색 차이·정지 구간과 기본 선택.
        all: 이미 작업한 자리도 (컷 체크리스트 다시 열기) — '지금 상태'와 그때 고른 것을 함께."""
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            rows = []
            pend = {(a.id, b.id) for a, b in self.pending(tl, by)}
            for a, b in self.boundaries(tl, by):
                s = self.seam_of(tl, a, b)
                if (a.id, b.id) not in pend and not (all and s and s.kind == "nfc"):
                    continue
                k = self.kind_at(tl, by, a, b) if s else self.kind_of(by, a, b)
                prog = (k or {}).get("kind")
                row = {"left": a.id, "right": b.id, "at": a.end,
                       "names": [os.path.basename(by[a.media].path), os.path.basename(by[b.media].path)],
                       "prog": prog, "amb": bool((k or {}).get("amb")), "why": (k or {}).get("why", ""),
                       "lum": (k or {}).get("lum"), "dcol": (k or {}).get("dcol"), "ready": k is not None or bool(s),
                       "done": bool(s), "busy": (a.id, b.id) in self.note or (a.id, b.id) in self.go}
                si = (k or {}).get("sharp")
                row["sharp_info"] = si
                if s:
                    kind, color, still, state, sharp = self._row_now(tl, by, a, b, s, k)
                    row.update(kind=kind, color=color, still=still, state=state, sharp=sharp)
                else:
                    still = self._still_row(tl, by, a, b)
                    row.update(kind=prog, color=prog == "cont", still={sd: dict(v, choice="keep") for sd, v in still.items()},
                               state="", sharp=bool(si and (si.get("gain") or 0) >= SHARP_ON))
                row["ai"] = self.eye.view((a.id, b.id)) if s or (a.id, b.id) in self.eye.want else None
                self._rows_info[(a.id, b.id)] = row["still"]
                rows.append(row)
        return {"rows": rows}

    def confirm(self, rows):
        """컷 체크리스트에서 고른 대로: 이어짐 → 방법 시험(무거움), 다른 숏·전환 → 그냥 붙이기(색 맞춤을 고르면 하드컷 색감만).
        이미 작업한 자리(redo)는 처리를 걷어 내고 새로 고른 대로 다시. 이번 컷 체크리스트에서 이어지는 작업은 되돌리기 한 번에 풀린다."""
        api = self.api
        n = {"cont": 0, "plain": 0, "hard": 0, "still": 0, "redo": 0, "override": 0, "sharp": 0}
        self._flow_n += 1
        mk = f"seamtable-{self._flow_n}"
        look = self.eye.on()
        for row in rows:
            pair = (row["left"], row["right"])
            if pair in self.watch:           # 보낸 자리: 이제 체크리스트 대상이 아님 (뒤 편집으로 처리가 풀려도 다시 확인 전이 되지 않게)
                self.watch.discard(pair)
                self.done_once.add(pair)
            kind, color, sharp = row.get("kind"), bool(row.get("color")), bool(row.get("sharp"))
            with api._lock:
                tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
                try:
                    (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
                except KeyError:
                    continue
                if pair in self.go or pair in self.note:
                    continue
                self.eye.drop(pair)
                self.eye.sent.pop(pair, None)
                s = self.seam_of(tl, a, b)
                k = self.kind_at(tl, by, a, b) if s else self.kind_of(by, a, b)
                if s:
                    if not row.get("redo"):
                        continue
                    ar, br = self.orig(tl, a, b)
                    try:
                        api._ed.do("clear_nfc_seam", merge=mk, left=a.id, right=b.id, a_end=ar[1], b_start=br[0],
                                   media_dur=api._ed.media_dur())
                    except ops.EditError as e:
                        api._log.warning("컷 체크리스트 다시 고르기 못 함 %s: %s", pair, e)
                        continue
                    self.seen.discard(pair)
                    self.tried.discard(pair)
                    n["redo"] += 1
                    tl = api._ed.project.timeline
                    (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
                ranges = (_rng(a), _rng(b))
                ctx = self._still_ctx(tl, by, a, b)
            if ctx:                      # 컷 체크리스트에서 답했으니 나중에 따로 묻지 않는다
                ans = self.answers()
                for side in ("a", "b"):
                    if ctx["tags"][side] not in ans["told"]:
                        ans["told"].append(ctx["tags"][side])
                self._save_answers()
            acts = [(side, "cut" if v == "cut" else "keep") for side, v in (row.get("still") or {}).items()
                    if v in ("cut", "keep")]
            info = self._rows_info.get(pair) or {}
            self.choices[pair] = {"kind": kind, "color": color, "sharp": sharp,
                                  "still": {sd: dict(info.get(sd) or {}, choice=v) for sd, v in acts}}
            n["sharp"] += int(sharp)
            self.flow[pair] = mk
            prog, amb = (k or {}).get("kind"), bool((k or {}).get("amb"))
            if kind == "cont":
                o = {"color": color, "keep_still": any(x == "keep" for _, x in acts), "tkind": "cont"}
                if prog in ("shot", "trans") and not amb:
                    o["no_blend"] = True          # 앱은 확실히 다른 숏으로 봤는데 '이어짐'으로 고름: 섞는 방법은 자동으로 쓰지 않음
                    n["override"] += 1
                self.go[pair] = o
                if sharp:
                    self.sharp_req[pair] = True
                    self.sharp_wait.add(pair)
                n["cont"] += 1
                if look:
                    self.eye.add(pair, "cont", merge=mk)
                continue
            n["still"] += sum(1 for _, x in acts if x == "cut")
            self.after[pair] = acts
            if (color and kind == "shot") or sharp:
                self._queue_simple(pair, ranges, color=color and kind == "shot", sharp=sharp, tkind=kind)
                if look:
                    self.eye.add(pair, "shot", merge=mk)
                n["hard"] += int(color and kind == "shot")
                n["plain"] += int(not (color and kind == "shot"))
            else:
                self._plain(pair, ranges, "", tkind=kind)
                n["plain"] += 1
        self._table_told = None
        parts = [f"다시 고른 곳 {n['redo']}곳" if n["redo"] else "", f"이어짐 {n['cont']}곳 (방법 시험 중)" if n["cont"] else "",
                 f"그냥 붙이기 {n['plain']}곳" if n["plain"] else "", f"하드컷(색감 맞춤) {n['hard']}곳" if n["hard"] else "",
                 f"정지 줄이기 {n['still']}곳" if n["still"] else "", f"선명도 맞춤 {n['sharp']}곳" if n["sharp"] else ""]
        txt = " · ".join(x for x in parts if x)
        api._log.info("컷 체크리스트 적용: %s%s", txt or "없음", f" (판단과 다르게 이어짐 {n['override']}곳)" if n["override"] else "")
        if txt:
            self._toast("컷 체크리스트대로 작업합니다 — " + txt)
        api._changed_async()
        return {"ok": True, **n}

    def _clamp_end(self, dec, a, by):
        """앞 끝이 소재 길이를 반 프레임 남짓 넘는 경우(24fps로 맞춘 프레임 수와 소재 길이 반올림 차이)는 소재 끝으로.
        처리 구간이 앞쪽에 없을 때(바로 붙이기·그냥 붙이기)만 — 앞쪽 처리 구간이 있으면 그 화면이 어긋나므로 건드리지 않는다."""
        try:
            md = by[a.media].dur
        except (KeyError, AttributeError):
            return
        F = sw.FRAME
        if dec["a_end"] > md and dec["a_end"] - md < F and not dec.get("pre"):
            self.api._log.info("앞 끝을 소재 끝에 맞춤: %s → %s", dec["a_end"], md // F * F)
            dec["a_end"] = md // F * F

    def _apply_failed(self, pair, dec, ranges, auto, e):
        """적용이 실패하면: 자동(컷 체크리스트) 자리는 원본대로 그냥 붙이고 알린다 — 처리 안 된 채로 남지 않게."""
        self.go.pop(pair, None)
        if (auto or dec["p"].get("by") == "table") and dec.get("method") != "plain":
            self._plain(pair, ranges, "", fail=f"적용하지 못함: {e}")
            self.api._notify({"type": "seam_fail", "left": pair[0], "right": pair[1],
                              "text": "깔끔하게 이어지는 방법을 적용하지 못해 원본대로 그냥 붙여 두었습니다."})
        else:
            self.api._notify({"type": "error", "text": f"컷 연결을 적용하지 못했습니다: {e}"})

    def _tell_ask(self):
        """골라 달라고 한 자리를 알린다 (여러 곳이면 한 번에)."""
        api = self.api
        with api._lock:
            tl = api._ed.project.timeline
            here = {(a.id, b.id) for a, b in self.boundaries(tl, api._ed.project.media_by_id())}
        self.ask = {k: v for k, v in self.ask.items() if k in here}
        if self.ask:
            api._notify({"type": "seam_ask", "pairs": [list(x) for x in self.ask], "why": list(self.ask.values())})

    def _plain(self, pair, ranges, msg, fail=None, tkind=None, aopts=None):
        """원본대로 그냥 붙이기 (자르지 않고 색도 건드리지 않음)."""
        ar, br = ranges
        p = {"method": "plain", "orig": ar + br, "by": "table"}   # 컷 체크리스트에서 고른 대로 (방법 시험은 하지 않음)
        if tkind:
            p["tkind"] = tkind
        if fail:
            p["fail"] = fail
        if aopts:
            p["aopts"] = aopts            # 시험해 둔 결과를 패널에서 바로 찾게
        dec = {"method": "plain", "a_end": ar[1], "b_start": br[0], "pre": 0, "post": 0, "grade": None, "fit": None,
               "p": p, "info": {}}
        self._apply(pair, dec, ranges, msg=msg)

    def _queue_simple(self, pair, ranges, color=True, sharp=False, tkind="shot"):
        """다른 숏·전환: 자르지 않고, 고른 것만 — 색감(영역별 방식, 같은 장소면 같은 물체끼리)·선명도를 앞 클립에 맞춘다.
        색감만 맞추기(우클릭)와 같은 계산이라 같은 결과. 색을 맞추면 하드컷(색감만), 선명도만이면 그냥 붙이기."""
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
            pa, pb, am = by[a.media].path, by[b.media].path, a.media
        ar, br = ranges

        def run(ctx):
            afx = self._a_fx(a, ctx)              # 옷 색을 처음 훑으면 오래 걸린다 → 화면을 붙잡지 않게 뒤에서 (중간본 45)
            mp = sw.color_match(pa, ar, pb, br, _Cancel(ctx), ref_fx=afx)
            match = {"ck": sw.save_obj(self.root, mp, "c"), "strength": 1.0 if color else 0.0, "sharp": 1.0 if sharp else 0.0,
                     "ref": os.path.basename(pa), "info": sw._clean(mp.info), "src": {"ref": am, "rr": list(ar), "tr": list(br)}}
            m = "hardcut" if color else "plain"
            p = {"method": m, "orig": ar + br, "by": "table", "tkind": tkind}
            dec = {"method": m, "a_end": ar[1], "b_start": br[0], "pre": 0, "post": 0, "grade": None, "fit": None,
                   "match": match, "p": p, "info": {}}
            api._log.info("컷 체크리스트 색감·선명도 %s: 색 %s · 선명도 %s · %s", pair, "맞춤" if color else "그대로",
                          "맞춤" if sharp else "그대로", sw._clean(mp.info))
            return {"pair": pair, "dec": dec, "ranges": ranges, "auto": False}
        api._q.add("seamsimple", run, lane="seam", prio=10, key="simple-" + "-".join(pair),
                   label="색감 맞춤" if color else "선명도 맞춤", tag="-".join(pair))
        api._push_jobs()

    def _sharp_fx(self, tl, pair, ctx):
        """이어짐 + 선명도 맞춤: 컷 연결을 적용한 타임라인(tl)에서 뒤 클립의 잔결을 재어 붙일 효과를 돌려준다. 차이가 없으면 None.
        색은 컷 연결 처리가 맞춘 그대로. 처리 구간 화면에는 선명도 맞춤이 들어가지 않으므로 처리 구간이 끝난 뒤 1초 동안 서서히 켠다."""
        by = self.api._ed.project.media_by_id()
        (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
        s = self.seam_of(tl, a, b)
        pa, ar, br = by[a.media].path, _rng(a), _rng(b)
        afx = self._a_fx(a, ctx)
        bfx = self._chain(b, [x for x in b.fx if x.id not in (ops.SEAM_MATCH, ops.USER_MATCH)], ctx)
        # 뒤 클립은 컷 연결 처리가 붙인 크기·위치 고정과 색감을 입힌 모습으로 잰다 (확대 보정은 잔결을 줄임)
        mp = sw.color_match(pa, ar, by[b.media].path, br, _Cancel(ctx), ref_fx=afx, tgt_fx=bfx)
        info = sw._clean(mp.info)
        shp = info.get("sharp") or {}
        if (shp.get("gain") or 0) < SHARP_NONE:
            # 잰 차이가 없으면 효과를 붙이지 않는다 — 붙이면 화면만 다시 만들 뿐이다 (중간본 37)
            self.api._log.info("선명도 맞춤 %s: %s %s → 차이가 없어 그대로", pair, shp.get("by"), shp.get("gain"))
            return None
        self.api._log.info("선명도 맞춤 %s: %s %s", pair, shp.get("by"), shp.get("gain"))
        f0 = int((b.src_in + (s.post or 0)) // sw.FRAME)
        return Fx("color_match", ops.SEAM_MATCH, p={"ck": sw.save_obj(self.root, mp, "c"), "strength": 0.0, "sharp": 1.0, "ramp": [f0, 24],
                                                    "ref": os.path.basename(pa), "info": info,
                                                    "src": {"ref": a.media, "rr": list(ar), "tr": list(br)}})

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
        ids = {c.id for _, c in tl.clips()}
        for j in self.api._q.pending():                  # 지웠거나 되돌려서 사라진 클립의 판단·정지 찾기는 그만둔다
            if j.kind == "seampre" and j.tag and not set(j.tag.split("-")) <= ids:
                self.api._q.cancel(job_id=j.id)
            if j.kind in ("seamkind", "seamstill") and j.status == "wait" and j.tag and not set(j.tag.split("-")) <= ids:
                self.kind_wait.discard((j.key or "")[len("kind-"):])
                self.api._q.cancel(job_id=j.id)
        try:
            self._queue_stills(tl, by)
        except Exception:      # noqa: BLE001  정지 찾기 때문에 컷 연결 일이 막히지 않게
            self.api._log.exception("정지 구간 찾기 넣기 실패")
        try:
            self._queue_kinds(tl, by)
        except Exception:      # noqa: BLE001  가벼운 분석 때문에 다른 일이 막히지 않게
            self.api._log.exception("컷 연결 판단 넣기 실패")
        if self.announce:                    # 저장해 둔 판단·정지 결과를 그대로 쓰면 끝나는 일이 없어 알릴 때가 없었다 (중간본 58-1)
            self._maybe_table()
        try:
            self.eye.scan()
        except Exception:      # noqa: BLE001  AI 검사 때문에 컷 연결 일이 막히지 않게
            self.api._log.exception("AI 컷 연결 검사 넣기 실패")
        if self.busy or self.analyzing:
            return                           # 무거운 분석은 한 번에 하나 (다른 일이 busy를 풀어도 같은 자리를 또 넣지 않게)
        if self.eye.step():
            return
        while self.renews:
            pair, mk = self.renews.pop(0)
            if self._queue_renew(tl, by, pair, mk):
                return
        for a, b in (self.boundaries(tl, by) if self.auto else []):
            if (a.id, b.id) not in self.go or self.seam_of(tl, a, b):
                continue          # 컷 체크리스트에서 '이어짐'으로 확인한 자리만 무거운 시험을 한다
            if not (os.path.exists(by[a.media].path) and os.path.exists(by[b.media].path)):
                continue
            if self.eye.waits(a.id):
                continue          # 앞 이음매를 AI가 보는 중: 다시 고치면 이 앞 클립의 색이 바뀔 수 있어 끝난 뒤에 (다른 자리는 먼저)
            ar, br = _rng(a), _rng(b)
            opts = self.go[(a.id, b.id)]
            key = self.akey(by, a.media, ar, b.media, br, opts)
            if self.pre:
                if self.pre["key"] == key:                # 미리 하던 바로 그 시험: 쉬지 않고 끝까지 하게 두고 그 결과를 쓴다
                    self.pre["fast"] = True
                    self.note[(a.id, b.id)] = "분석 중"
                    return
                self.api._q.cancel(key="pre-" + self.pre["key"])          # 다르게 골랐다: 그만두고 고른 대로
            if self.fails.get(key, 0) >= 2:
                self.go.pop((a.id, b.id), None)
                self._plain((a.id, b.id), (ar, br), "분석하지 못해 그냥 붙였습니다")
                continue
            self._queue_analyze(tl, by, a, b, ar, br, key, auto=True, opts=opts)
            return
        self._queue_renders(p)
        try:
            self._queue_pre(tl, by)
        except Exception:      # noqa: BLE001  미리 하는 일이라 안 되면 누를 때 한다
            self.api._log.exception("컷 연결 미리 시험 넣기 실패")

    def _chain(self, c, fx, ctx=None, then=()):
        """클립 c의 효과들(fx) → 프레임 함수. 옷 색 계산이 없으면 만들고 다시."""
        m = self.api._ed.project.media_by_id().get(c.media)
        sig = m.sig if m else None
        try:
            return sw.fx_chain(self.root, fx, sig, then)
        except KeyError as e:
            if not e.args or e.args[0] != ops.OUTFIT:
                raise
            self.api._outfit.ensure(c, ctx)
            return sw.fx_chain(self.root, fx, sig, then)

    def _b_fx(self, b, live=False):
        """뒤 클립 원본에 먼저 걸리는 효과(옷 색만 맞추기)만. live: 처리 구간 화면을 만들 때 — 그 위에 걸릴 색감 맞춤까지 셈한 옷 색
        (분석할 때는 색감 맞춤을 새로 정하는 중이라 셈하지 않는다)."""
        return self._chain(b, [x for x in b.fx if x.id == ops.OUTFIT], then=[x for x in b.fx if x.id == ops.SEAM_GRADE and x.on] if live else ())

    def _a_fx(self, a, ctx=None):
        """앞 클립에 걸린 효과(앞 컷 연결의 색감 맞춤 등) → 프레임 함수. 계산 파일이 없으면 다시 만든다."""
        for _ in range(3):              # 없어진 계산 파일마다 한 번씩 다시 만든다
            try:
                return self._chain(a, a.fx, ctx)
            except KeyError as e:
                if e.args and e.args[0] in (ops.SEAM_MATCH, ops.USER_MATCH):
                    self._rematch(a, e.args[0])
                else:
                    self._regrade(a)
        return self._chain(a, a.fx, ctx)

    def _rematch(self, clip, fid):
        """색감·선명도 맞춤 계산 파일이 없어졌을 때(캐시를 지움 등): 적어 둔 기준·구간으로 다시 계산해 같은 이름으로 둔다."""
        import pickle
        fx = next(x for x in clip.fx if x.id == fid)
        src = fx.p.get("src")
        by = self.api._ed.project.media_by_id()
        if not src or src.get("ref") not in by or clip.media not in by:
            raise RuntimeError("색감 맞춤을 다시 계산할 기준을 찾지 못했습니다 (다시 맞춰 주세요)")
        mp = sw.color_match(by[src["ref"]].path, src["rr"], by[clip.media].path, src["tr"])
        path = sw.obj_path(self.root, fx.p["ck"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as f:
            pickle.dump(mp, f, protocol=4)
        os.replace(path + ".part", path)

    def _fxk(self, a, b):
        """분석이 보는 것 가운데 분석 열쇠에 없는 것: 두 클립에 이미 걸린 효과, 잇는 방식."""
        return cache_key("ctx", [(x.id, x.p) for x in a.fx if x.on], [(x.id, x.p) for x in b.fx if x.on and x.id == ops.OUTFIT], sw.best_method())

    def _kept(self, key, a, b):
        """같은 자리를 같은 조건으로 시험해 둔 결과. 조건이 다르거나 색 계산 파일이 없어졌으면 None."""
        d = self.load_res(key)
        if not d or not d.get("variants") or d.get("fxk") != self._fxk(a, b):
            return None
        for v in d["variants"]:
            g = v["dec"].get("grade")
            if g and not os.path.exists(sw.obj_path(self.root, g["gk"])):
                return None
        return d

    def _analyze(self, ctx, a, b, ar, br, pa, pb, key, opts, base, pair):
        """후보 찾기 + 잇는 방법 시험 → 결과(파일로도 남긴다)."""
        t0 = time.time()
        sj = sw.SeamJob(pa, ar, pb, br, a_fx=self._a_fx(a), b_fx=self._b_fx(b))
        sj.base_opts = dict(base)
        sj.tick = ctx.check
        try:
            ctx.progress(0.03, "컷 연결 후보 찾는 중")
            res = sj.analyze(cancel=_Cancel(ctx))
            t1 = time.time()
            data = {"cands": res["cands"], "kind": res["kind"], "n": res["n"], "fxk": self._fxk(a, b),
                    "raw": [sw._clean(c) for c in sj._raw], "keep_still": bool(opts and opts.get("keep_still")),
                    "full": bool(opts and opts.get("full")), "no_blend": bool(opts and opts.get("no_blend")), "pv": key}
            ctx.progress(0.2, "이어진 시점 찾는 중")
            self._sync(sj, data)
            sj._raw = data["raw"]
            data["spoken"] = self._spoken(data, pa, ar, pb, br)
            data["shots"] = self._shots(sj, pa, ar, pb, br)
            data["variants"] = self._trials(sj, data, ar, br, ctx)
            data.setdefault("scene", {}).update(self._talk(pa, ar, pb, br))
            ao = self.aopts(opts)
            for v in data["variants"]:
                v["dec"]["p"]["aopts"] = ao
            data["methods"] = self._ranking(data["variants"], res["kind"])
            data["unsure"], data["show"] = seampick.judge(data["variants"], data["methods"], res["kind"])
            os.makedirs(os.path.dirname(self.res_path(key)), exist_ok=True)
            with open(self.res_path(key) + ".part", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(self.res_path(key) + ".part", self.res_path(key))
            self.res[key] = data
            log = self.api._log
            log.info("컷 연결 분석 %s: 후보 %s · %.1f초 + 시험 %.1f초 (RIFE %s, 코어 %s)", pair,
                     [(c["kind"], c.get("a"), c.get("b"), c.get("grade")) for c in res["cands"]],
                     t1 - t0, time.time() - t1, self.rife, os.cpu_count())
            for pk, v in (data.get("sync") or {}).items():
                log.info("  이어진 시점 후보%s: %s", pk, v)
            for m in data["methods"]:
                log.info("  %s %s 점수 %.2f (%s)%s · %.1f초", "추천" if m.get("best") else "    ", m["label"], m["score"], m["desc"],
                         f" · 검사 {m['check']['ratio']}{'' if m['check']['pass'] else ' 통과 못 함'}" if m.get("check") else "",
                         data["variants"][m["vi"]].get("sec") or 0)
            return data
        finally:
            sj.close()

    # ── 미리 시험하기 (중간본 51): 컷 체크리스트를 보는 동안 기본값 그대로 먼저 해 둔다 ──
    def _pre_opts(self, tl, by, a, b):
        """체크리스트의 처음 값으로 '이대로 작업'을 눌렀을 때와 똑같은 고른 것."""
        return {"color": True, "keep_still": bool(self._still_row(tl, by, a, b)), "tkind": "cont"}

    def _queue_pre(self, tl, by):
        """'이어짐'으로 본 자리의 방법 시험을 하나 미리 넣는다. 앞 자리가 먼저 처리되면 색이 바뀌는 자리는 헛일이 되므로 하지 않는다."""
        if self.pre or self.busy or self.analyzing or self.go or not self.auto:
            return
        pend = self.pending(tl, by)
        if not pend or not all(self.kind_of(by, a, b) and self._still_ready(tl, by, a, b) for a, b in pend):
            return
        if any(j.lane == "seam" for j in self.api._q.pending()):
            return
        cont = {(a.id, b.id) for a, b in pend if self.kind_of(by, a, b)["kind"] == "cont"}
        for a, b in pend:
            if (a.id, b.id) not in cont or any(r == a.id for _, r in cont):
                continue
            opts, ar, br = self._pre_opts(tl, by, a, b), _rng(a), _rng(b)
            key = self.akey(by, a.media, ar, b.media, br, opts)
            if key in self.pre_bad or self._kept(key, a, b):
                continue
            pa, pb, pair = by[a.media].path, by[b.media].path, (a.id, b.id)
            self.pre = {"key": key, "pair": pair, "fast": False}
            pre = self.pre

            def run(ctx):
                c = _Quiet(ctx, self.api, pre)
                self._analyze(c, a, b, ar, br, pa, pb, key, opts, {}, pair)
                return {"key": key, "pair": pair}
            self.api._q.add("seampre", run, lane="pre", prio=0, key="pre-" + key, label="컷 연결 미리 시험", tag="-".join(pair))
            return

    def _pre_end(self, job, ok):
        """미리 하던 시험이 끝남(또는 그만둠). 이미 '이대로 작업'을 눌러 기다리던 자리면 이어서 작업한다."""
        p, self.pre = self.pre, None
        if not p:
            return
        if ok:
            self.pre_done.add(p["key"])
        elif job.status == "error":
            self.pre_bad.add(p["key"])
            self.api._log.warning("컷 연결 미리 시험 못 함 (이대로 작업할 때 다시 합니다): %s", job.error)
        if p["fast"]:
            self.note.pop(p["pair"], None)

    def _queue_analyze(self, tl, by, a, b, ar, br, key, auto=False, then=None, opts=None):
        """분석 (자동이면 가장 나은 방법까지 정해 둔다). opts: 컷 체크리스트에서 고른 것 ({"color": bool})."""
        pa, pb = by[a.media].path, by[b.media].path
        base = {"color": False} if opts and opts.get("color") is False else {}
        pair = (a.id, b.id)
        self.busy, self.busy_pair = key, pair
        self.note[pair] = "분석 중"
        self.analyzing.add(pair)

        def run(ctx):
            data = self._kept(key, a, b) if auto else None                  # 미리 해 두었거나 같은 컷을 전에 시험했으면 그 결과로
            if data is None:
                data = self._analyze(ctx, a, b, ar, br, pa, pb, key, opts, base, pair)
            else:
                self.api._log.info("컷 연결 분석 %s: 해 둔 결과를 씀 (%s)", pair, "미리 시험" if key in self.pre_done else "전에 시험")
            for v in data["variants"]:
                if opts and opts.get("tkind"):
                    v["dec"]["p"]["tkind"] = opts["tkind"]      # 컷 체크리스트에서 고른 판단
            dec, fail = None, None
            if auto:
                top = data["methods"][0]
                if top.get("ok"):
                    dec = data["variants"][top["vi"]]["dec"]
                else:
                    fail = self._fail_text(data)
                    self.api._log.info("  자동 적용 안 함: %s", fail)
            return {"pair": pair, "key": key, "dec": dec, "auto": auto, "ranges": (ar, br), "fail": fail,
                    "unsure": data.get("unsure") if auto and data.get("show") else "", "aopts": self.aopts(opts)}
        self.api._q.add("seam", run, lane="seam", prio=9, key="seam-" + key, label="컷 연결 분석", tag="-".join(pair))
        self.api._push_jobs()

    def _decide(self, sj, data, m, ar, br, full=False):
        """방법 m으로 계획 → 타임라인에 적용할 값 (색감 맞춤은 파일로 저장)."""
        cand = data["raw"][m["pick"]] if m.get("pick") is not None else sw.hardcut_cand(sj)
        if m["key"] == "shot":
            dec = sj.decide_shot(m["shot"], cand)
            out = self._storable(sj, m, dec, cand, ar, br)
            out["p"]["shot"] = {k: m["shot"][k] for k in ("side", "a_len", "b_from", "drop")}
            return (out, dec) if full else out
        if m["key"] == "plain":
            out = {"method": "plain", "a_end": ar[1], "b_start": br[0], "pre": 0, "post": 0, "grade": None,
                   "p": {"method": "plain", "orig": ar + br}, "info": {}}
            return (out, sj.decide(sw.hardcut_cand(sj), {"color": False})) if full else out
        if m["key"] == "hardcut":
            cand = sw.hardcut_cand(sj) if cand.get("kind") != "hardcut" else cand
        fit = self._fit_of(data, m) if m["key"] in ("morph", "dissolve", "cut") else None
        dec = sj.decide(cand, m.get("opts") or {}, fit=fit)
        out = self._storable(sj, m, dec, cand, ar, br)
        if full:
            return out, dec
        return out

    def _sync(self, sj, data):
        """자를 지점 후보마다: 뒤 영상 자를 자리가 앞 영상 몇 번과 같은 순간인지(되감김·건너뜀) + 고정 보정.
        같은 순간에서 자르는 후보가 없으면 '이어진 시점' 후보를 더한다."""
        from . import seamfit as sf
        data["fits"], data["sync"] = {}, {}
        cuts = [i for i, c in enumerate(data["cands"]) if c["kind"] == "cut"][:2]
        best = None
        for i in cuts:
            c = data["raw"][i]
            a, b = int(c["a"]), int(c["b"])
            try:
                fb = sj.B.get(b)
                loc = sf.locate(sj.get_a, a, sj.A.last, fb)
                rep = loc["clear"] and abs(loc["delta"]) >= sf.REPEAT_MIN
                data["sync"][str(i)] = dict(loc, repeat=rep)
                if not rep:
                    data["fits"][str(i)] = sf.eased(sf.estimate(sj.get_a(a), fb), sj.B.real(b) if hasattr(sj.B, "real") else b, sw.FPS)
            except Exception as e:      # noqa: BLE001  찾지 못하면 이 후보는 전처럼 (보정 없이)
                self.api._log.warning("이어진 시점 찾기 실패 후보%d: %s", i, e)
                continue
            if loc["clear"] and loc["best"] != a and (best is None or loc["d"] < best[2]):
                best = (loc["best"], b, loc["d"], i)
        if best is None:
            return
        at, b, _, i = best
        if any(int(c.get("a", -9)) == at and int(c.get("b", -9)) == b for c in data["raw"]):
            return
        try:
            fit = sf.eased(sf.estimate(sj.get_a(at), sj.B.get(b)), sj.B.real(b) if hasattr(sj.B, "real") else b, sw.FPS)
        except Exception as e:      # noqa: BLE001
            self.api._log.warning("이어진 시점 후보 보정 실패: %s", e)
            fit = None
        last = sj.A.last
        c = dict(data["raw"][i], a=at, b=b, sync=True, cut_a_sec=round((last - at) / sw.FPS, 2),
                 cut_b_sec=round((b + 1) / sw.FPS, 2))
        data["raw"].append(c)
        data["cands"].append({k: c[k] for k in ("kind", "a", "b", "score", "grade", "cut_a_sec", "cut_b_sec", "sync")
                              if k in c})
        k = len(data["raw"]) - 1
        data["fits"][str(k)] = fit
        data["sync"][str(k)] = {"at": at, "delta": 0, "clear": True, "repeat": False, "from": i}

    @staticmethod
    def _fit_of(data, m):
        pk = m.get("pick")
        return (data.get("fits") or {}).get(str(pk)) if pk is not None else None

    @staticmethod
    def _fail_text(data):
        """자동으로 적용하지 않을 때 알릴 이유와 방법."""
        vs = data.get("variants") or []
        meth = data.get("methods") or []
        top = vs[meth[0]["vi"]] if meth else None
        why = ""
        if top and top.get("check"):
            ck = top["check"]
            why = (f"가장 나은 방법({top['label']})도 컷 순간 화면이 한 장 사이에 갑자기 바뀝니다 (평소보다 약 {ck['spike']:.1f}배 · "
                   "그려진 얼굴·모양 차이가 커서 편집으로는 다 맞출 수 없습니다. 다시 생성하면 나아질 수 있습니다)"
                   if ck.get("spike", 0) > sc_spike() else
                   f"가장 나은 방법({top['label']})도 컷 순간 변화가 평소 움직임보다 큽니다 (약 {ck['ratio']:.1f}배)")
        reps = [v for v in (data.get("sync") or {}).values() if v.get("repeat")]
        if reps:
            r = reps[0]
            how = (f"뒤 영상이 앞 영상 {r['at'] / sw.FPS:.1f}초 장면부터 이어져 있습니다. 그 자리에서 자르거나, "
                   "앞 영상 마지막 장면에서 이어 다시 생성하면 깔끔하게 이어집니다")
        else:
            how = "뒤 영상을 앞 영상 마지막 장면에서 이어 다시 생성하거나, 컷 연결 패널에서 방법을 직접 고를 수 있습니다"
        return (why + ". " if why else "") + how

    def _trials(self, sj, data, ar, br, ctx):
        """잇기 방법을 하나씩 시험으로 이어 보고 매끄러움 점수를 잰다. 각 방법의 적용 값도 미리 만들어 둔다.
        같은 자를 지점의 모핑·디졸브·바로 붙이기는 계획 한 번과 보정 프레임을 같이 쓴다."""
        from . import seamscore as sc
        method = sw.best_method()
        sj.keep_frames()
        vs = sw.variants(data)
        out, fams = [], {}
        # 바로 붙이기·끊어 잇기부터. 바로 붙이기가 자체 검사를 통과하면 모핑·디졸브·겹치기는 시험하지 않는다
        # (깔끔하게 자를 수 있으면 섞지 않음 — 패널에서 '다른 방법도 시험'을 누르면 전부, data["full"])
        cheap = [v for v in vs if v["key"] in ("shot", "cut", "hardcut", "plain")]
        rest = [v for v in vs if v["key"] not in ("shot", "cut", "hardcut", "plain")]
        # 카메라 따라가기 겹치기를 섞는 방법 중 맨 먼저 (중간본 37): 검사를 통과하고 매끄러우면 모핑·디졸브는 시험하지 않는다
        # — 한쪽만 카메라가 움직이는 자리는 손 작업에서도 따라가기 겹치기가 가장 나았고, 나머지 시험이 2분 넘게 걸렸다
        fol = [v for v in rest if v["key"] == "overlap" and
               ((data.get("cands") or [{}] * (v.get("pick", 0) + 1))[v.get("pick", 0)] or {}).get("follow")]
        rest = fol + [v for v in rest if v not in fol]
        data["skipped"] = []
        more = [v for v in cheap if v.get("more")]
        cheap = [v for v in cheap if not v.get("more")] + more
        vs = cheap + rest
        cut_ok = lambda: any(o["key"] == "cut" and (o.get("check") or {}).get("pass") for o in out)      # noqa: E731
        shot_ok = lambda: any(o["key"] == "shot" and o["check"]["pass"] for o in out)      # noqa: E731  섞지 않고 장면 전환에서 이을 수 있으면 섞는 방법은 시험하지 않는다
        late = False                    # 위 두 후보가 아니라 더 시험한 후보만 통과: 첫 후보의 섞는 방법도 시험해 견준다 (중간본 57)
        for i, v in enumerate(vs):
            if i == len(cheap):
                late = cut_ok() and not shot_ok() and not any(o["key"] == "cut" and o.get("rank", 0) < 2 and (o.get("check") or {}).get("pass") for o in out)
            if late and i >= len(cheap) and not data.get("full") and not (v["key"] in ("morph", "dissolve") and v.get("rank") == 0):
                data["skipped"].append(v["label"])
                data["skip_why"] = "cut_ok"
                continue
            if v.get("more"):
                if ((cut_ok() or shot_ok()) and not data.get("full")) or v["pick"] in (data.get("spoken") or ()):
                    continue
                self._more_fit(sj, data, v["pick"])
            if (i == len(cheap) and rest and not data.get("full")
                    and not (late and not data.get("no_blend"))
                    and (data.get("no_blend")         # 판단과 달리 '이어짐'으로 고른 자리: 섞는 방법은 사용자가 패널에서 고를 때만
                         or cut_ok() or shot_ok())):
                data["skipped"] = [x["label"] for x in rest]
                data["skip_why"] = "override" if data.get("no_blend") else "cut_ok" if cut_ok() else "shot_ok"
                break
            fol_picks = [f.get("pick") for f in fol]
            if (fol and i == len(cheap) + len(fol) and not data.get("full")
                    and any(x["key"] == "overlap" and x.get("pick") in fol_picks and (x.get("check") or {}).get("pass")
                            and x["score"]["total"] <= FOLLOW_OK for x in out)):
                data["skipped"] = [x["label"] for x in vs[i:]]
                data["skip_why"] = "follow_ok"
                break
            ctx.progress(0.25 + 0.7 * i / len(vs), f"잇기 방법 시험 중 ({i + 1}/{len(vs)})")
            t0 = time.time()
            try:
                if v["key"] in ("morph", "dissolve", "cut"):
                    if v["pick"] not in fams:
                        sj.forget()
                        fams.clear()
                        fams[v["pick"]] = sj.decide_family(data["raw"][v["pick"]], fit=self._fit_of(data, v))
                    full = fams[v["pick"]][v["key"]]
                    dec = self._storable(sj, v, full, data["raw"][v["pick"]], ar, br)
                else:
                    dec, full = self._decide(sj, data, v, ar, br, full=True)
                plain = v["key"] == "plain"
                fr, z0, z1 = sj.timeline_frames(full, pad=24, method=method, plain=plain)
                cut_at = round((z0 + len(full["a_pos"])) / sw.FPS, 3)
                sm = [sc.small(f) for f in fr]
                r0, r1 = z0, z1
                if v["key"] != "shot":
                    sm, z0, z1 = sc.trim_cuts(sm, z0, z1)     # 클립 안의 장면 전환은 빼고 잰다
                dr = None
                if v["key"] in ("cut", "morph", "dissolve", "overlap"):
                    try:
                        dr = sj.drift(full, fr, r0, r1)
                    except Exception as e:      # noqa: BLE001  못 재면 전처럼
                        self.api._log.warning("카메라 움직임 재기 실패 %s: %s", v["label"], e)
                score = sc.score(sm, z0, z1) if v["key"] != "shot" else dict(dict.fromkeys(sc.WEIGHTS, 0.0), total=round(seamshot.SCORE + v["shot"]["drop"] / sw.FPS / 2, 3), worst={})
                if dr:
                    score = dict(score, drift=dr["pen"], total=round(score["total"] + dr["pen"], 3))
                try:
                    chk = sc.check(sm, z0, z1, cut=z0 + len(full["a_pos"])) if v["key"] != "shot" else {"ratio": 0.0, "peak": 0.0, "base": 0.0, "spike": 0.0, "pass": bool(v["shot"]["still"] and not v.get("spoken"))}
                except Exception as e:      # noqa: BLE001  검사를 못 하면 '통과 못 함'으로 (자동 적용하지 않음)
                    self.api._log.warning("자체 검사 실패 %s: %s", v["label"], e)
                    chk = {"ratio": 0.0, "peak": 0.0, "base": 0.0, "pass": False, "err": str(e)[:80]}
                gh = sj.ghost(full)
                try:                                      # 기록에만 쓴다 (중간본 58)
                    jp = sc.jump(sm, z0 + len(full["a_pos"]), z0, z1)
                    if v["key"] == "plain" or "scene" not in data:
                        c = z0 + len(full["a_pos"])
                        data["scene"] = sc.scene(sm[max(0, c - 13):c - 1], sm[c + 1:c + 13])
                except Exception:      # noqa: BLE001
                    jp = None
                if sc.ghosted(gh):                        # 얼굴·몸이 두 겹으로 비치면 점수와 상관없이 불통과 (중간본 57)
                    chk.update({"pass": False, "ghost": gh["area"]})
                clip = None
                if v["key"] not in ("plain", "hardcut") and data.get("pv"):
                    clip = data["pv"] + f"-{len(out)}{self._pv_ext()}"
                    clip = clip if seampick.make(os.path.join(self.root, "seam", "pv", clip), fr) else None
            except Exception as e:      # noqa: BLE001  한 방법이 안 되면 그 방법만 뺀다
                if type(e).__name__ == "Cancelled":
                    raise
                self.api._log.warning("컷 연결 방법 시험 실패 %s: %s", v["label"], e)
                continue
            dec["p"]["vi"] = len(out)
            dec["info"]["score"] = score["total"]
            dec["info"]["check"] = chk
            if v["key"] in ("cut", "morph", "dissolve") and v["pick"] in (data.get("spoken") or ()):
                v = dict(v, spoken=True)
            out.append(dict(v, dec=dec, score=score, check=chk, ghost=gh, jump=jp, drift=dr, clip=clip, at=cut_at, sec=round(time.time() - t0, 1)))
        sj.forget()
        return out

    @staticmethod
    def _spoken(data, pa, ar, pb, br):
        """자르면 말소리가 잘리는 후보들의 번호 (더 시험할 후보에서 빼고, 점수가 비슷하면 뒤로 보낸다)."""
        from .media import tools
        out = []
        for i, c in enumerate(data["cands"]):
            if c["kind"] != "cut":
                continue
            try:
                a1, b0 = ar[1] / TPS, br[0] / TPS
                if stillcut.spoken(tools()[0], pa, a1 - c["cut_a_sec"], a1) or stillcut.spoken(tools()[0], pb, b0, b0 + c["cut_b_sec"]):
                    out.append(i)
            except Exception:      # noqa: BLE001  소리를 못 재면 전처럼
                pass
        return out

    def _shots(self, sj, pa, ar, pb, br):
        """되풀이된 부분을 빼고 영상 안의 장면 전환에서 이을 수 있는 자리 (중간본 58-1). 빼는 부분에 말소리가 있으면 spoken."""
        from .media import tools
        try:
            out = seamshot.find(sj.get_a, sj.A.n, sj.raw_b, sj.B.n)
            for t in out:
                d, a1, b0 = t["drop"] / sw.FPS, ar[1] / TPS, br[0] / TPS
                t["spoken"] = stillcut.spoken(tools()[0], pa, a1 - d, a1) if t["side"] == "a" else stillcut.spoken(tools()[0], pb, b0, b0 + d)
            return out
        except Exception as e:      # noqa: BLE001  못 찾으면 전처럼
            self.api._log.warning("장면 전환에서 이을 자리 찾기 실패: %s", e)
            return []

    @staticmethod
    def _talk(pa, ar, pb, br):
        """이음 바로 앞뒤 0.5초에 말소리가 있는지 (기록용)."""
        from .media import tools
        try:
            a1, b0 = ar[1] / TPS, br[0] / TPS
            return {"talk_a": stillcut.spoken(tools()[0], pa, max(0.0, a1 - .5), a1), "talk_b": stillcut.spoken(tools()[0], pb, b0, b0 + .5)}
        except Exception:      # noqa: BLE001
            return {}

    def _more_fit(self, sj, data, i):
        """더 시험하는 후보의 고정 보정 (위 두 후보는 _sync 가 해 둔다)."""
        if str(i) in (data.get("fits") or {}):
            return
        c = data["raw"][i]
        try:
            b = int(c["b"])
            data.setdefault("fits", {})[str(i)] = seamfit.eased(seamfit.estimate(sj.get_a(int(c["a"])), sj.B.get(b)),
                                                               sj.B.real(b) if hasattr(sj.B, "real") else b, sw.FPS)
        except Exception as e:      # noqa: BLE001  보정 없이 시험
            self.api._log.warning("후보%d 보정 실패: %s", i, e)

    @staticmethod
    def _pv_ext():
        from . import takedesk
        return takedesk.PLAY_EXT

    def _storable(self, sj, m, dec, cand, ar, br):
        g = sj.b_grade(dec)
        grade = {"gk": sw.save_obj(self.root, g.grade), "base": g.base, "b": g.b} if g else None
        fit = dec.get("fit")
        p = {"method": m["key"], "pick": m.get("pick"), "opts": dec["opts"], "cand": sw._clean(cand),
             "orig": ar + br, "ramp": dec["ramp"]}
        if sj.grown:
            p["wh"] = list(sj.grown)          # 뒤 영상이 더 커서 그 크기로 만든 자리 (예전에 작게 만든 화면을 다시 쓰지 않게)
        if fit:
            p["fit"] = fit
        info = dict(dec["info"])
        if fit:
            info["fit"] = fit
        return {"method": m["key"], "a_end": dec["a_end"], "b_start": dec["b_start"], "pre": dec["pre"],
                "post": dec["post"], "grade": grade, "fit": fit, "p": p, "info": info}

    @staticmethod
    def _ranking(variants, kind=None):
        """점수 순 (거의 같으면 엔진 기본 순서: 앞 후보, 모핑 → 디졸브 → 바로 붙이기).
        엔진이 서로 다른 숏(하드컷)이라고 본 자리는 일부러 끊은 컷이므로 하드컷을 맨 앞에 둔다
        — 점수는 화면이 이어지는지를 재므로, 끊는 게 맞는 자리에서는 하드컷이 낮게 나온다."""
        from . import seamscore as sc
        hard = bool((kind or {}).get("hardcut"))

        def ok(v):        # 자체 검사 통과 (일부러 끊는 하드컷 자리는 검사하지 않음)
            return (hard and v["key"] == "hardcut") or (v.get("check") or {}).get("pass", True)
        order = sorted(range(len(variants)), key=lambda i: (
            0 if hard and variants[i]["key"] == "hardcut" else 1,
            0 if ok(variants[i]) else 1,
            round((variants[i]["score"]["total"] + PRIOR.get(variants[i]["key"], 0.0) + (SPOKEN if variants[i].get("spoken") else 0.0)) / 0.15),
            variants[i].get("rank", 0), METHOD_ORDER.get(variants[i]["key"], 9), i))
        out = []
        for r, i in enumerate(order):
            v = variants[i]
            desc = sc.describe(v["score"])
            why = f"{v['where']} · {desc}"
            if hard and v["key"] == "hardcut":
                why = "서로 다른 숏이라 끊어 잇고 색감만 맞춥니다 (이어지는 화면이 아니므로 점수보다 앞에 둠)"
            if v["key"] == "shot":
                desc = "섞지 않음"
                why = v["where"] + " · 섞지 않고 영상 안에서 화면이 바뀌는 자리에서 잇습니다" + (
                    "" if ok(v) else " · 빼는 부분에 말소리가 있어 스스로 고르지는 않았습니다" if v.get("spoken") else " · 빼는 부분에 새로운 동작이 있어 스스로 고르지는 않았습니다")
            elif v.get("check") and not ok(v):
                why += (" · 앞뒤 화면이 두 겹으로 비침 (검사 통과 못 함)" if v["check"].get("ghost") else
                        f" · 컷 순간 화면이 한 장 사이에 갑자기 바뀜 (평소보다 약 {v['check']['spike']:.1f}배, 검사 통과 못 함)"
                        if v["check"].get("spike", 0) > sc.SPIKE_X else
                        f" · 컷 순간 변화가 평소 움직임보다 큼 (약 {v['check']['ratio']:.1f}배, 검사 통과 못 함)")
            out.append({"vi": i, "key": v["key"], "pick": v.get("pick"), "opts": v["opts"], "label": v["label"],
                        "score": v["score"]["total"], "desc": desc, "why": why, "best": r == 0,
                        "pinned": hard and v["key"] == "hardcut", "check": v.get("check"), "ok": ok(v)})
        return out

    # ── 작업이 끝났을 때 (작업 일꾼 스레드에서 불림) ─────────
    def on_done(self, job):
        if job.kind == "seamkind":
            return self._on_kind(job)
        if job.kind == "seampre":
            return self._pre_end(job, True)
        if job.kind not in ("seam", "seamapply", "seamprep", "seamsimple"):
            return
        r = job.result
        pair = r["pair"]
        if job.kind == "seam":
            self.analyzing.discard(pair)
        if job.kind == "seam" and r.get("auto"):
            self.go.pop(pair, None)
        if r.get("auto"):
            self.seen.add(pair)
        if job.kind == "seam" and r.get("unsure"):
            self.ask[pair] = r["unsure"]
        if job.kind == "seamprep":
            self.busy = None
            self.note.pop(pair, None)
            self._apply(pair, r["dec"], r["ranges"], auto=r.get("auto"), msg=r.get("msg"))
        elif r.get("dec") is not None:
            self._prepare(pair, r["dec"], r["ranges"], auto=r.get("auto"), msg=r.get("msg"))   # busy는 그대로 이어 받음
        else:
            self.busy = None
            self.note.pop(pair, None)
            if r.get("fail"):
                self.fail_note[pair] = r["fail"]
                self._plain(pair, r["ranges"], "", fail=r["fail"], aopts=r.get("aopts"))         # 원본대로 (컷 체크리스트에 다시 나오지 않게)
                if pair not in self.ask:                    # 거의 된 후보도 없으면: 억지로 섞지 않고 다시 만들기를 권한다
                    self.api._notify({"type": "seam_fail", "left": pair[0], "right": pair[1], "remake": True,
                                      "text": "이 자리는 새로 만드는 편이 낫습니다. 깔끔하게 이어지는 자리가 없어 원본대로 그냥 붙여 두었습니다. " + r["fail"]})
            if pair in self.ask:
                self._tell_ask()
        self.api._notify({"type": "seams"})

    def on_error(self, job):
        if job.kind == "seamkind":
            key = (job.key or "")[len("kind-"):]
            self.kind_wait.discard(key)
            self.fails[key] = self.fails.get(key, 0) + 1
            self.api._log.warning("컷 연결 판단 실패: %s", job.error)
            return
        if job.kind == "seampre":
            return self._pre_end(job, False)
        if job.kind not in ("seam", "seamapply", "seamprep", "seamsimple"):
            return
        if job.kind == "seam":
            self.analyzing.clear()
        self.busy = None
        self.eye.sent.clear()
        key = (job.key or "").replace("seam-", "").replace("apply-", "").replace("prep-", "")
        self.fails[key] = self.fails.get(key, 0) + 1
        self.note.clear()
        if self.busy_pair:
            self.sharp_req.pop(self.busy_pair, None)
            self.sharp_wait.discard(self.busy_pair)
            self.seen.add(self.busy_pair)              # 같은 자리를 자꾸 다시 하지 않게
            self.errors[self.busy_pair] = str(job.error)[:200]
        self.api._notify({"type": "error", "text": f"컷 연결을 처리하지 못했습니다: {job.error}"})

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

    def _prepare(self, pair, dec, ranges, auto=False, msg=None, check=False):
        """적용하기 전에 처리 구간 화면·뒤 클립 색감 화면·24fps 사본을 먼저 다 만든다.
        다 되면 한 번에 적용 → 덜 된 화면(자르기만 한 모습)이 재생되지 않는다. 그동안은 바꾸기 전 모습 그대로."""
        api = self.api
        with api._lock:
            p = api._ed.project
            tl, by = p.timeline, p.media_by_id()
            ab = self._still(tl, pair, ranges)
            if not ab:
                self.busy = None
                self.note.pop(pair, None)
                api._log.info("컷 연결 적용 건너뜀 (그사이 바뀜) %s", pair)
                return
            self._clamp_end(dec, ab[0], by)
            try:
                tl2 = ops.set_nfc_seam(tl, pair[0], pair[1], dec["a_end"], dec["b_start"], pre=dec["pre"],
                                       post=dec["post"], p=dec["p"], info=dec["info"], grade=dec["grade"],
                                       media_dur=api._ed.media_dur(), fit=dec.get("fit"), match=dec.get("match"))
            except ops.EditError as e:
                self.busy = None
                self.note.pop(pair, None)
                api._log.warning("컷 연결 적용 실패 %s: %s", pair, e)
                self._apply_failed(pair, dec, ranges, auto, e)
                return
            todo = self._needed(p, tl2, pair)
            sharp = pair in self.sharp_req and dec.get("method") != "plain"
            if (todo or sharp) and check and self.busy:
                raise ValueError("다른 컷 연결을 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
        if not todo and not sharp:
            if not check:
                self.busy = None
                self.note.pop(pair, None)
            self._apply(pair, dec, ranges, auto, msg)
            return
        key = "prep-" + "-".join(pair) + "-" + str(dec["p"].get("vi", dec["method"]))
        self.busy, self.busy_pair = key, pair
        self.note[pair] = "처리 화면 만드는 중"

        def run(ctx):
            t0, dec2, need = time.time(), dec, todo
            if sharp:
                # 선명도까지 다 정한 뒤 화면을 만든다 → 뒤 클립 전체 화면과 처리 구간을 한 번만 만든다.
                # (중간본 46까지는 적용한 뒤에 선명도를 재어 같은 화면을 처음부터 다시 만들었다)
                ctx.progress(0, "선명도를 재는 중")
                try:
                    fx = self._sharp_fx(tl2, pair, ctx)
                except Exception as e:      # noqa: BLE001  선명도를 못 재도 컷 연결은 그대로 한다
                    if isinstance(e, Cancelled):
                        raise
                    api._log.exception("선명도 맞춤을 계산하지 못함 %s", pair)
                    api._notify({"type": "error", "text": f"선명도를 맞추지 못했습니다 (컷 연결은 그대로 합니다): {e}"})
                    fx = None
                dec2 = dict(dec, sharpfx=fx)
                need = self._needed(p, ops.set_user_match(tl2, pair[1], fx, drop=[ops.USER_MATCH]) if fx else tl2, pair)
            for i, (_, fn) in enumerate(need):
                ctx.progress(i / len(need), "컷 연결 처리 화면 만드는 중")
                fn(ctx)
            api._log.info("컷 연결 처리 화면 준비 끝 %s (%s, %.1f초) → 적용", pair, ", ".join(t[0] for t in need), time.time() - t0)
            return {"pair": pair, "dec": dec2, "ranges": ranges, "auto": auto, "msg": msg}
        api._q.add("seamprep", run, lane="seam", prio=11, key=key, label="컷 연결 처리 화면", tag="-".join(pair))
        api._push_jobs()
        api._notify({"type": "seams"})

    def _needed(self, p, tl, pair):
        """이 타임라인을 틀 때 컷 연결 자리에 필요한데 아직 없는 파일들 → [(이름, 만들기 함수)]."""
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
            if k and any(x.kind in resolve.WHOLE_FX and x.on for x in c.fx):
                fout = prep.render_path(self.root, k)
                if not os.path.exists(fout):
                    out.append(("색감 화면", lambda ctx, c=c, fout=fout:
                                self._render_fx(ctx, c, by[c.media].path, fout)))
        return out

    def _apply(self, pair, dec, ranges, auto=False, msg=None):
        api = self.api
        if self.eye.stopped(pair):
            api._log.info("AI 검사 뒤 다시 고치기를 그만둠 (그사이 사용자가 바꿈) %s", pair)
            self.sharp_req.pop(pair, None)
            self.sharp_wait.discard(pair)
            self.flow.pop(pair, None)
            api._changed_async()
            return
        with api._lock:
            tl = api._ed.timeline
            ab = self._still(tl, pair, ranges)
            if not ab:
                self.api._log.info("컷 연결 적용 건너뜀 (그사이 바뀜) %s", pair)
                self.flow.pop(pair, None)
                return
            a, b = ab
            ar, br = ranges
            self._clamp_end(dec, a, api._ed.project.media_by_id())
            mk = self.flow.get(pair) or (f"seamapply-{b.id}-{api._ed.history.rev}" if dec.get("sharpfx") else None)     # 선명도까지 되돌리기 한 단계
            try:
                api._ed.do("set_nfc_seam", merge=mk, left=a.id, right=b.id, a_end=dec["a_end"], b_start=dec["b_start"],
                           pre=dec["pre"], post=dec["post"], p=dec["p"], info=dec["info"], grade=dec["grade"],
                           media_dur=api._ed.media_dur(), fit=dec.get("fit"), match=dec.get("match"))
                if dec.get("sharpfx"):
                    api._ed.do("set_user_match", merge=mk, clip_id=b.id, fx=dec["sharpfx"], drop=[ops.USER_MATCH])
            except ops.EditError as e:
                api._log.warning("컷 연결 적용 실패 %s: %s", pair, e)
                self.sharp_req.pop(pair, None)
                self.sharp_wait.discard(pair)
                self._apply_failed(pair, dec, ranges, auto, e)
                return
        self.seen.add(pair)
        self.sharp_req.pop(pair, None)
        self.sharp_wait.discard(pair)
        api._log.info("컷 연결 적용 %s: %s%s, 앞 끝 %s · 뒤 시작 %s, 처리 구간 %d/%d프레임", pair, dec["method"],
                      " (자동)" if auto else "", dec["a_end"], dec["b_start"], dec["pre"] // sw.FRAME, dec["post"] // sw.FRAME)
        if msg != "":
            self._toast(msg or self.summary(dec, ar, br, auto))
        if auto and pair in self.ask:
            self._tell_ask()
        acts = self.after.pop(pair, None)
        if not [x for x in (acts or ()) if x[1] != "keep"] and pair not in self.go and pair not in self.sharp_wait:
            self.flow.pop(pair, None)          # 이 자리의 컷 체크리스트 작업이 끝남 (뒤에 사용자가 하는 것은 따로 되돌리기)
        for side, act in acts or ():
            try:
                self.still_act(pair[0], pair[1], side, act, _internal=True)
            except Exception as e:      # noqa: BLE001  정지 구간 처리를 못 해도 컷 연결은 그대로
                api._log.warning("정지 구간 %s %s 못 함 %s: %s", side, act, pair, e)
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
        if dec.get("fit"):
            from . import seamfit
            extra.append("뒤 영상 " + seamfit.describe(dec["fit"]) + " 맞춤")
        if dec.get("grade") or (dec.get("match") or {}).get("strength"):
            extra.append("색감 맞춤")
        if (dec.get("match") or {}).get("sharp"):
            extra.append("선명도 맞춤")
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
            head = f"컷 연결 {len(lines)}곳 정리" if len(lines) > 1 else "컷 연결 정리"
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
                z0, z1 = resolve.zone_extent(tl, s, a, b)
                m = s.p.get("method", "")
                d.update(state="done" if live else "stale", method=m, label=sw.METHOD_NAMES.get(m, m),
                         pre=max(0, a.end - z0) if s.pre else 0, post=max(0, z1 - a.end) if s.post else 0)
                if pair in self.ask:
                    d["ask"] = True
                st = self.still_info(tl, by, a, b, s)
                if st:
                    d["still"] = {k: round(v["still"] / 24, 1) for k, v in st.items() if v and not v.get("kept")}
            elif not self.ok:
                d.update(state="off", label="컷 연결 엔진 없음")
            elif pair in self.errors:
                d.update(state="error", label="분석 못 함", error=self.errors[pair])
            elif pair not in self.watch:
                continue                     # 편집으로 생긴 이음새: 표시하지 않음 (사용자 작업에 관여하지 않음)
            else:
                d.update(state="none", label="처리 안 함")
                if self.ok and self.auto:
                    k = self.kind_of(by, a, b)
                    d.update(pend=True, label="확인 전", amb=bool((k or {}).get("amb")))
            out.append(d)
        return out

    def detail(self, left, right, run=False):
        """자세히 보기: 방법별 순위·이유, 후보 목록, 지금 고른 것. 분석이 없으면 분석부터 넣는다."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        ar, br = self.orig(tl, a, b)
        s = self.seam_of(tl, a, b)
        key = self.rkey(by, a, ar, b, br, s)
        res = self.load_res(key)
        cur = None
        if s:
            cur = {"method": s.p.get("method"), "pick": s.p.get("pick"), "opts": s.p.get("opts") or {}, "vi": s.p.get("vi"),
                   "info": s.info, "live": resolve.nfc_live(s, a, b), "pre": s.pre, "post": s.post,
                   "cut_a": (ar[1] - s.p.get("a_end", ar[1])) // sw.FRAME,
                   "cut_b": (s.p.get("b_start", br[0]) - br[0]) // sw.FRAME,
                   "grade": any(x.kind == "grade" and x.on for x in b.fx),
                   "fit": next((seamfit.describe(x.p) for x in b.fx if x.kind == "fit" and x.on), "")}
            if key != self.akey(by, a.media, ar, b.media, br, s.p.get("aopts")):
                cur["vi"] = None       # '다른 방법도 시험'한 목록은 번호가 다르다 → 방법·후보로 맞춰 표시
        out = {"left": left, "right": right, "names": [os.path.basename(by[a.media].path), os.path.basename(by[b.media].path)],
               "current": cur, "rife": self.rife, "busy": (left, right) in self.note,
               "fail": self.fail_note.get((left, right), ""), "ai": self.eye.view((left, right)) if s else None,
               "ai_can": bool(s and self.eye.on() and self.eye.processed(s, b))}
        if s and self.still_ok(s, a, b):
            out["still"] = {"found": self.still_info(tl, by, a, b, s), "done": s.p.get("still") or {},
                            "checking": self.still_info(tl, by, a, b, s) is None, "keep": stillcut.KEEP}
        if res is None:
            if run:
                self.tried.add((left, right))
                self.flow.pop((left, right), None)
            if s and s.p.get("by") == "table" and (left, right) not in self.tried:
                out["manual"] = True       # 컷 체크리스트에서 '다른 숏/전환'으로 고른 자리: 사용자가 누를 때만 방법을 시험한다
                return out
            if not self.busy and self.ok:
                self._queue_analyze(tl, by, a, b, ar, br, key, opts=(s.p.get("aopts") if s else None))
            out["analyzing"] = True
            return out
        out["methods"] = res["methods"]
        out["unsure"] = res.get("unsure") or ""
        out["show"] = len(self._shown(res, (left, right)))
        out["ask"] = (left, right) in self.ask
        out["kind"] = res["kind"]
        out["skipped"] = res.get("skipped") or []
        out["skip_why"] = res.get("skip_why") or ("cut_ok" if out["skipped"] else "")
        if s and s.kind == "nfc":
            out["label"] = self.labels.get(self._label_key(s))
        out["cands"] = [dict(c, i=i) for i, c in enumerate(res["cands"])][:8]
        return out

    @staticmethod
    def _label_key(s):
        return (s.left, s.right, s.p.get("method"), s.p.get("vi"), s.p.get("a_end"), s.p.get("b_start"))

    def label(self, left, right, answer):
        """지금 적용된 컷 연결이 자연스러운지(good)·어색한지(bad) 사용자 판단을 남긴다 → 자료 폴더/labels/seam.jsonl.
        다음에 점수 기준을 다시 맞출 때 정답 있는 예로 쓴다 (방법별 점수도 함께 남김)."""
        if answer not in ("good", "bad"):
            raise ValueError("알 수 없는 답입니다")
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            (_, a), (_, b) = tl.find(left), tl.find(right)
            s = self.seam_of(tl, a, b)
            if not s or s.kind != "nfc":
                raise ValueError("컷 연결 처리가 적용된 자리에서만 기록할 수 있습니다")
            ar, br = self.orig(tl, a, b)
            res = self.load_res(self.rkey(by, a, ar, b, br, s)) or {}
            ma, mb = by.get(a.media), by.get(b.media)
            row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "seam", "answer": answer, "ver": SEAM_VER,
                   "files": [ma and os.path.basename(ma.path), mb and os.path.basename(mb.path)],
                   "sigs": [ma and ma.sig, mb and mb.sig], "orig": [list(ar), list(br)],
                   "method": s.p.get("method"), "vi": s.p.get("vi"), "pick": s.p.get("pick"), "opts": s.p.get("opts"),
                   "a_end": s.p.get("a_end"), "b_start": s.p.get("b_start"), "pre": s.pre, "post": s.post,
                   "live": resolve.nfc_live(s, a, b), "hardcut": bool((res.get("kind") or {}).get("hardcut")),
                   "methods": [{k: m.get(k) for k in ("vi", "key", "pick", "label", "score", "desc", "best")}
                               for m in res.get("methods") or []]}
            key = self._label_key(s)
        if api._records.on("seam"):
            d = os.path.join(api._data, "labels")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "seam.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.labels[key] = answer
        if s.p.get("vi") is not None:
            self._note(answer, tl, by, (left, right), s, s.p.get("vi"))
        api._log.info("컷 연결 느낌 기록 %s: %s (%s)", (left, right), answer, row["method"])
        return {"label": answer}

    def choose(self, left, right, method, pick=None, opts=None, vi=None, note=True):
        """다른 방법·후보·옵션으로 바꾼다. 미리 시험해 둔 방법(vi)은 바로, 옵션을 바꾼 것은 계산한 뒤 적용."""
        self.flow.pop((left, right), None)
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        ar, br = self.orig(tl, a, b)
        key = self.rkey(by, a, ar, b, br, self.seam_of(tl, a, b))
        res = self.load_res(key)
        m = {"key": method, "pick": pick, "opts": dict(opts or {})}
        if vi is not None and res and 0 <= vi < len(res.get("variants", [])):
            if self.busy:
                raise ValueError("다른 컷 연결을 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
            v = res["variants"][vi]
            self.api._log.info("컷 연결 방법 바꿈 %s → %s", (left, right), v["label"])
            if note:
                s0 = self.seam_of(tl, a, b)
                self._note("change", tl, by, (left, right), s0, vi, before=s0.p.get("vi") if s0 else None)
            self.ask.pop((left, right), None)
            self._prepare((left, right), v["dec"], (ar, br))
            return {"pending": (left, right) in self.note}
        if self.busy:
            raise ValueError("다른 컷 연결을 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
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
            sj = sw.SeamJob(pa, ar, pb, br, a_fx=self._a_fx(a), b_fx=self._b_fx(b))
            try:
                sj._raw = res["raw"]
                return {"pair": (left, right), "key": key, "dec": self._decide(sj, res, m, ar, br),
                        "auto": False, "ranges": (ar, br)}
            finally:
                sj.close()
        api._q.add("seamapply", run, lane="seam", prio=10, key=jkey, label="컷 연결 적용", tag="-".join((left, right)))
        api._push_jobs()
        return {"pending": True}

    def renew(self, pairs, merge):
        """소재가 같은 영상의 고화질로 바뀐 자리들: 자른 자리와 방법은 그대로 두고 맞춤(색·틀·선명도)과 화면만 새 소재로 다시 (중간본 57). → 다시 만들 곳 수"""
        tl = self.api._ed.timeline
        got = {(s.left, s.right): s for s in tl.seams if s.kind == "nfc"}
        todo = [p for p in pairs if p in got and (got[p].p.get("method") not in (None, "plain") or got[p].p.get("cand"))]
        self.renews += [(p, merge) for p in todo]
        return len(todo)

    def _queue_renew(self, tl, by, pair, mk):
        try:
            (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
        except KeyError:
            return False
        s = self.seam_of(tl, a, b)
        if not s:
            return False
        ma, mb = by[a.media], by[b.media]
        o = s.p.get("orig") or _rng(a) + _rng(b)
        ar, br = [o[0], min(o[1], max(ma.dur, s.p.get("a_end") or 0))], [o[2], min(o[3], mb.dur)]
        old = next((x for x in b.fx if x.id == ops.SEAM_MATCH and x.on), None)
        self.flow[pair] = mk
        if not s.p.get("cand"):                       # 끊어 잇는 자리: 색·선명도만 다시
            self.busy = "simple-" + "-".join(pair)
            self.busy_pair = pair
            self._queue_simple(pair, (_rng(a), _rng(b)), color=s.p.get("method") == "hardcut", sharp=bool(old and (old.p.get("sharp") or 0) > 0), tkind=s.p.get("tkind") or "shot")
            return True
        if old and (old.p.get("sharp") or 0) > 0:
            self.sharp_req[pair] = True
            self.sharp_wait.add(pair)
        m, cand = {"key": s.p["method"], "pick": 0, "opts": {k: v for k, v in (s.p.get("opts") or {}).items()}, "shot": s.p.get("shot")}, dict(s.p["cand"])
        key = "renew-" + "-".join(pair)
        self.busy, self.busy_pair = key, pair
        self.note[pair] = "새 화질로 다시 맞추는 중"

        def run(ctx):
            sj = sw.SeamJob(ma.path, ar, mb.path, br, a_fx=self._a_fx(a, ctx), b_fx=self._b_fx(b))
            try:
                sj._raw = [cand]
                data = {"raw": [cand], "cands": [cand], "fits": {}}
                if s.p.get("fit") and m["key"] in ("morph", "dissolve", "cut"):
                    self._more_fit(sj, data, 0)
                dec = self._decide(sj, data, m, ar, br)
            finally:
                sj.close()
            for k in ("pick", "aopts", "tkind"):
                if s.p.get(k) is not None:
                    dec["p"][k] = s.p[k]
            dec["p"].pop("vi", None)
            return {"pair": pair, "dec": dec, "auto": False, "ranges": (ar, br), "msg": "고화질로 바꾼 자리의 이음새를 같은 방법으로 다시 맞췄습니다"}
        self.api._q.add("seamapply", run, lane="seam", prio=10, key="apply-" + key, label="이음새를 새 화질로", tag="-".join(pair))
        self.api._push_jobs()
        return True

    def reanalyze(self, left, right):
        """가장자리를 손으로 옮겨 풀린 컷 연결: 지금 자리를 새 기준으로 다시 분석하고 가장 나은 방법을 적용."""
        self.flow.pop((left, right), None)
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, a), (_, b) = tl.find(left), tl.find(right)
        if self.busy:
            raise ValueError("다른 컷 연결을 계산하는 중입니다. 잠시 뒤 다시 눌러 주세요")
        ar, br = _rng(a), _rng(b)
        s = self.seam_of(tl, a, b)
        ro = {k: v for k, v in ((s.p.get("aopts") if s else None) or {}).items() if k != "full"}
        key = self.akey(by, a.media, ar, b.media, br, ro)
        if s:      # 지금 자리를 기준으로 다시: 기존 처리를 기록만 바꿔 둔다 (자르기는 그대로)
            with api._lock:
                api._ed.do("set_nfc_seam", left=a.id, right=b.id, a_end=ar[1], b_start=br[0],
                           p={"method": "plain", "orig": ar + br}, media_dur=api._ed.media_dur())
            tl = api._ed.timeline
            (_, a), (_, b) = tl.find(left), tl.find(right)
        self._queue_analyze(tl, by, a, b, ar, br, key, auto=True, opts=ro)
        return {"pending": True}

    # ── 애매한 자리: 후보를 영상으로 보고 고르기 · 기록 (중간본 57) ──
    def _found(self, tl, by, pair, s=None):
        """그 자리의 시험 결과 → (a, b, ar, br, 결과 또는 None)."""
        (_, a), (_, b) = tl.find(pair[0]), tl.find(pair[1])
        s = s or self.seam_of(tl, a, b)
        ar, br = self.orig(tl, a, b) if not (s and s.p.get("orig")) else (list(s.p["orig"][:2]), list(s.p["orig"][2:]))
        return a, b, ar, br, self.load_res(self.rkey(by, a, ar, b, br, s))

    def _clip_path(self, v):
        return os.path.join(self.root, "seam", "pv", v["clip"]) if v.get("clip") else ""

    ver = SEAM_VER

    def found(self, tl, by, a, b, s):
        """→ (분석 결과, 그 열쇠)"""
        ar, br = self.orig(tl, a, b)
        key = self.rkey(by, a, ar, b, br, s)
        return self.load_res(key), key

    @staticmethod
    def used(res, s):
        """적용된 컷 연결이 이 분석의 몇 번 방법인지. '다른 방법도 시험'한 목록은 번호가 달라 내용으로 맞춘다. 없으면 None."""
        same = [i for i, v in enumerate(res.get("variants") or []) if v["key"] == s.p.get("method") and (v["dec"]["a_end"], v["dec"]["b_start"]) == (s.p.get("a_end"), s.p.get("b_start"))]
        return s.p.get("vi") if s.p.get("vi") in same else same[0] if same else None

    def rec_of(self, by, a, ar, b, br, s, res):
        """NFC가 처음 추천한 방법이 이 분석의 몇 번인지 (통과한 방법이 없었으면 None)."""
        o = dict((s.p.get("aopts") if s else None) or {})
        o.pop("full", None)
        first = self.load_res(self.akey(by, a.media, ar, b.media, br, o)) or res
        top = (first.get("methods") or [None])[0]
        if not top or not top.get("ok"):
            return None
        v = first["variants"][top["vi"]]
        return next((i for i, x in enumerate(res["variants"]) if (x["key"], x["dec"]["a_end"], x["dec"]["b_start"]) == (v["key"], v["dec"]["a_end"], v["dec"]["b_start"])), None)

    def _note(self, what, tl, by, pair, s, vi, **more):
        """고른 것·되돌린 것을 남긴다. 기록을 못 해도 편집은 그대로."""
        try:
            if not self.api._records.on("seam"):
                return
            a, b, ar, br, res = self._found(tl, by, pair, s)
            if not res or not res.get("variants"):
                return
            ma, mb = by[a.media], by[b.media]
            rec = self.rec_of(by, a, ar, b, br, s, res)
            if what in ("undo", "good", "bad") and s:              # 적용된 것의 번호는 이 분석의 번호로 (중간본 58)
                vi = self.used(res, s)
            if more.get("now") is not None:
                more["now"] = self.used(res, more["now"])
            clips = {i: self._clip_path(v) for i, v in enumerate(res["variants"]) if v.get("clip")} if self.api._records.on("clips") else {}
            job = threading.Thread(target=self._note_run, daemon=True, args=((what, SEAM_VER, [ma.sig, mb.sig], [os.path.basename(ma.path), os.path.basename(mb.path)],
                                                                              ar + br, res, vi), dict(more, rec=rec, clips=clips, unsure=res.get("unsure") or "")))
            job.start()
            self._note_job = job
        except Exception:      # noqa: BLE001
            self.api._log.exception("컷 연결 기록 못 함 %s", pair)

    def _note_run(self, args, kw):
        try:
            self.notes.add(*args, **kw)
        except Exception:      # noqa: BLE001
            self.api._log.exception("컷 연결 기록 못 함")

    def _shown(self, res, pair):
        """이어 볼 후보. 묻는 자리는 가려 둔 것만, 직접 눌러 볼 때는 시험한 방법으로 3개까지 채운다 (중간본 58-1)."""
        if not res:
            return []
        vs, has = res["variants"], lambda i: os.path.exists(self._clip_path(vs[i]))      # noqa: E731
        show = [i for i in res.get("show") or [] if has(i)]
        return show if pair in self.ask else seampick.fill(show, vs, res.get("methods") or [], has, res.get("kind"))

    def picks(self, left, right):
        """후보를 보고 고르는 창에 보일 것."""
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            pair = (left, right)
            a, b, ar, br, res = self._found(tl, by, pair)
            s = self.seam_of(tl, a, b)
            show = self._shown(res, pair)
            if not show:
                raise ValueError("이 자리는 보여 줄 후보 영상이 없습니다. 컷 연결 패널에서 '다른 방법도 시험해 보기'를 누르면 만듭니다")
            cur = s.p.get("vi") if s and resolve.nfc_live(s, a, b) else None
            why = res.get("unsure") or ""
            if cur is not None and cur not in show and 0 <= cur < len(res["variants"]) and os.path.exists(self._clip_path(res["variants"][cur])):
                show = [*show[:seampick.MAX - 1], cur]
            items = []
            for n, i in enumerate(show):
                v = res["variants"][i]
                items.append({"id": "ABC"[n], "vi": i, "name": seampick.EASY.get(v["key"], v["label"]), "note": seampick.note(v, res["variants"][show[0]]), "where": seampick.where(v, ar, br),
                              "rec": n == 0 and why != "almost", "now": i == cur, "at": v.get("at") or 1.0})
            return {"left": left, "right": right, "names": [os.path.basename(by[a.media].path), os.path.basename(by[b.media].path)],
                    "why": why, "say": seampick.SAY[why], "items": items, "applied": cur, "noting": api._records.on("seam")}

    def pick_clip(self, left, right, vi):
        api = self.api
        with api._lock:
            res = self._found(api._ed.project.timeline, api._ed.project.media_by_id(), (left, right))[4]
            path = self._clip_path(res["variants"][vi]) if res and 0 <= vi < len(res.get("variants") or []) else ""
        if not path or not os.path.exists(path):
            raise ValueError("후보 영상을 찾지 못했습니다")
        return {"src": seampick.load(path)}

    def pick(self, left, right, vi=None):
        """후보를 보고 고름. vi None: 보고 지금 그대로 두기."""
        api = self.api
        pair = (left, right)
        got = self.picks(left, right)
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            (_, a), (_, b) = tl.find(left), tl.find(right)
            s = self.seam_of(tl, a, b)
        shown, cur = [x["vi"] for x in got["items"]], got["applied"]
        if vi is not None and vi not in shown:
            raise ValueError("보여 드린 후보가 아닙니다")
        r = {}
        if vi is not None and vi != cur:
            r = self.choose(left, right, "", vi=vi, note=False)
        self.ask.pop(pair, None)
        self._note("pick" if vi is not None else "keep", tl, by, pair, s, vi if vi is not None else cur, shown=shown, before=cur)
        return dict(r, kept=vi is None or vi == cur)

    # ── 정지 구간 줄이기 (끊어 잇는 자리) ───────────────────
    def still_ok(self, s, a, b):
        """하드컷·그냥 붙이기로 잇고 처리 구간이 없는 자리 (같은 장면 컷 연결은 엔진이 이어 붙일 지점을 정한다)."""
        if s is None:
            return True          # 아직 확인하지 않은 자리: 컷 체크리스트에 보여 주려고 미리 찾는다
        return bool(s.p.get("method") in STILL_METHODS and not (s.pre or s.post) and resolve.nfc_live(s, a, b))

    def _still_src(self, m):
        """정지 찾기에 쓸 24fps 파일 (30fps 등은 24fps 사본이 다 만들어진 뒤에)."""
        if prep.needs_proxy(m) and prep.needs_conform(m):
            px = prep.proxy_path(self.root, m)
            # 정지 판단은 사용자가 보는 24fps 사본으로 (원본을 작게 다시 맞추면 '머무는 동작' 길이가 사본과 달라짐: 12번 컷 23→26·38장)
            return px if os.path.exists(px) else None
        return m.path if os.path.exists(m.path) else None

    def _still_ctx(self, tl, by, a, b):
        va, vb = self._still_src(by[a.media]), self._still_src(by[b.media])
        if not va or not vb:
            return None
        aud = None
        ap = ops._audio_pair(tl, a.id, b.id)
        if ap:
            x, y = tl.find(ap[0])[1], tl.find(ap[1])[1]
            mx, my = by.get(x.media), by.get(y.media)
            if mx and my and os.path.exists(mx.path) and os.path.exists(my.path):
                aud = (mx.path, (x.src_in + x.dur) / TPS, my.path, y.src_in / TPS, mx.sig, my.sig)
        key = cache_key("still", STILL_VER, stillcut.G_STILL, stillcut.REL, stillcut.REL_HOLD, by[a.media].sig, a.src_in + a.dur, a.dur,
                        by[b.media].sig, b.src_in, b.dur, list(aud[1::2]) if aud else None)
        # 알림·답은 타임라인의 그 클립 자리마다 (같은 영상을 새로 불러오거나 새 프로젝트에서 이으면 다시 묻는다)
        tags = {"a": cache_key("stillA", a.id, by[a.media].sig, a.src_in + a.dur, a.dur, aud and aud[1]),
                "b": cache_key("stillB", b.id, by[b.media].sig, b.src_in, b.dur, aud and aud[3])}
        return {"key": key, "tags": tags, "va": va, "vb": vb, "aud": aud, "a_end": (a.src_in + a.dur) / TPS, "a_len": a.dur / TPS,
                "b_start": b.src_in / TPS, "b_len": b.dur / TPS}

    def _still_path(self, key):
        return os.path.join(self.root, "seam", "still-" + key + ".json")

    def answers(self):
        if self._answers is None:
            self._answers = {"told": [], "ans": {}}
            try:
                with open(os.path.join(self.root, "seam", "still_answers.json"), encoding="utf-8") as f:
                    self._answers.update(json.load(f))
            except (OSError, ValueError):
                pass
        return self._answers

    def _save_answers(self):
        path = os.path.join(self.root, "seam", "still_answers.json")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump(self.answers(), f, ensure_ascii=False)
            os.replace(path + ".part", path)
        except OSError:
            self.api._log.warning("정지 구간 답 저장 실패")

    def still_info(self, tl, by, a, b, s=None):
        """찾아 둔 정지 구간 {"a": .., "b": ..} (없는 쪽은 빠짐, 아직 안 찾았으면 None). '그대로 두기'로 답한 쪽은 kept."""
        ctx = self._still_ctx(tl, by, a, b)
        if not ctx:
            return None
        r = self.stills.get(ctx["key"])
        if r is None:
            path = self._still_path(ctx["key"])
            if not os.path.exists(path):
                return None
            try:
                with open(path, encoding="utf-8") as f:
                    r = self.stills[ctx["key"]] = json.load(f)
            except (OSError, ValueError):
                return None
        ans = self.answers()["ans"]
        out = {}
        for side in ("a", "b"):
            if r.get(side):
                self.tag_info[ctx["tags"][side]] = r[side]
                out[side] = dict(r[side], kept=ans.get(ctx["tags"][side]) == "keep")
        return out

    def _queue_stills(self, tl, by):
        for a, b in self.boundaries(tl, by):
            s = self.seam_of(tl, a, b)
            if s is None and (a.id, b.id) not in self.watch:
                continue                     # 편집으로 생긴 이음새는 찾지 않음
            if not self.still_ok(s, a, b):
                continue
            ctx = self._still_ctx(tl, by, a, b)
            if not ctx:
                continue
            key = ctx["key"]
            if key in self.stills or os.path.exists(self._still_path(key)):
                seen = (ctx["tags"]["a"], ctx["tags"]["b"])
                if seen not in self._tell_seen:          # 전에 찾아 둔 결과여도 이 클립 자리에 아직 안 알렸으면 알린다
                    self._tell_seen.add(seen)
                    self.still_info(tl, by, a, b)
                    self._tell((a.id, b.id), key)
                continue
            if key in self.still_wait or self.fails.get(key, 0) >= 2:
                continue
            self.still_wait.add(key)
            pair = (a.id, b.id)

            def run(job, ctx=ctx, pair=pair):
                from .media import tools
                ff = tools()[0]
                aud = ctx["aud"]
                r = {"a": stillcut.check_tail(ff, ctx["va"], ctx["a_end"], ctx["a_len"],
                                              aud and aud[0], aud and aud[1]),
                     "b": stillcut.check_head(ff, ctx["vb"], ctx["b_start"], ctx["b_len"],
                                              aud and aud[2], aud and aud[3])}
                return {"key": ctx["key"], "pair": pair, "still": r}
            self.api._q.add("seamstill", run, lane="light", prio=5, key="still-" + key, label="정지 구간 찾기", tag="-".join(pair))

    def on_still(self, job, what):
        """정지 찾기가 끝나면: 앞 끝은 알려 주고(제안), 뒤 시작은 줄일지 묻는다 (자리마다 한 번)."""
        key = (job.key or "")[len("still-"):]
        self.still_wait.discard(key)
        if what != "done":
            if what == "error":
                self.fails[key] = self.fails.get(key, 0) + 1
                self.api._log.warning("정지 구간 찾기 실패: %s", job.error)
            return
        r = job.result
        self.stills[key] = r["still"]
        try:
            os.makedirs(os.path.dirname(self._still_path(key)), exist_ok=True)
            with open(self._still_path(key), "w", encoding="utf-8") as f:
                json.dump(r["still"], f)
        except OSError:
            pass
        self.api._log.info("정지 구간 %s: %s", r["pair"], {k: v for k, v in r["still"].items() if v} or "없음")
        self._tell(r["pair"], key)
        self._maybe_table()

    def _tell(self, pair, key):
        """찾은 정지를 알린다: 확실한 앞 끝 정지는 제안, 그 밖은 줄일지 묻기 (타임라인의 클립 자리마다 한 번)."""
        found = {k: v for k, v in (self.stills.get(key) or {}).items() if v}
        if not found:
            return
        r = {"pair": pair}
        api = self.api
        with api._lock:
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            try:
                (_, a), (_, b) = tl.find(r["pair"][0]), tl.find(r["pair"][1])
            except KeyError:
                return
            ctx = self._still_ctx(tl, by, a, b)
            if not ctx or ctx["key"] != key:
                return                  # 그사이 바뀜: 바뀐 자리로 다시 찾는다
            names = [os.path.basename(by[a.media].path), os.path.basename(by[b.media].path)]
            pending = self.seam_of(tl, a, b) is None
        if pending:                     # 아직 컷 체크리스트에서 확인하지 않은 자리: 알림 대신 컷 체크리스트에 보인다
            api._notify({"type": "seams"})
            self._maybe_table()
            return
        ans = self.answers()
        told = False
        for side in ("a", "b"):
            v = found.get(side)
            tag = ctx["tags"][side]          # 그 클립 끝(시작) 자리마다 한 번만 (다른 쪽을 줄여도 다시 묻지 않게)
            if not v or tag in ans["told"]:
                continue
            ans["told"].append(tag)
            told = True
            api._notify({"type": "seam_still", "mode": "hint" if side == "a" and v.get("level") != "hold" else "ask",
                         "level": v.get("level", "still"), "side": side,
                         "left": r["pair"][0], "right": r["pair"][1], "name": names[0 if side == "a" else 1],
                         "sec": round(v["still"] / 24, 1), "cut": round(v["cut"] / 24, 2),
                         "cut_free": round(v.get("cut_free", v["cut"]) / 24, 2), "sound": v["sound"]})
        if told:
            ans["told"] = ans["told"][-500:]
            self._save_answers()
        api._notify({"type": "seams"})

    def _label(self, by, a, b, side, info, answer):
        """사용자 답을 정답 있는 예로 남긴다 (다음에 기준을 다시 맞출 때 씀). 자료 폴더/labels/still.jsonl"""
        if not info or not self.api._records.on("seam"):
            return
        c = a if side == "a" else b
        m = by.get(c.media)
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "still", "side": side, "file": m and os.path.basename(m.path),
               "sig": m and m.sig, "at": (c.src_in + c.dur) if side == "a" else c.src_in, "level": info.get("level"),
               "frames": info.get("still"), "sound": info.get("sound"), "answer": answer, "ver": STILL_VER}
        try:
            d = os.path.join(self.api._data, "labels")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "still.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            self.api._log.warning("정지 구간 답 기록 실패")

    def still_act(self, left, right, side, act, _internal=False):
        """act: cut(줄이기) · force(소리가 있어도 줄이기) · keep(그대로 두기) · undo(되돌리기)."""
        if side not in ("a", "b") or act not in ("cut", "force", "keep", "undo"):
            raise ValueError("알 수 없는 요청입니다")
        if not _internal:
            self.flow.pop((left, right), None)     # 사용자가 직접 한 것은 컷 체크리스트 작업과 따로 되돌린다
        api = self.api
        with api._lock:
            p = api._ed.project
            tl, by = p.timeline, p.media_by_id()
            (_, a), (_, b) = tl.find(left), tl.find(right)
            s = self.seam_of(tl, a, b)
            if not self.still_ok(s, a, b):
                raise ValueError("이 컷 연결에서는 정지 구간 줄이기를 쓸 수 없습니다")
            ctx = self._still_ctx(tl, by, a, b)
            if act == "keep":
                if ctx:
                    self.answers()["ans"][ctx["tags"][side]] = "keep"
                    self._save_answers()
                    info = (self.still_info(tl, by, a, b, s) or {}).get(side) or self.tag_info.get(ctx["tags"][side])
                    self._label(by, a, b, side, info, "keep")
                return {"kept": True}
            done = dict(s.p.get("still") or {})
            a_end, b_start = s.p["a_end"], s.p["b_start"]
            if act == "undo":
                d = done.pop(side, None)
                if not d:
                    raise ValueError("되돌릴 정지 구간 줄이기가 없습니다")
                n = -d["cut"]
            else:
                info = (self.still_info(tl, by, a, b, s) or {}).get(side)
                if not info:
                    raise ValueError("줄일 정지 구간이 없습니다")
                if info["sound"] == "full" and act != "force":
                    raise ValueError("정지 구간 내내 소리가 이어집니다. 줄이려면 '그래도 줄이기'를 눌러 주세요")
                n = info.get("cut_free", info["cut"]) if act == "force" else info["cut"]
                self._label(by, a, b, side, info, act)
                prev = done.get(side, {}).get("cut", 0)
                done[side] = {"cut": prev + n}
            f = sw.FRAME
            if side == "a":
                a_end -= n * f
            else:
                b_start += n * f
            gfx = next((x for x in b.fx if x.id == ops.SEAM_GRADE), None)
            grade = dict(gfx.p) if gfx else None
            if grade and side == "b":
                grade["b"] = int(grade.get("b", 0)) + n        # 색감 맞춤이 보이는 첫 프레임부터 시작하게
            pp = {k: v for k, v in s.p.items() if k not in ("still", "a_end", "b_start")}
            if done:
                pp["still"] = done
            ffx = next((x for x in b.fx if x.id == ops.SEAM_FIT), None)
            dec = {"method": s.p.get("method"), "a_end": a_end, "b_start": b_start, "pre": s.pre, "post": s.post,
                   "p": pp, "info": dict(s.info), "grade": grade, "fit": dict(ffx.p) if ffx else None}
            ranges = self.orig(tl, a, b)
        where = "앞 영상 끝" if side == "a" else "뒤 영상 시작"
        msg = (f"{where} 정지 {abs(n) / 24:.1f}초 줄임" if n > 0 else f"{where} 정지 구간 되돌림")
        api._log.info("정지 구간 %s %s %s: %d프레임", (left, right), side, act, n)
        self._prepare((left, right), dec, ranges, msg=msg, check=True)
        return {"pending": (left, right) in self.note}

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
            api._q.add("seamzone", run, lane="seam", prio=near, key=k, label="컷 연결 화면")
        # 뒤 클립 전체 색감 맞춤 (소재 전체를 한 번)
        done = set()
        for t in tl.tracks:
            if t.kind != "video":
                continue
            for c in t.clips:
                if c.kind != "media" or c.media not in by or by[c.media].kind != "video":
                    continue
                k = resolve.fx_key(sigs.get(c.media, c.media), c.fx)
                if not k or k in done or not any(x.kind in resolve.WHOLE_FX and x.on for x in c.fx):
                    continue
                done.add(k)
                of = any(x.id == ops.OUTFIT and x.on for x in c.fx)
                out = prep.render_path(self.root, k)
                if os.path.exists(out) or self.fails.get(k, 0) >= 2:
                    continue
                near = 8 if c.start <= api.pos < c.end else 6

                def run(ctx, c=c, out=out, path=by[c.media].path):
                    return self._render_fx(ctx, c, path, out)
                j = api._q.add("fxr", run, lane="seam", prio=near, key=k, label="옷 색 맞추기" if of else "색감 맞춤 화면",
                               tag="outfit" if of else None)
                j.clip = c.id
        for j in api._q.pending():                          # 되돌리기 등으로 필요 없어진 옷 색 화면은 그만 만든다
            if j.tag == "outfit" and j.key not in done:
                api._q.cancel(job_id=j.id)

    def _render_zone(self, ctx, s, a, b, by, out):
        """컷 연결 처리 구간 화면 (엔진으로 다시 계산해 그 구간만)."""
        if os.path.exists(out):
            return out
        o = s.p["orig"]
        g = self._load_grade(s, b_clip=b)
        if g is None and any(x.id == ops.SEAM_GRADE and x.on for x in b.fx):
            self._regrade(b)                                 # 옷 색이 색감 맞춤을 셈해야 하므로 먼저 있어야 한다
        sj = sw.SeamJob(by[a.media].path, o[:2], by[b.media].path, o[2:], a_fx=self._a_fx(a), b_fx=self._b_fx(b, live=True))
        try:
            opts = dict(s.p.get("opts") or {})
            if not s.p.get("ramp"):
                opts["speed"] = False
            dec = sj.decide(s.p["cand"], opts, fit=s.p.get("fit"))
            if (dec["a_end"], dec["b_start"], dec["pre"], dec["post"]) != (s.p["a_end"], s.p["b_start"], s.pre, s.post):
                self.api._log.warning("컷 연결 다시 계산한 자리가 다름 %s %s", s.id,
                                      (dec["a_end"], dec["b_start"], dec["pre"], dec["post"]))
            g = self._load_grade(s, b_clip=b)
            if g is not None:
                dec["plan"].grade = g
            t0 = time.time()
            r = sw.render_zone(out, sj, dec, sw.best_method(), ctx)
            self.api._log.info("컷 연결 처리 화면 완성 %s (%s, %d장, %s, %.1f초)", s.id, s.p.get("method"),
                               len(dec["a_pos"]) + len(dec["b_pos"]), sw.best_method(), time.time() - t0)
            return r
        finally:
            sj.close()

    def _render_fx(self, ctx, c, path, out):
        """클립 전체 색감 맞춤 화면 (소재 전체를 한 번)."""
        if os.path.exists(out):
            return out
        t0 = time.time()
        of = any(x.id == ops.OUTFIT and x.on for x in c.fx)
        if of:                                       # 옷 색: 소재 훑기(앞 45%) → 입히기
            self.api._outfit.ensure(c, _Part(ctx, 0, .45))
        fn = self._a_fx(c)
        if fn is None:
            raise RuntimeError("효과를 계산할 수 없습니다")
        ctx = _Part(ctx, .45, 1) if of else ctx
        r = sw.render_fx(out, path, fn, ctx)
        self.api._log.info("색감 맞춤 화면 완성 %s (%.1f초)", os.path.basename(path), time.time() - t0)
        return r

    def _load_grade(self, s, b_clip):
        fx = next((x for x in (b_clip.fx if b_clip else ()) if x.id == ops.SEAM_GRADE), None)
        return sw.load_obj(self.root, fx.p.get("gk")) if fx else None

    def _regrade(self, clip):
        """색감 맞춤 계산 파일이 없어졌을 때: 그 클립 앞 컷 연결 설정으로 다시 계산해 같은 이름으로 둔다."""
        api = self.api
        p = api._ed.project
        tl, by = p.timeline, p.media_by_id()
        fx = next((x for x in clip.fx if x.id == ops.SEAM_GRADE), None)
        s = next((x for x in tl.seams if x.right == clip.id and x.kind == "nfc"), None)
        if not fx or not s or not s.p.get("cand"):
            raise RuntimeError("색감 맞춤을 다시 계산할 컷 연결을 찾지 못했습니다")
        _, a = tl.find(s.left)
        o = s.p["orig"]
        sj = sw.SeamJob(by[a.media].path, o[:2], by[clip.media].path, o[2:], a_fx=self._a_fx(a), b_fx=self._b_fx(clip))
        try:
            dec = sj.decide_shot(s.p["shot"], s.p["cand"]) if s.p.get("shot") else sj.decide(s.p["cand"], s.p.get("opts") or {}, fit=s.p.get("fit"))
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


FOLLOW_OK = 0.5      # 카메라 따라가기 겹치기 점수가 이 아래이고 검사를 통과하면 섞는 다른 방법은 시험하지 않음
SHARP_NONE = 0.02    # 선명도 맞춤 결과가 이만큼도 안 되면 효과를 붙이지 않음 (다시 만들 일만 생김)
SHARP_ON = 0.10      # 컷 체크리스트 '선명도 맞춤' 기본 켬: 잰 차이가 이만큼(잔결 약 1.1배) 넘을 때


class _Part:
    """작업 진행의 한 토막 (a~b)만 쓰는 ctx."""

    def __init__(self, ctx, a, b):
        self.ctx, self.a, self.b = ctx, a, b

    def progress(self, f, label=None):
        if self.ctx:
            self.ctx.progress(self.a + (self.b - self.a) * min(1.0, max(0.0, f)), label)

    def check(self):
        if self.ctx:
            self.ctx.check()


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


class _Quiet:
    """미리 하는 일의 ctx: 재생하거나 편집하는 동안은 쉰다 ('이대로 작업'을 누른 뒤에는 쉬지 않는다)."""
    REST = 4.0               # 마지막 편집 뒤 이만큼은 쉰다 (초)

    def __init__(self, ctx, api, pre):
        self.ctx, self.api, self.pre = ctx, api, pre

    def check(self):
        self.ctx.check()
        while not self.pre["fast"] and (self.api.playing or time.time() - self.api._user_at < self.REST):
            time.sleep(.15)
            self.ctx.check()

    def progress(self, f, label=None):
        self.ctx.progress(f, label)
        self.check()

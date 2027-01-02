"""화면(JavaScript)이 부르는 기능들.

모든 편집은 nfcore.Editor 한 곳을 지나간다. 화면에는 가벼운 상태(view)만 돌려주고,
썸네일처럼 큰 것은 바뀔 때만 따로 가져가게 한다 (가볍게 작동하기).
실패는 예외 대신 {"ok": False, "error": "쉬운 말"}로 돌려준다.
"""
from __future__ import annotations

import functools
import itertools
import json
import os
import re
import threading
import time
from dataclasses import replace

from nfcore import duck, gfx, keymap, ops, project as projfile, punch, resolve
from nfcore.jobs import Queue
from nfcore.editor import Editor
from nfcore.model import Fx, new_id, new_project, to_dict
from nfcore.time import TPS, parse_tc

from . import BUILD
from . import log as logmod
from . import media as mediamod
from . import gfxdesk, prep
from .player import NullViewer
from .outfitdesk import OutfitDesk
from .gendesk import GenDesk
from .regendesk import EXTS, OrderDesk
from .takedesk import TakeDesk
from .punchdesk import PunchDesk
from .trimdesk import TrimDesk
from .leveldesk import LevelDesk
from .seams import SeamDesk
from .sound import SoundDesk
from .tasks import Tasks
from . import dictdesk, duckfind, records
from .export import Export, nbc_name
from .diag import DiagDesk
from .compare import RefDesk, BA_LABEL
from nfcore import diagnose as dg
from . import diagchecks  # noqa: F401  검사 등록

AUTOSAVE_SEC = 60


def _natural(s):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", os.path.basename(s))]


BG_RELOAD = 1.0          # 뒤 작업이 끝나 재생 목록을 다시 넣을 때 모으는 시간 (초)
BG_RELOAD_MAX = 2.5      # 계속 끝나도 처음 요청에서 이만큼은 넘기지 않음
_SEQ = itertools.count(1)   # 화면에 보내는 상태의 차례


def safe(fn):
    @functools.wraps(fn)
    def run(self, *a, **kw):
        try:
            out = fn(self, *a, **kw)
            return out if isinstance(out, dict) and "ok" in out else {"ok": True, **(out or {})}
        except (ops.EditError, ValueError, KeyError, FileNotFoundError, PermissionError) as e:
            return {"ok": False, "error": str(e) or type(e).__name__}
    return run


class Api:
    def __init__(self, data_dir, notify=None, dialogs=None):
        self._data = data_dir
        self._auto = os.path.join(data_dir, "autosave")
        self._notify = notify or (lambda e: None)
        self._dialogs = dialogs                      # 파일 고르기 창 (창 프로그램이 넣어 준다)
        self._log = logmod.get(data_dir)
        self._engine = {"state": "준비 중", "detail": ""}
        self._user_at = 0.0
        self._layout_seen = None
        self._settings = self._load_settings()
        self._settings["compare"] = False        # 비교 화면은 프로그램을 켤 때 늘 꺼진 채로 (쓰는 동안 켜고 끄는 것만)
        self._vz = (0.0, 0.0, 0.0)               # 가운데 화면 배율·위치 — 비교 화면에도 똑같이
        self._cache = self._settings.get("cache_root") or os.path.join(data_dir, "cache")
        self._set_cad_dir()
        self._q = Queue(on_event=self._job_event)
        self._waves = {}
        self._last_load = None
        self._job_note = ""
        self._ed = Editor(new_project("새 프로젝트", fps=tuple(self._settings["fps"])))
        self._viewer = NullViewer(self._on_view_event, self._ed.timeline.frame)
        self._gap = ""
        self.pos = 0
        self.playing = False
        self.media_rev = 0
        self._thumbs = {}
        self._frames, self._imgs = {}, {}
        self._zone_prev = {}                 # 컷 연결 id → (자리, 처리 화면 열쇠): 다시 만드는 동안 전 화면을 튼다
        self._bypass = False                 # 처리 전 비교 (컷 연결 처리·색감 맞춤을 잠시 끔)
        self._zoom_live = []                 # 아직 확대한 조각이 없는 구간 (시작, 끝, 시간 → 배율·기준점)
        self._base_segs = []                 # 정지 화면용: 시간별 밑 영상 파일
        self._auto_rev = 0
        self._reload_timer = None
        self._reload_lock = threading.Lock()
        self._reload_first = None                # 뒤 작업 때문에 다시 넣기를 처음 요청한 때
        self._reload_bg = False
        self._reloading = 0                      # 지금 재생 목록을 넣고 있는지 (_wait_gfx)
        self._reload_deferred = False            # 재생 중이라 화면 바꾸기를 미뤄 둠
        self._loaded_tl = None
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._cad_fail, self._cad_told = {}, []  # 프레임 검사: 못 한 횟수 · 알릴 것
        self._after = {}                     # 작업 열쇠 → 끝나면 부를 함수
        self._seams = SeamDesk(self)
        self._outfit = OutfitDesk(self)
        self._trim = TrimDesk(self)
        self._gfx = gfxdesk.GfxDesk(self)
        self._comp_want = {True: set(), False: set()}
        self._live_next = ([], self._ed.timeline)            # 다음에 재생 목록을 넣을 때 함께 바꿀, 바로 얹을 것들
        self._levels = LevelDesk(self)
        self._punch = PunchDesk(self)
        self._gen = GenDesk(self)
        self._dict = dictdesk.DictDesk(self, self._data)
        self._order = OrderDesk(self)
        self._records = records.Desk(self)
        self._takes = None                   # 만든 영상들 (아래에서 — 껐다 켜도 이어서 받으므로 잠금이 준비된 뒤에)
        self._sound = SoundDesk(self)
        self._tasks = Tasks(self)
        self._export = Export(self)
        self._diag = DiagDesk(self)
        self._cmp = None                     # 비교 화면: {"mode": diag|ba|ref, …} — diag: 진단 제안 하나 적용 · ba: 처리 전 · ref: 기준 한 장
        self._refs = RefDesk(self)
        self._ai_stat = {}                   # 화면에 마지막으로 보낸 API 상태
        self._ai_objs = {}                   # AI API (Claude·ChatGPT) — 쓸 때만 불러온다 (꺼 두면 아무 영향 없음)
        self._cl_edits, self._cl_wait = {}, {}   # 컷 체크리스트: 고친 칸(창을 닫아도 남게) · 새 창이 열면서 고를 줄
        self._clwin = None                   # 컷 체크리스트 창 (main.py · 시험 서버가 넣어 준다): show() · hide() · is_open()
        self._cmpv = None                    # 비교 화면 재생 엔진 (켤 때 만든다)
        self._cmp_maker = None               # main.py가 넣어 준다: 두 번째 재생 엔진을 만드는 함수
        self._cmp_last = None
        self._cmp_map = []                   # 고친 타임라인 시간으로 바꾸기: [(t0, t1), …] 당겨 붙인 구간
        self._cmp_ear = "main"               # 어느 쪽 소리를 들을지
        self._takes = TakeDesk(self)
        threading.Thread(target=self._autosave_loop, daemon=True).start()
        threading.Thread(target=self._prepare_black, daemon=True).start()
        threading.Thread(target=self._setup_cache, daemon=True).start()

    def _setup_cache(self):
        """처음 한 번 캐시 위치를 고르고(빠르고 여유 있는 드라이브), 한도(20GB)를 넘으면 오래된 것부터 정리."""
        if not self._settings.get("cache_root"):
            root = prep.choose_root(os.path.join(self._data, "cache"))
            self._settings["cache_root"] = root
            self._save_settings()
            if root != self._cache:
                self._cache = root
                self._set_cad_dir()
                self._log.info("캐시 위치: %s", root)
                self._schedule_reload(0)
        try:
            freed = prep.cleanup(self._cache)
            if freed:
                self._log.info("캐시 정리 %d MB", freed // 2**20)
        except OSError:
            pass

    # ── 설정 ──────────────────────────────────────────────
    def _settings_path(self):
        return os.path.join(self._data, "editor_settings.json")

    def _load_settings(self):
        d = {"theme": "dark", "fps": [24, 1], "recent": [], "last_dir": "", "keys": {}, "compare": False,
             "cache_root": "", "logo": "red"}
        try:
            with open(self._settings_path(), encoding="utf-8") as f:
                d.update(json.load(f))
        except (OSError, ValueError):
            pass
        return d

    def _save_settings(self):
        try:
            os.makedirs(self._data, exist_ok=True)
            tmp = self._settings_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._settings, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._settings_path())
        except OSError:
            pass

    @safe
    def set_setting(self, key, value):
        if key not in ("theme", "fps", "compare", "keys", "logo", "lane_h"):
            raise ValueError("알 수 없는 설정입니다")
        self._settings[key] = value
        self._save_settings()
        return {"settings": self._public_settings()}

    def _public_settings(self):
        s = self._settings
        return {"theme": s["theme"], "fps": s["fps"], "compare": s["compare"], "logo": s.get("logo", "red"),
                "lane_h": s.get("lane_h") or {},
                "claude_on": bool((s.get("claude") or {}).get("on")), "openai_on": bool((s.get("openai") or {}).get("on")),
                "ai_use": self.ai_use(),
                "cache_root": self._cache,
                "recent": [r for r in s["recent"] if os.path.exists(r)][:8]}

    # ── AI API: Claude · ChatGPT (중간본 39) ────────────────────
    def ai(self, pv):
        """API 하나 (처음 부를 때 불러온다). 키는 Windows 자격 증명 관리자에만."""
        if pv not in ("claude", "openai"):
            raise ValueError("알 수 없는 AI입니다")
        if pv not in self._ai_objs:
            from . import aiapi
            self._ai_objs[pv] = aiapi.AI(pv, self._data, self._settings.setdefault(pv, {}), self._save_settings,
                                         lambda: self._cache, self._log, on_stat=self._ai_changed)
        return self._ai_objs[pv]

    def _ai_changed(self, pv):
        """API 상태가 바뀜 → 화면의 켜짐 표시 (같은 상태면 보내지 않음), 한도 80%·100% 알림."""
        a = self._ai_objs.get(pv)
        if a is None:
            return
        st = a.stat()
        if self._ai_stat.get(pv) != st:
            self._ai_stat[pv] = st
            self._notify({"type": "aistat", "pv": pv, "stat": st})
        if st["state"] != "limit" and a.near_limit():
            v = a.view()
            self._notify({"type": "ailimit", "pv": pv, "text": f"{a.name} API: 이번 달 한도의 {v['usage']['usd'] / v['limit'] * 100:.0f}%를 썼습니다 "
                          f"(약 ${v['usage']['usd']:.2f} / ${v['limit']:.2f})."})

    def _ai_check(self, pv, quiet=True):
        """연결 확인 겸 모델 목록 받기 (net 작업, 글·장면을 보내지 않음)."""
        a = self.ai(pv)

        def run(ctx):
            from . import aiapi
            try:
                new = a.check()
                if new:
                    self._notify({"type": "ai", "ok": True, "pv": pv, "text": f"{a.name}에 새 모델이 있습니다: {', '.join(new)} — 설정에서 고를 수 있습니다."})
                elif not quiet:
                    self._notify({"type": "ailist", "ok": True, "pv": pv, "text": "목록을 새로 받았습니다. 새 모델은 없습니다."})
            except aiapi.AIError as e:
                if not quiet:
                    self._notify({"type": "ailist", "ok": False, "pv": pv, "text": str(e)})
        self._q.add("ai", run, lane="net", prio=6, key=f"ai:check:{pv}", label=f"{a.name} 연결 확인")

    @safe
    def ai_boot(self):
        """화면이 뜬 뒤 한 번: 켜 둔 API만 연결을 확인한다 (꺼 두면 모듈도 불러오지 않는다)."""
        out = {}
        for pv in ("claude", "openai"):
            if (self._settings.get(pv) or {}).get("on"):
                a = self.ai(pv)
                out[pv] = self._ai_stat[pv] = a.stat()
                if a.keys.where()["where"]:
                    self._ai_check(pv)
        return {"stat": out}

    @safe
    def ai_list(self, pv):
        """'목록 새로 받기'."""
        if not self.ai(pv).keys.where()["where"]:
            raise ValueError("키를 먼저 넣어 주세요")
        self._ai_check(pv, quiet=False)
        return {}

    def ai_use(self):
        """기능 ①~④에 쓸 AI: claude | openai | both."""
        u = self._settings.get("ai_use") or "claude"
        return u if u in ("claude", "openai", "both") else "claude"

    def ai_ok(self):
        """지금 고른 AI로 보낼 수 있는지 (켜 둔 것이 없으면 모듈도 불러오지 않는다)."""
        want = ["claude", "openai"] if self.ai_use() == "both" else [self.ai_use()]
        want = [pv for pv in want if (self._settings.get(pv) or {}).get("on")]
        return any(self.ai(pv).ready() is None for pv in want)

    # 기능별 설정 (중간본 42): 켬·끔과 모델. 고르지 않으면 정확도 시험으로 정한 추천 모델
    def ai_feat_on(self, fid):
        return (self._settings.get("ai_feat") or {}).get(fid, {}).get("on", True) and self.ai_ok()

    def _feat_model(self, fid, pv):
        """이 기능에 쓸 모델 (고른 것 → 추천 → API 설정의 모델). 목록에 없는 모델이면 다음 것."""
        from . import aiapi
        a = self.ai(pv)
        ids = {m["id"] for m in a.models() if not m["gone"]}
        for m in ((self._settings.get("ai_feat") or {}).get(fid, {}).get("model", {}).get(pv), aiapi.FEATURES[fid].get(pv)):
            if m in ids:
                return m
        return a.view()["model"]

    def _feats(self):
        from . import aiapi
        out, use = [], self.ai_use()
        for fid, f in aiapi.FEATURES.items():
            if not f.get("ready"):
                continue
            pvs = []
            for pv in (["claude", "openai"] if use == "both" else [use]):
                a, mid = self.ai(pv), self._feat_model(fid, pv)
                pvs.append({"pv": pv, "name": a.name, "model": mid, "rec": f.get(pv),
                            "models": [{"id": m["id"], "name": m["name"], "usd": round(aiapi.price(pv, m["id"], *f["size"]), 3) if m["known"] else None}
                                       for m in a.models() if not m["gone"]]})
            out.append({"id": fid, "name": f["name"], "tip": f["tip"], "unit": f["unit"], "pvs": pvs,
                        "on": (self._settings.get("ai_feat") or {}).get(fid, {}).get("on", True)})
        return out

    @safe
    def ai_feats(self):
        return {"feats": self._feats()}

    @safe
    def ai_feat_set(self, fid, on=None, pv=None, model=None):
        from . import aiapi
        if fid not in aiapi.FEATURES:
            raise ValueError("알 수 없는 기능입니다")
        s = self._settings.setdefault("ai_feat", {}).setdefault(fid, {})
        if on is not None:
            s["on"] = bool(on)
        if pv is not None:
            if model not in {m["id"] for m in self.ai(pv).models()}:
                raise ValueError("알 수 없는 모델입니다")
            s.setdefault("model", {})[pv] = model
        self._save_settings()
        self._log.info("AI 기능 설정 %s: %s", fid, s)
        return {"feats": self._feats()}

    def ai_why(self):
        """지금 고른 AI로 보낼 수 없는 이유 (보낼 수 있으면 None)."""
        why = [self.ai(pv).ready() for pv in (["claude", "openai"] if self.ai_use() == "both" else [self.ai_use()])]
        return None if None in why else why[0]

    def ai_ask(self, task, text, images=(), max_tokens=800, system=None, ctx=None, parts=None, schema=None, feature=None, only=None):
        """기능들이 부르는 한 곳 (net 작업 안에서). → 받은 답 목록. 못 보내면 aiapi.AIError. feature: 기능별 모델로. only: 둘 다 쓰기여도 이 AI에게만."""
        from . import aiapi
        use = only or self.ai_use()
        ais = {pv: self.ai(pv) for pv in (["claude", "openai"] if use == "both" else [use])}
        models = {pv: self._feat_model(feature, pv) for pv in ais} if feature else None
        return aiapi.ask(ais, use, task, text, images, max_tokens, system, ctx, parts=parts, schema=schema, models=models)

    def _ai_err(self, pv, e):
        from . import aiapi
        if isinstance(e, aiapi.AIError):
            return {"ok": False, "error": str(e), "ai": self.ai(pv).view()}
        raise e

    @safe
    def ai_state(self, pv):
        return {"ai": self.ai(pv).view()}

    @safe
    def ai_set(self, pv, opts):
        try:
            self.ai(pv).set(**{k: opts[k] for k in ("on", "model", "limit", "notice") if k in (opts or {})})
        except Exception as e:     # noqa: BLE001
            return self._ai_err(pv, e)
        c = self._settings[pv]
        self._log.info("%s API 설정: 사용 %s · 모델 %s · 한도 $%.2f", self.ai(pv).name, c.get("on"), c.get("model"),
                       float(c.get("limit", 0)))
        if self.ai(pv).stat()["state"] == "wait":          # 켰는데 아직 확인하지 않음 → 바로 연결 확인
            self._ai_check(pv)
        return {"ai": self.ai(pv).view(), "settings": self._public_settings()}

    @safe
    def ai_key(self, pv, key, remember=True):
        """키 넣기 (가려진 칸에서 바로 온다). 키는 기록·설정 파일에 남기지 않는다."""
        try:
            self.ai(pv).keys.set(key, remember=bool(remember))
            self.ai(pv).set_stat("")
        except Exception as e:     # noqa: BLE001
            return self._ai_err(pv, e)
        self._log.info("%s API 키를 넣었습니다 (%s)", self.ai(pv).name, "이 PC에 기억" if remember else "켜 둔 동안만")
        return {"ai": self.ai(pv).view()}

    @safe
    def ai_forget(self, pv):
        self.ai(pv).keys.clear()
        self.ai(pv).set_stat("")
        self._log.info("%s API 키를 지웠습니다", self.ai(pv).name)
        return {"ai": self.ai(pv).view()}

    @safe
    def ai_test(self, pv):
        """연결 확인 (net 작업). 끝나면 'ai' 알림으로 결과를 보낸다."""
        c = self.ai(pv)

        def run(ctx):
            from . import aiapi
            try:
                c.check()                    # 키가 맞는지 + 모델 목록
                r = c.test(ctx)              # 고른 모델이 실제로 답하는지
                txt = f"연결됐습니다. {c.model_name()}이(가) 답했습니다" + (f" (약 ${r['usd']:.4f})" if r.get("usd") else "") + "."
                self._notify({"type": "aitest", "pv": pv, "ok": True, "text": txt})
            except aiapi.AIError as e:
                self._notify({"type": "aitest", "pv": pv, "ok": False, "text": str(e)})
        self._q.add("ai", run, lane="net", prio=5, key=f"ai:test:{pv}", label=f"{c.name} 연결 확인")
        return {}

    # ── AI 검사 시험 (중간본 40) ───────────────────────────
    def _eval_load(self, folder=None):
        from . import aieval
        return aieval.load(folder or self._settings.get("aieval_dir", ""))

    @safe
    def aieval_info(self):
        """시험 묶음 상태와 켜진 AI별 추정 비용."""
        from . import aieval
        folder = self._settings.get("aieval_dir", "")
        out = {"folder": folder, "ok": True, "loaded": False, "use": self.ai_use(), "ais": [], "why": "",
               "last": bool(self._eval_last())}
        if not folder:
            return out
        try:
            ev = self._eval_load()
        except aieval.EvalError as e:
            out["why"] = str(e)
            return out
        out.update(loaded=True, name=ev["name"], counts=aieval.counts(ev),
                   groups={g: n for g, n in aieval.GROUPS.items()})
        on = [pv for pv in ("claude", "openai") if (self._settings.get(pv) or {}).get("on")]
        use = ["claude", "openai"] if self.ai_use() == "both" else [self.ai_use()]
        out["ais"] = []
        for pv in ("claude", "openai"):
            if pv not in on:
                if pv in use:
                    out["ais"].append({"pv": pv, "name": "Claude" if pv == "claude" else "ChatGPT", "why": "API가 꺼져 있습니다.", "models": []})
                continue
            a = self.ai(pv)
            v = a.view()
            ms = [{"id": m["id"], "name": m["name"], "usd": aieval.estimate(ev, a, m["id"]), "known": m["known"],
                   "pick": pv in use and m["id"] == v["model"]} for m in v["models"] if not m["gone"]]
            out["ais"].append({"pv": pv, "name": a.name, "why": a.ready() or "", "left": v["left"], "models": ms})
        return out

    @safe
    def aieval_pick(self):
        from . import aieval
        got = self._dialogs.pick_folder(self._settings.get("aieval_dir", "")) if self._dialogs else None
        if not got:
            return {"picked": False}
        try:
            self._eval_load(got)
        except aieval.EvalError as e:
            return {"ok": False, "error": str(e)}
        self._settings["aieval_dir"] = got
        self._save_settings()
        return {"picked": True}

    @safe
    def aieval_run(self, picks):
        """AI 검사 시험 (net 작업). picks: [[pv, 모델]…] — 여러 모델을 함께 시험해 비교. 끝나면 'aieval' 알림."""
        from . import aieval
        ev = self._eval_load()
        targets = []
        for pv, mid in picks or []:
            a = self.ai(pv)
            why = a.ready()
            if why:
                raise ValueError(why)
            if mid not in {m["id"] for m in a.models()}:
                raise ValueError("알 수 없는 모델입니다")
            targets.append((a, mid, a.model_name(mid)))
        if not targets:
            raise ValueError("시험할 모델을 하나 이상 골라 주세요")

        def run(ctx):
            from . import aiapi

            def prog(i, n):
                ctx.progress(i / n, f"AI 검사 시험 중 ({i} / {n})")
            try:
                res = aieval.run(ev, targets, ctx=ctx, progress=prog)
            except (aiapi.AIError, aieval.EvalError, OSError) as e:
                self._notify({"type": "aieval", "ok": False, "text": str(e)})
                return
            self._aieval_last = res
            try:
                with open(os.path.join(self._data, "aieval_last.json"), "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False)
            except OSError:
                pass
            self._log.info("AI 검사 시험: %s · 약 $%.3f · %.0f초", ", ".join(t[2] for t in targets), res["usd"], res["sec"])
            self._notify({"type": "aieval", "ok": True})
        self._q.add("ai", run, lane="net", prio=3, key="ai:eval", label="AI 검사 시험")
        self._push_jobs()
        return {}

    def _eval_last(self):
        """지난 시험 결과 (프로그램을 껐다 켜도 남는다. 장면·키·경로 없음)."""
        if getattr(self, "_aieval_last", None) is None:
            try:
                with open(os.path.join(self._data, "aieval_last.json"), encoding="utf-8") as f:
                    d = json.load(f)
                self._aieval_last = d if d.get("names") and d.get("money") else None
            except (OSError, ValueError, AttributeError):
                self._aieval_last = None
        return self._aieval_last

    @safe
    def aieval_result(self):
        from . import aieval
        res = self._eval_last()
        if not res:
            return {"has": False}
        return {"has": True, "when": res["when"], "usd": res["usd"], "sec": res["sec"], "table": aieval.table(res),
                "misses": aieval.misses(res)[:80]}

    @safe
    def aieval_save(self):
        from . import aieval
        res = self._eval_last()
        if not res:
            raise ValueError("저장할 시험 결과가 없습니다")
        if not self._dialogs or not hasattr(self._dialogs, "save_file"):
            raise ValueError("저장 창을 열 수 없습니다")
        name = "NFC_AI검사시험_" + res["when"].replace("-", "").replace(" ", "_").replace(":", "")
        got = self._dialogs.save_file(self._settings.get("last_dir", ""), name, "txt")
        if not got:
            return {"saved": False}
        with open(got, "w", encoding="utf-8") as f:
            f.write(aieval.report_text(res))
        self._log.info("AI 검사 시험 보고서 저장")
        return {"saved": True, "name": os.path.basename(got)}

    @safe
    def ai_set_use(self, use):
        if use not in ("claude", "openai", "both"):
            raise ValueError("알 수 없는 선택입니다")
        self._settings["ai_use"] = use
        self._save_settings()
        self._log.info("검사에 쓸 AI: %s", use)
        return {"settings": self._public_settings()}

    # ── 상태 ──────────────────────────────────────────────
    def _view(self):
        seq = next(_SEQ)                    # 먼저 물어본 답이 늦게 와서 방금 한 편집을 화면에서 되돌려 놓지 않게 (화면이 더 옛것이면 버린다)
        ed, p = self._ed, self._ed.project
        tl = p.timeline
        names = {m.id: os.path.basename(m.path) for m in p.media}
        drafts = self._takes.drafts() if self._takes else ()
        tracks = []
        for t in tl.tracks:
            d = to_dict(t)
            for c in d["clips"]:
                g = (c["data"] or {}).get("gfx")
                c["name"] = gfx.title(g) if g else (c["data"] or {}).get("text") or names.get(c["media"], "")
            tracks.append(d)
        return {
            "seq": seq, "build": BUILD, "rev": ed.history.rev, "dirty": ed.history.dirty, "undo": ed.history.undo_label,
            "redo": ed.history.redo_label, "name": p.name, "path": ed.path or "",
            "fps": list(tl.fps), "frame": tl.frame, "tps": TPS, "size": list(tl.size), "end": tl.end,
            "tracks": tracks, "seams": [to_dict(s) for s in tl.seams], "markers": list(tl.markers),
            "media_rev": self.media_rev,
            "media": [{"id": m.id, "name": names[m.id], "path": m.path, "kind": m.kind, "dur": m.dur,
                       "fps": list(m.fps) if m.fps else None, "size": list(m.size) if m.size else None,
                       "audio": m.audio, "missing": not os.path.exists(m.path), "draft": m.path in drafts,
                       "conform": mediamod.conform_text(m.conform) if m.kind == "video" else "",
                       "conform_short": mediamod.conform_text(m.conform, short=True) if m.kind == "video" else ""}
                      for m in p.media if not m.origin.get("gfx")],
            "pos": self.pos, "playing": self.playing, "duck": duck.plan(tl)[1],
            "seam_badges": self._seams.badges(tl, p.media_by_id()), "bypass": self._bypass,
            "sound": self._sound.view(tl, p.media_by_id()), "parts": self._sound.parts_view(),
            "outfits": self._outfit.states(tl, p.media_by_id()),
            "diag": self._diag.view(), "gen": self._gen.view(), "cmp": self._cmp_view(), "pid": p.id, "cl_open": self._cl_open(),
            **self._seams.pending_view(tl, p.media_by_id()),
        }

    @safe
    def state(self):
        return {"view": self._view(), "settings": self._public_settings(),
                "keys": keymap.build(overrides=self._settings.get("keys")), "recover": self._recoverable(),
                "engine": self._engine}

    def _set_engine(self, state, detail=""):
        self._engine = {"state": state, "detail": detail}
        self._log.info("재생 엔진: %s %s", state, detail)
        self._notify({"type": "engine", **self._engine})

    @safe
    def reveal_log(self):
        """기록 파일이 있는 폴더를 연다."""
        if os.name == "nt":
            os.startfile(self._data)
        return {"path": os.path.join(self._data, "editor.log")}

    @safe
    def thumbs(self):
        """미디어 썸네일 (바뀔 때만 화면이 가져간다)."""
        return {"media_rev": self.media_rev, "thumbs": {m.id: self._thumbs.get(m.sig, "") for m in self._ed.project.media}}

    def _set_cad_dir(self):
        """프레임 간격 검사 결과를 캐시 폴더에 남긴다 (다시 불러올 때 빠르게)."""
        try:
            from . import seamwork
            seamwork.CAD_DIR = self._cache
        except Exception:      # noqa: BLE001  엔진이 없으면 검사도 없다
            pass

    def _changed(self, extra=None):
        self._user_at = time.time()          # 사용자가 방금 편집함 (미리 해 두는 일은 잠시 쉰다)
        self._schedule_reload()
        out = {"view": self._view()}
        if extra:
            out.update(extra)
        return out

    # ── 편집 ──────────────────────────────────────────────
    @safe
    def do(self, op, kw):
        if op not in ops.OPS:
            raise ValueError(f"알 수 없는 동작: {op}")
        kw = dict(kw or {})
        if op in ("trim", "trim_cut", "sound_cut", "sound_pull", "set_xfade"):
            kw.setdefault("media_dur", self._ed.media_dur())
        if op == "set_fx" and isinstance(kw.get("fx"), dict):
            kw["fx"] = Fx.load(kw["fx"])
        extra = {}
        if op == "ripple_delete_clips":
            extra["report"] = self._report(ops.span_report(self._ed.timeline, kw.get("clip_ids", [])))
        with self._lock:
            self._ed.do(op, merge=kw.pop("_merge", None), **kw)
        return self._changed(extra)

    @safe
    def duck_on(self, clip_ids, cfg=None):
        """이 소리들이 날 때 배경음악을 낮춘다. 소리가 나는 곳은 파형에서 찾는다 (배경음악을 없앤 소리가 있으면 그것으로).
        cfg: {db, in, out, all, to} 가운데 바꿀 것만. 없는 것은 지금 값 그대로, 처음이면 기본값."""
        cfg, steps = dict(cfg or {}), {}
        by, tl = self._ed.project.media_by_id(), self._ed.timeline
        clean = self._sound.wanted(tl, by)
        for i in clip_ids:
            tr, c = tl.find(i)
            old = duck.fx_of(c, "duck")
            base = dict(old.p) if old else {"db": -12.0, "in": TPS * 3 // 10, "out": TPS * 6 // 10, "all": False, "to": duck.targets(tl, c, tr.id)}
            q = {**base, **cfg}
            if not q["to"]:
                raise ValueError("낮출 배경음악이 없습니다. 배경음악을 다른 소리 트랙에 먼저 놓아 주세요" if not old else "낮출 트랙을 하나는 골라 주세요")
            if not old or cfg.get("find"):
                wave = None
                if i in clean:
                    from nfsound import clean as cl
                    wf = cl.wave_file(self._sound.path(clean[i][0], clean[i][1]))
                    if os.path.exists(wf):
                        with open(wf, "rb") as f:
                            wave = f.read()
                q["on"] = duckfind.spans(wave or prep.make_wave(self._cache, by[c.media]))
            q.pop("find", None)
            steps[i] = q
        with self._lock:
            self._ed.do("set_duck", clip_ids=list(clip_ids), p=steps)
        return self._changed({"found": sum(len(duck.sounds(self._ed.timeline.find(i)[1], steps[i])) for i in clip_ids)})

    @safe
    def drag_preview(self, kw):
        """끄는 동안: 지금 놓으면 어떻게 될지 (아무것도 바꾸지 않는다)."""
        try:
            return {"ok": True, **ops.drag_preview(self._ed.timeline, **dict(kw or {}))}
        except ops.EditError as e:
            return {"ok": True, "no": str(e)}

    @safe
    def batch(self, steps, label):
        with self._lock:
            self._ed.batch([(op, dict(kw)) for op, kw in steps], label)
        return self._changed()

    @staticmethod
    def _report(items):
        """함께 지워지거나 잘린 것을 한 줄로. 예: '함께 처리됨: 소리 1곳 잘림 · 자막 1개 지움'"""
        if not items:
            return ""
        names = {"video": "영상", "audio": "소리", "text": "자막"}
        acts = {"removed": "지움", "cut": "잘림", "shortened": "줄임"}
        count = {}
        for it in items:
            k = (it["kind"], it["action"])
            count[k] = count.get(k, 0) + 1
        parts = [f"{names[k]} {n}{'곳' if a == 'cut' else '개'} {acts[a]}" for (k, a), n in count.items()]
        return "함께 처리됨: " + " · ".join(parts)

    @safe
    def undo(self):
        before, eye = self._seams.seam_pairs(self._ed.project.timeline), self._seams.eye.keys()
        label = self._ed.undo()
        self._seams.eye.changed(eye)
        self._seams.after_history(before, self._ed.project)      # 체크리스트로 한 작업을 되돌리면 그 자리는 다시 '확인 전'
        self._order.after_undo(label)
        return self._changed({"did": f"되돌림: {label}" if label else ""})

    @safe
    def redo(self):
        before, eye = self._seams.seam_pairs(self._ed.project.timeline), self._seams.eye.keys()
        label = self._ed.redo()
        self._seams.eye.changed(eye)
        self._seams.after_history(before, self._ed.project, redo=True)
        self._order.after_undo(label, redo=True)
        return self._changed({"did": f"다시 함: {label}" if label else ""})

    @safe
    def parse_tc(self, text):
        return {"t": parse_tc(text, self._ed.timeline.fps)}

    # ── 미디어 ──────────────────────────────────────────────
    @safe
    def import_media(self, paths=None, to_timeline=True):
        if paths is None:
            if not self._dialogs:
                raise ValueError("파일 고르기 창을 열 수 없습니다")
            paths = self._dialogs.open_files(self._settings.get("last_dir", ""))
            if not paths:
                return {"view": self._view(), "added": 0}
        packs = [p for p in paths if p.lower().endswith(".nfcdict")]
        for p in packs[:1]:                      # 창에 끌어다 놓은 사전 팩 (중간본 59)
            r = self.dict_install(p)
            self._notify({"type": "status", "text": f"사전 팩 {r['version']}을 넣었습니다 ({r['count']:,}개 항목)"} if r.get("ok") else {"type": "toast", "text": r.get("error", ""), "err": True})
        if packs and len(packs) == len(paths):
            return self._changed({"added": 0, "errors": []})
        paths = sorted({os.path.abspath(p) for p in paths if p not in packs}, key=_natural)
        have = {m.path for m in self._ed.project.media}
        fps = self._ed.timeline.fps
        new, errors, again = [], [], []
        todo = []
        for p in paths:
            if not p.lower().endswith(mediamod.EXTS):
                errors.append(f"지원하지 않는 파일: {os.path.basename(p)}")
                continue
            if p in have:
                again.append(p)
                continue
            todo.append(p)
        frame = self._ed.timeline.frame
        if len(todo) > 1:
            self._notify({"type": "status", "text": f"영상 {len(todo)}개를 살펴보는 중…"})

        one = self._look
        t0 = time.time()
        if len(todo) > 1:                 # 여러 개는 나란히 검사 (순서는 그대로)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(min(4, len(todo))) as ex:
                futs = [ex.submit(one, p) for p in todo]
            results = []
            for f in futs:
                try:
                    results.append(f.result())
                except (ValueError, OSError) as e:
                    errors.append(str(e))
            new = results
        else:
            for p in todo:
                try:
                    new.append(one(p))
                except (ValueError, OSError) as e:
                    errors.append(str(e))
        if todo:
            self._log.info("미디어 검사 %d개 %.1f초", len(todo), time.time() - t0)
        if new:
            with self._lock:
                proj = self._ed.project
                tl = proj.timeline
                old_ids = {c.id for t in proj.timeline.tracks for c in t.clips}
                if to_timeline:
                    for m in new:
                        tl = ops.place_sound(tl, m) if m.kind == "audio" else ops.append_media(tl, m)      # 소리는 무비 위에 (중간본 61-1)
                self._ed.history.commit(replace(proj, media=proj.media + tuple(new), timeline=ops.pack(tl)),
                                       f"미디어 추가 {len(new)}개")
                if to_timeline:                  # 컷 체크리스트는 불러오면서 생긴 이음새만 (원래 클립과 새 영상이 만나는 곳 포함)
                    self._seams.watch_import(self._ed.project, old_ids)
            self._settings["last_dir"] = os.path.dirname(paths[0])
            self._save_settings()
            self.media_rev += 1
            threading.Thread(target=self._make_thumbs, args=(new,), daemon=True).start()
            self._tell_conform([m for m in new if m.conform])
            ask = self._diag.on_import(new)
            if ask:
                self._notify({"type": "diag_ask", **ask})
        if again:                                # 이미 목록에 있는 파일: 말없이 넘기지 않고 타임라인에 또 넣을지 묻는다 (중간본 58-1)
            self._notify({"type": "again", "ids": [next(m.id for m in self._ed.project.media if m.path == p) for p in again], "names": [os.path.basename(p) for p in again]})
        return self._changed({"added": len(new), "errors": errors})

    def _look(self, p):
        """파일 하나 검사 → Media."""
        fps = self._ed.timeline.fps
        m = mediamod.probe(p, fps)
        if prep.needs_conform(m):
            # 30fps 등: 24fps로 정리한 뒤의 길이는 영상 길이로 바로 안다 (cadence.target). 어느 장을 뺄지 고르는
            # 검사는 영상 전체를 봐야 하므로 타임라인에 올린 뒤 뒤에서 한다 (중간본 45: 2분 영상에 40초씩 기다리던 것)
            try:
                from nfc import cadence, io as nio
                from . import seamwork
                if fps == (24, 1):
                    m = replace(m, dur=min(m.dur, cadence.target(nio.probe(m.path)) * self._ed.timeline.frame))
                r = seamwork.cadence_ready(m.path)
                if r:
                    m = self._with_conform(m, r)
            except Exception:      # noqa: BLE001
                self._log.exception("프레임 정리 길이 계산 실패: %s", p)
        return m

    def _with_conform(self, m, plan):
        c = mediamod.conform_info(plan)
        return replace(m, conform=c if self._ed.timeline.fps == (24, 1) else dict(c, skipped=True))

    def _queue_cadence(self, p):
        """24fps가 아닌 영상의 프레임 검사를 뒤에서. 끝나면 설명을 붙이고 24fps로 맞춘 사본을 만든다. → 아직 검사 중인 소재들"""
        from . import seamwork
        used = {c.media for _, c in p.timeline.clips() if c.media}
        wait = set()
        for m in p.media:
            if m.id not in used or not prep.needs_conform(m) or not os.path.exists(m.path):
                continue
            if seamwork.cadence_ready(m.path):
                if not m.conform:
                    self._settle_conform(m)
                continue
            key = f"cad:{m.sig}"
            if self._cad_fail.get(key, 0) >= 2:
                continue
            wait.add(m.id)

            def run(ctx, m=m):
                n = max(1, int(m.dur / TPS * m.fps[0] / m.fps[1]))
                seamwork.cadence_of(m.path, lambda i: ctx.progress(min(1.0, i / n)))
                return m
            self._after[key] = lambda job: self._settle_conform(job.result, tell=True)
            self._q.add("cadence", run, lane="light", prio=4, key=key, label=os.path.basename(m.path))
        return wait

    def _settle_conform(self, m, tell=False):
        """검사 결과(설명)를 소재에 붙인다. 길이는 그대로라 편집은 바뀌지 않고, 되돌리기 목록에도 남지 않는다."""
        from . import seamwork
        r = seamwork.cadence_ready(m.path)
        if not r:
            return
        with self._lock:
            def fix(p):
                if not any(x.path == m.path and not x.conform for x in p.media):
                    return p
                return replace(p, media=tuple(self._with_conform(x, r) if x.path == m.path and not x.conform else x for x in p.media))
            self._ed.history.patch(fix)
        self.media_rev += 1
        if tell:
            self._cad_told.append(self._with_conform(m, r))
            if not any(j.kind == "cadence" and j.key != f"cad:{m.sig}" for j in self._q.pending()):    # 여러 개는 다 끝난 뒤 한 번에
                items, self._cad_told = self._cad_told, []
                self._tell_conform(items)
        self._notify({"type": "refresh"})

    def _tell_conform(self, items):
        """불러온 영상의 프레임 정리 결과를 알린다 (24fps가 아닌 영상만)."""
        rows = [(os.path.basename(m.path), mediamod.conform_text(m.conform, short=True))
                for m in items if m.kind == "video" and m.conform.get("type") not in (None, "", "24")]
        for name, text in rows:
            self._log.info("프레임 정리 %s: %s", name, text)
        if not rows:
            return
        if self._ed.timeline.fps != (24, 1):
            real24 = [m for m in items if m.conform.get("type") == "dup"]
            if real24:
                self._notify({"type": "notice", "text": f"{os.path.basename(real24[0].path)}"
                              f"{f' 외 {len(real24) - 1}개' if len(real24) > 1 else ''}는 실제로 24fps로 만든 영상입니다. "
                              "편집 화면이 24fps가 아니라 복사 프레임 때문에 끊겨 보일 수 있습니다 (24fps 편집 화면을 권합니다)."})
            return
        head = rows[0][0] + (f" 외 {len(rows) - 1}개" if len(rows) > 1 else "")
        body = " / ".join(f"{n}: {t}" for n, t in rows[:4]) + (" …" if len(rows) > 4 else "")
        self._notify({"type": "notice", "text": f"프레임 정리 · {body}" if len(rows) <= 4 else f"프레임 정리 · {head} — {body}"})

    def _make_thumbs(self, items):
        """미디어 칸의 작은 그림. 여러 개는 셋씩 나란히, 만들어지는 대로 보여 준다."""
        from concurrent.futures import ThreadPoolExecutor
        todo = [m for m in items if m.kind in ("video", "image") and m.sig not in self._thumbs]
        shown = time.time()

        def tell():
            self.media_rev += 1
            self._notify({"type": "media", "media_rev": self.media_rev})
        with ThreadPoolExecutor(3) as ex:
            for m, th in zip(todo, ex.map(lambda m: mediamod.thumbnail(m.path, os.path.join(self._cache, "thumb"), m.sig,
                                                                       at=0 if m.kind == "image" else min(1.0, m.dur / TPS / 2)), todo)):
                self._thumbs[m.sig] = th
                if time.time() - shown > .5:
                    shown = time.time()
                    tell()
        tell()

    @safe
    def add_to_timeline(self, media_ids, at=None, track=None, split=False, xf=None):
        """미디어를 타임라인에. at이 없으면 끝에 붙인다.
        at이 있으면: split=False → 가까운 클립 경계에 끼워 넣기, split=True → 바로 그 자리에서 갈라 끼우기 (뒤는 밀림).
        소리 파일(split=False)은 놓은 시간 그대로 무비 위의 소리 트랙에 쌓는다 (차 있으면 새 트랙, track "+"도 새 트랙).
        이미지(split=False)는 캠타시아처럼 놓은 시간에 영상 위로 겹쳐 놓는다 (track이 없으면 가운데 화면에 놓은 것).
        xf: 이미지 위치·크기 (가운데 화면에 놓을 때)."""
        by = self._ed.project.media_by_id()
        tl = self._ed.timeline
        with self._lock:
            made = []
            old = {c.id for _, c in tl.clips()}
            if at is not None and not old:
                at = 0                                  # 맨 처음 넣는 것은 어디에 놓아도 맨 앞에 (중간본 61)
            kinds = {by[i].kind for i in media_ids}
            if "video" in kinds and len(kinds) > 1:     # 섞어 고른 것: 무비를 차례로 이어 놓은 뒤, 이미지와 소리는 그 시작 자리에 위로 쌓는다 (중간본 61-2)
                media_ids = sorted(media_ids, key=lambda i: ("video", "image", "audio").index(by[i].kind))
                if at is not None:
                    at = (at + tl.frame // 2) // tl.frame * tl.frame if split else self._edge_near(tl, at)
            t0, im = at, at
            for mid in media_ids:
                m = by[mid]
                if m.kind == "audio" and "video" in kinds and at is not None:
                    tl = ops.place_sound(tl, m, t0, None if track == "+" else track)
                    continue
                if m.kind == "image" and "video" in kinds and at is not None:
                    tl, im = ops.place_image(tl, m, im), im + ops.IMAGE_LEN
                    continue
                if m.kind == "audio" and not (split and old):
                    tl = ops.place_sound(tl, m, at, track)      # 소리 파일은 놓은 시간 그대로 무비 위에 쌓는다 (중간본 61-1)
                elif at is None:
                    tl = ops.append_media(tl, m)
                elif m.kind == "image" and not split:
                    tl = ops.place_image(tl, m, at, track_id=track, xf=xf)
                    at += ops.IMAGE_LEN
                else:
                    from nfcore.model import Clip
                    link = new_id("l") if m.kind == "video" and m.audio else None
                    src, dur = ops.media_span(m)
                    items = []
                    if m.kind in ("video", "image"):
                        items.append((track or tl.first("video").id, Clip(new_id("c"), 0, dur, media=m.id, src_in=src, link=link)))
                        made.append(items[-1][1].id)
                    if m.audio:
                        items.append((tl.first("audio").id, Clip(new_id("c"), 0, dur, media=m.id, src_in=src, link=link)))
                    at = (at + tl.frame // 2) // tl.frame * tl.frame if split else self._edge_near(tl, at)
                    tl = (ops.insert_movie if m.kind == "video" else ops.insert)(tl, at, items)
                    at += dur
            ops.check(tl, self._ed.media_dur())
            n = f" {len(media_ids)}개" if len(media_ids) > 1 else ""
            label = "소리 넣기" if not split and all(by[i].kind == "audio" for i in media_ids) else "갈라 끼워 넣기" if split else "이미지 넣기" if all(by[i].kind == "image" for i in media_ids) else "타임라인에 넣기"
            self._ed.history.commit(replace(self._ed.project, timeline=ops.pack(tl)), label + n)
            if at is None:
                made = [c.id for _, c in tl.clips() if c.id not in old]
            self._seams.watch_import(self._ed.project, None, set(made))      # 목록에서 넣은 컷의 이음새도 컷 체크리스트에 (중간본 58-1)
        return self._changed()

    # ── 그래픽 (중간본 62) ─────────────────────────────────
    @safe
    def add_gfx(self, g, at, track=None, xf=None, dur=None):
        """텍스트·말풍선·화살표·도형·이동 경로를 영상 위에 얹는다. 이미지와 같은 자리에 쌓인다. 다른 클립은 움직이지 않는다."""
        gfx.clean(g)
        cid = new_id("c")
        with self._lock:
            p = self._ed.project
            tl = ops.place_image(p.timeline, gfx.GFX, at, track_id=track, xf=xf, clip_id=cid, data={"gfx": g}, name="그래픽",
                                 dur=max(1, int(dur or ops.IMAGE_LEN) // p.timeline.frame) * p.timeline.frame)
            tl = ops.pack(tl)
            media = p.media if any(m.id == gfx.ID for m in p.media) else p.media + (gfx.GFX,)
            ops.check(tl, {m.id: m.dur for m in media})
            self._ed.history.commit(replace(p, media=media, timeline=tl), gfx.TYPES[g["type"]] + " 넣기")
        return self._changed({"made": cid})

    @safe
    def gfx_jobs(self):
        return {"jobs": self._gfx.jobs()}

    @safe
    def gfx_put(self, key, frames, order=None, box=None, error=None, done=True):
        return self._gfx.put(key, frames, order, box, error, done)

    @safe
    def fonts(self):
        return {"fonts": self._gfx.fonts()}

    @safe
    def gfx_presets(self, items=None):
        """'내 모양': 꾸민 그래픽을 이 컴퓨터에 남겨 다른 프로젝트에서도 쓴다."""
        if items is not None:
            if not isinstance(items, list) or len(items) > 60:
                raise ValueError("내 모양은 60개까지 남길 수 있습니다")
            self._settings["gfx_presets"] = [{"id": str(x["id"])[:40], "name": str(x.get("name", ""))[:40], "g": gfx.clean(x["g"])} for x in items]
            self._save_settings()
        return {"items": self._settings.get("gfx_presets") or []}

    @safe
    def sound_spot(self, media_id, at, track=None):
        """끄는 동안: 이 소리를 놓으면 들어갈 자리 {track(""이면 새 트랙), at, dur}. 아무것도 바꾸지 않는다."""
        tl, by, rows = self._ed.timeline, self._ed.project.media_by_id(), []
        f = tl.frame
        at = 0 if tl.end == 0 else max(0, (int(at) + f // 2) // f * f)
        was = {t.id for t in tl.tracks}
        for n, i in enumerate(media_id if isinstance(media_id, list) else [media_id]):      # 여러 개면 차례로 놓아 본다 (중간본 61-2)
            tl = ops.place_sound(tl, by[i], at, track, clip_id=f"spot{n}")
            t, c = tl.find(f"spot{n}")
            rows.append({"id": i, "track": t.id if t.id in was else "", "on": t.id, "at": at, "dur": c.dur})
        return {**rows[0], "rows": rows, "fresh": len({t.id for t in tl.tracks} - was)}

    @safe
    def remove_media(self, media_ids):
        """미디어 목록에서 지운다. 타임라인에서 쓰는 클립도 함께 지운다 (빈자리를 남김). 되돌리기 한 단계."""
        ids = set(media_ids)
        with self._lock:
            p = self._ed.project
            tl = p.timeline
            used = [c.id for _, c in tl.clips() if c.media in ids]
            if used:
                tl = ops.delete_clips(tl, used, ripple=False, linked=False)
            media = tuple(m for m in p.media if m.id not in ids)
            if len(media) == len(p.media):
                raise ValueError("지울 미디어를 찾을 수 없습니다")
            self._ed.history.commit(replace(p, media=media, timeline=ops.pack(tl)),
                                    f"미디어 지우기 {len(p.media) - len(media)}개" + (f" (클립 {len(used)}개 포함)" if used else ""))
        self.media_rev += 1
        return self._changed()

    @staticmethod
    def _edge_near(tl, t):
        """클립 한가운데에 떨어뜨리면 가까운 클립 경계로 옮긴다 (클립이 둘로 갈라지지 않게)."""
        for tr in tl.tracks:
            if tr.kind != "video":
                continue
            for c in tr.clips:
                if c.start < t < c.end:
                    return c.start if t - c.start < c.end - t else c.end
        return t

    @safe
    def relink(self, media_id, path=None):
        if path is None:
            got = self._dialogs.open_files(self._settings.get("last_dir", ""), multiple=False) if self._dialogs else None
            if not got:
                return {"view": self._view()}
            path = got[0]
        p = self._ed.project
        media = tuple(replace(m, path=os.path.abspath(path)) if m.id == media_id else m for m in p.media)
        self._ed.set_project("영상 다시 연결", media=media)
        self.media_rev += 1
        threading.Thread(target=self._make_thumbs, args=([m for m in media if m.id == media_id],), daemon=True).start()
        return self._changed()

    # ── 프로젝트 ──────────────────────────────────────────
    @safe
    def new_project(self):
        self._drop_autosaves()
        self._ed = Editor(new_project("새 프로젝트", fps=tuple(self._settings["fps"])))
        self._after_open()
        return self._changed()

    @safe
    def open_project(self, path=None):
        if path is None:
            got = self._dialogs.open_project(self._settings.get("last_dir", "")) if self._dialogs else None
            if not got:
                return {"view": self._view()}
            path = got
        ed = Editor.open(path)
        self._drop_autosaves()
        self._ed = ed
        self._remember(path)
        self._after_open()
        missing = [os.path.basename(m.path) for m in projfile.missing_media(ed.project)]
        return self._changed({"missing": missing})

    def _after_open(self):
        self._seams.watch.clear()            # 저장한 프로젝트를 열 때는 컷 체크리스트를 띄우지 않는다 (불러온 영상만)
        self._seams.done_once.clear()
        self._seams.announce = False
        self._seams.analyzing.clear()
        self._seams.eye.drop()
        self.media_rev += 1
        self.pos = 0
        c = self._cmp
        if c and c.get("mode") == "ref" and c.get("ref") not in ("prev", "next"):
            self._cmp = {"mode": "ref", "ref": "prev"}       # 저장한 기준·색감 맞춤 기준은 앞 프로젝트 것이라 앞 컷 끝으로
        self._viewer.frame = self._ed.timeline.frame
        threading.Thread(target=self._make_thumbs, args=(list(self._ed.project.media),), daemon=True).start()

    @safe
    def save(self, save_as=False):
        path = self._ed.path
        if save_as or not path:
            got = self._dialogs.save_project(self._settings.get("last_dir", ""), self._suggest_name()) if self._dialogs else None
            if not got:
                return {"view": self._view(), "saved": False}
            path = got if got.lower().endswith(projfile.EXT) else got + projfile.EXT
        with self._lock:
            name = os.path.splitext(os.path.basename(path))[0]
            p = self._ed.project
            if p.name != name or p.notes.get("saved_path") != path:
                self._ed.history.state = replace(p, name=name, notes={**p.notes, "saved_path": path})
            self._ed.save(path)
        self._remember(path)
        self._drop_autosaves()
        return {"view": self._view(), "saved": True}

    def _suggest_name(self):
        p = self._ed.project
        if p.name and p.name != "새 프로젝트":
            return p.name
        return os.path.splitext(os.path.basename(p.media[0].path))[0] if p.media else "새 프로젝트"

    def _remember(self, path):
        rec = [path] + [r for r in self._settings["recent"] if r != path]
        self._settings["recent"] = rec[:10]
        self._settings["last_dir"] = os.path.dirname(path)
        self._save_settings()

    # ── 자동 저장과 복구 ──────────────────────────────────
    def _autosave_loop(self):
        while not self._closed.wait(AUTOSAVE_SEC):
            self._autosave_now()

    def _autosave_now(self):
        h = self._ed.history
        if h.dirty and h.rev != self._auto_rev:
            try:
                projfile.autosave(self._ed.project, self._auto)
                self._auto_rev = h.rev
            except OSError:
                pass

    def _drop_autosaves(self):
        for f in projfile.autosaves(self._auto, self._ed.project.id):
            try:
                os.remove(f)
            except OSError:
                pass

    def _recoverable(self):
        out, seen = [], set()
        for f in projfile.autosaves(self._auto):
            pid = os.path.basename(f).split("-")[0]
            if pid in seen or pid == self._ed.project.id:
                continue
            seen.add(pid)
            try:
                p = projfile.load(f)
            except (OSError, ValueError):
                continue
            out.append({"path": str(f), "name": p.name, "clips": sum(len(t.clips) for t in p.timeline.tracks),
                        "time": time.strftime("%m월 %d일 %H:%M", time.localtime(os.path.getmtime(f)))})
        return out[:3]

    @safe
    def recover(self, path, accept=True):
        """자동 저장본으로 이어서 하기 (accept=False면 그 자동 저장본을 지운다)."""
        pid = os.path.basename(path).split("-")[0]
        if not accept:
            for f in projfile.autosaves(self._auto, pid):
                os.remove(f)
            return {"recover": self._recoverable()}
        p = projfile.load(path)
        p = replace(p, timeline=ops.pin_base(p.timeline))     # 영상·소리 트랙을 맨 아래에 붙여 둔다
        self._ed = Editor(p)
        self._ed.path = p.notes.get("saved_path") or None
        self._ed.history.saved_rev = -1          # 저장 전 상태로 표시
        self._after_open()
        return self._changed({"recover": self._recoverable()})

    # ── 재생 ──────────────────────────────────────────────
    def _attach_viewer(self, viewer):
        self._viewer = viewer
        self._schedule_reload(0)

    def _prepare_black(self, wait=True):
        try:
            g = mediamod.black_clip(self._cache, self._ed.timeline.fps, wait)
        except OSError:
            return
        if g:
            first = not self._gap
            self._gap = g
            if first and wait:
                self._schedule_reload(bg=True)   # 무음·빈자리 파일이 생겼으니 재생 목록을 다시 (재생 중에 막지 않게 뒤에서 만든 경우)

    def _on_view_event(self, e):
        if e.get("type") == "pos":
            self.pos = e["t"]
        elif e.get("type") == "play":
            self.playing = e["playing"]
            (self._q.hold if self.playing else self._q.release)("heavy")
            if not self.playing and self._reload_deferred:
                self._schedule_reload(0.05)          # 재생하는 동안 미뤄 둔 화면 바꾸기
        self._notify(e)

    def _schedule_reload(self, delay=0.15, bg=False):
        """편집이 몰아칠 때 매번 다시 넣지 않도록 잠깐 모았다가 한 번에.
        bg: 뒤 작업(사본·섞은 소리·처리 화면)이 끝나서 다시 넣는 것 — 1초씩 모으되 처음 요청에서 2.5초는 넘기지 않는다."""
        with self._reload_lock:
            now = time.time()
            if bg:
                if self._reload_first is None:
                    self._reload_first = now
                delay = min(max(delay, BG_RELOAD), max(0.0, self._reload_first + BG_RELOAD_MAX - now))
                if self._reload_timer and not self._reload_bg:
                    return                       # 편집 때문에 곧 다시 넣을 참이면 그대로 둔다
            else:
                self._reload_bg = False
            if self._reload_timer:
                self._reload_timer.cancel()
            self._reload_bg = bg and (self._reload_bg or not self._reload_timer)
            run_bg = self._reload_bg

            def go():
                with self._reload_lock:
                    self._reload_timer, self._reload_first = None, None
                    self._reload_bg = False
                    self._reloading += 1
                try:
                    self._reload(bg=run_bg)
                finally:
                    with self._reload_lock:
                        self._reloading -= 1
            self._reload_timer = threading.Timer(max(0.0, delay), go)
            self._reload_timer.daemon = True
            self._reload_timer.start()

    def _reload(self, bg=False):
        self._reload_main(bg)
        self._reload_cmp()

    def _reload_main(self, bg=False):
        """지금 타임라인을 재생 화면에 넣는다. 사본·섞은 소리가 준비된 만큼 쓰고, 모자란 것은 뒤에서 만든다."""
        try:
            if not self._gap:
                self._prepare_black(wait=False)   # 다른 곳에서 만드는 중이면 기다리지 않는다 (다 되면 다시 넣음)
            p = self._ed.project
            tl, by = p.timeline, p.media_by_id()
            sigs = {m.id: m.sig for m in p.media}
            self._queue_prep(p)
            try:
                self._seams.scan(p)
            except Exception:      # noqa: BLE001  컷 연결 일로 재생이 막히지 않게
                self._log.exception("컷 연결 작업 넣기 실패")
            root = self._cache
            images = frozenset(m.id for m in p.media if m.kind == "image")
            segs = resolve.video_segments(tl, sigs, cached=lambda k: os.path.exists(prep.render_path(root, k)),
                                          images=images, bypass=self._bypass, prev=self._zone_prev)
            segs, zoom = self._punch.weave(segs, tl, by, sigs, self._bypass)
            self._base_segs = [(g, self._base_file(g, tl, by, sigs)) for g in segs]
            segs = self._comp_pieces(segs, tl, by, sigs)

            def path_of(g):
                if g.kind == "cache":
                    return prep.render_path(root, g.ref)
                m = by[g.ref]
                px = prep.proxy_path(root, m)
                return px if prep.needs_proxy(m) and os.path.exists(px) and not self._diag.skip_proxy(m) else m.path
            video = resolve.mpv_edl(segs, path_of, self._gap) if segs else None
            audio = self._audio_edl(tl, by, sigs)
            key = (video, audio)
            if key == self._last_load:
                self._set_live(*self._live_next)
                self._set_punch(zoom)
                return
            last = self._last_load
            if last and last[0] == video:
                if self._viewer.set_audio(audio):
                    self._last_load, self._loaded_tl = key, tl
                    self._set_live(*self._live_next)
                    self._set_punch(zoom)
                    return              # 소리만 달라짐: 화면은 그대로 두고 소리만 바꾼다 (깜박임 없음)
            elif bg and self.playing and last and tl is self._loaded_tl:
                # 재생 중에 뒤 작업이 끝나 화면 파일만 바뀜 (타임라인은 그대로): 화면을 다시 넣으면 끊기므로
                # 멈출 때 바꾼다. 소리만은 지금 바꿔 둔다 (같은 타임라인이라 자리는 같음)
                if last[1] != audio and self._viewer.set_audio(audio):
                    self._last_load = (last[0], audio)
                # 재생 위에 바로 얹은 것(_set_live)도 그대로 둔다: 합성본으로 바꿔 넣을 때까지 계속 보이게 (중간본 63)
                self._reload_deferred = True
                return
            self._last_load, self._loaded_tl = key, tl
            self._reload_deferred = False
            self._viewer.frame = tl.frame
            self._set_live(*self._live_next)
            self._viewer.load(tl.end, video, audio, keep=min(self.pos, tl.end))
            self._set_punch(zoom)
        except Exception as e:      # noqa: BLE001  재생 문제로 편집이 막히지 않게
            self._last_load = None
            self._log.exception("재생 목록 다시 넣기 실패")
            self._notify({"type": "error", "text": f"재생 화면을 새로 고치지 못했습니다: {e}"})

    def _fx_file(self, clip_id, tl, sigs):
        """그 클립의 효과(색감 맞춤 등)를 입혀 만들어 둔 파일 (없으면 None)."""
        try:
            _, c = tl.find(clip_id)
        except KeyError:
            return None, None
        k = resolve.fx_key(sigs.get(c.media, c.media), c.fx, self._bypass) if c.kind == "media" else None
        path = prep.render_path(self._cache, k) if k else None
        return (path, k) if path and os.path.exists(path) else (None, None)

    def _base_file(self, g, tl, by, sigs):
        """조각을 틀 파일 (이미지 겹침은 빼고 밑 영상만). 정지 화면에 쓴다."""
        if g.kind == "cache":
            return prep.render_path(self._cache, g.ref)
        if not g.ref or g.ref not in by:
            return None
        if g.under:
            return prep.render_path(self._cache, g.under[0])
        if g.kind == "comp" and g.clip:
            f, _ = self._fx_file(g.clip, tl, sigs)
            if f:
                return f
        m = by[g.ref]
        px = prep.proxy_path(self._cache, m)
        return px if prep.needs_proxy(m) and os.path.exists(px) and not self._diag.skip_proxy(m) else m.path

    def _comp_pieces(self, segs, tl, by, sigs, overlay=True):
        """이미지가 겹친 조각 → 만들어 둔 합성 화면. 아직이면 밑 영상(없으면 검은 화면)으로 틀고 뒤에서 만든다."""
        if not any(g.kind == "comp" for g in segs):
            self._comp_drop(overlay, set())
            if overlay:
                self._live_next = ([], tl)
                self._gfx.ask({})
            return segs
        root = self._cache
        by_clip = {c.id: c for _, c in tl.clips()}
        ramps = resolve.image_ramps(tl, frozenset(m.id for m in by.values() if m.kind == "image"))
        out, todo, live, draw, starts = [], [], [], {}, {}

        def item(c):                                 # 합성 전에 재생 화면에 바로 얹을 것 (_set_live → 재생기)
            if gfx.of(c):
                return {"gfx": gfxdesk.spec_of(c, tl.size, tl.fps)[0], "at": c.start, "f": tl.frame, "vw": prep.view_size(tl.size)[0]}
            fx = gfx.ani(c)
            return {"path": by[c.media].path, **prep.image_xf(c, by[c.media], tl.size), **({"ani": fx, "at": c.start, "dur": c.dur} if fx else {})}

        def under(g, wait=""):                       # 이미지를 뺀 밑 영상
            if g.under:
                return resolve.Seg(g.start, g.dur, "cache", g.under[0], g.under[1], g.clip, wait=wait)
            return resolve.Seg(g.start, g.dur, "media", g.ref, g.src_in, g.clip, wait=wait) if g.ref else resolve.Seg(g.start, g.dur, "gap", wait=wait)
        for g in segs:
            if g.kind != "comp":
                out.append(g)
                continue
            if any(by_clip[c].media not in by or not (gfx.of(by_clip[c]) or os.path.exists(by[by_clip[c].media].path)) for c in g.over):
                out.append(under(g))
                continue
            lack = dict(s for s in (gfxdesk.spec_of(by_clip[c], tl.size, tl.fps) for c in g.over if gfx.of(by_clip[c])) if not self._gfx.box(s[0]))
            fxf, fxk = (prep.render_path(root, g.under[0]), None) if g.under else self._fx_file(g.clip, tl, sigs) if g.clip else (None, None)
            k = prep.comp_key(g, by_clip, by, sigs, tl.size, tl.fps, ramps, base_sig=fxk)
            if os.path.exists(prep.render_path(root, k)):
                out.append(resolve.Seg(g.start, g.dur, "cache", k, 0, g.clip))
                continue
            out.append(under(g, k))
            draw.update(lack)
            starts.update({gfxdesk.spec_of(by_clip[c], tl.size, tl.fps)[0]: by_clip[c].start for c in g.over if gfx.of(by_clip[c])} if lack else {})
            imgs = [item(by_clip[c]) for c in g.over]
            if live and live[-1][1] == g.start and live[-1][2] == imgs:
                live[-1] = (live[-1][0], g.end, imgs)
            else:
                live.append((g.start, g.end, imgs))
            if lack:                                     # 글자·경로의 그림이 오면(gfxdesk.put) 다시 여기로 온다
                continue
            todo.append((abs(g.start - self.pos), k, prep.comp_spec(g, by_clip, by, tl.size, tl.fps, ramps,
                                                                    base_path=fxf, desk=self._gfx)))
        if overlay:
            self._live_next = (live, tl)
            self._gfx.ask(draw, at=starts)
        self._comp_drop(overlay, {k for _, k, _ in todo})
        for i, (_, k, spec) in enumerate(sorted(todo, key=lambda x: x[0])):
            self._q.add("comp", lambda ctx, k=k, spec=spec: prep.render_comp(root, k, spec, ctx), lane="light",
                        prio=8 if i < 2 else 6, key=k, label="이미지 겹치기")
        return out

    def _comp_drop(self, main, keys):
        """고치기 전 모습의 합성은 그만둔다 (글자나 경로를 여러 번 고치면 옛 모습이 줄줄이 쌓인다 — 중간본 62)."""
        self._comp_want[bool(main)] = keys
        live = self._comp_want[True] | self._comp_want[False]
        for j in self._q.pending():
            if j.kind == "comp" and j.key not in live:
                self._q.cancel(job_id=j.id)

    # ── 비교 화면 (진단 제안 하나만 적용한 모습) ──────────────
    def _cmp_target(self):
        """비교할 진단과 고침. 이미 적용했거나 사라졌으면 None."""
        c = self._cmp
        if not c or c.get("mode") != "diag":
            return None, None
        f = self._diag.find(c["id"])
        if not f or self._ed.project.diag.get(f.id, "open") != "open" or not any(x.id == c["fix"] for x in f.fixes):
            return None, None
        return f, c["fix"]

    def _cmp_view(self):
        if self._cmp and self._cmp.get("mode") == "diag" and not self._cmp_target()[0]:
            self._cmp, self._cmp_ear = None, "main"         # 적용했거나 사라짐
            self._cmp_ears()
        return dict(self._cmp, ear=self._cmp_ear) if self._cmp else None

    def _cmp_build(self):
        p = self._ed.project
        f, fix = self._cmp_target()
        if not f:
            return None
        tl = dg.preview(p.timeline, f, fix, self._ed.media_dur())
        cuts = [(kw["t0"], kw["t1"]) for op, kw in dg.plan(p.timeline, f, fix) if op == "delete_range" and kw.get("ripple")]
        self._cmp_map = cuts
        return replace(p, timeline=tl)

    def _cmp_time(self, t):
        for a, b in self._cmp_map:          # 뒤쪽 구간부터 (적용한 차례)
            if t >= b:
                t -= b - a
            elif t > a:
                t = a
        return t

    def _reload_cmp(self):
        v = self._cmpv
        if not v:
            return
        try:
            mode = (self._cmp or {}).get("mode")
            bypass = mode == "ba"
            if mode == "ba":
                p2, self._cmp_map = self._ed.project, []
            elif mode == "diag":
                p2 = self._cmp_build()
            else:
                p2 = None                                   # 기준(한 장)은 재생 엔진 없이 화면에 그림으로
            if p2 is None:
                if mode == "diag":
                    self._cmp, self._cmp_ear = None, "main"
                    self._cmp_ears()
                    self._notify({"type": "refresh"})
                if self._cmp_last is not None:
                    self._cmp_last = None
                    v.load(0, None)
                return
            tl, by = p2.timeline, p2.media_by_id()
            sigs = {m.id: m.sig for m in p2.media}
            if bypass:
                self._queue_prep(p2, bypass=True)
            elif p2 is not self._ed.project:
                self._queue_prep(p2)
            root = self._cache
            images = frozenset(m.id for m in p2.media if m.kind == "image")
            segs = resolve.video_segments(tl, sigs, cached=lambda k: os.path.exists(prep.render_path(root, k)),
                                          images=images, bypass=bypass, prev=self._zone_prev)
            segs = self._punch.weave(segs, tl, by, sigs, bypass, main=False)
            segs = self._comp_pieces(segs, tl, by, sigs, overlay=False)

            def path_of(g):
                if g.kind == "cache":
                    return prep.render_path(root, g.ref)
                m = by[g.ref]
                px = prep.proxy_path(root, m)
                return px if prep.needs_proxy(m) and os.path.exists(px) and not self._diag.skip_proxy(m) else m.path
            video = resolve.mpv_edl(segs, path_of, self._gap) if segs else None
            audio = self._audio_edl(tl, by, sigs, bypass)
            key = (video, audio)
            if key == self._cmp_last:
                return
            last, self._cmp_last = self._cmp_last, key
            if last and last[0] == video and v.set_audio(audio):
                return
            v.frame = tl.frame
            v.load(tl.end, video, audio, keep=self._cmp_time(self.pos))
            self._cmp_ears()
        except Exception:      # noqa: BLE001
            self._cmp_last = None
            self._log.exception("비교 화면 넣기 실패")

    def _cmp_unload_if_idle(self):
        """비교 화면에 재생할 것이 없으면(끔·기준 한 장) 두 번째 재생 엔진을 비운다 (숨긴 채 돌지 않게)."""
        if self._cmpv and (not self._cmp or self._cmp.get("mode") == "ref"):
            try:
                self._cmpv.load(0, None)
            except Exception:      # noqa: BLE001
                self._log.exception("비교 화면 비우기 실패")
            self._cmp_last = None

    def _cmp_ears(self):
        for v, on in ((self._viewer, self._cmp_ear == "main" or not self._cmpv),
                      (self._cmpv, self._cmp_ear == "cmp")):
            f = getattr(v, "set_mute", None) if v else None
            if f:
                f(not on)

    def _cmp_viewer(self):
        if self._cmpv is None and self._cmp_maker:
            try:
                self._cmpv = self._cmp_maker()
                z = getattr(self._cmpv, "set_zoom", None)
                if z:
                    z(*self._vz)                 # 지금 편집 화면과 같은 배율·위치로
            except Exception:      # noqa: BLE001
                self._log.exception("비교 화면 재생 엔진을 만들지 못했습니다")
                self._cmp_maker = None
        return self._cmpv

    def _set_punch(self, zoom):
        """확대한 화면을 아직 못 만든 구간: 재생 화면 자체를 확대해 보인다."""
        f = getattr(self._viewer, "set_punch", None)
        self._zoom_live = zoom
        if f:
            f(zoom)

    def _set_live(self, live, tl):
        """합성 전인 구간: 재생 화면에 이미지와 그래픽을 바로 얹고, 화면에는 그 구간을 알려 준다 (멈추면 정지 화면으로 보이게)."""
        if hasattr(self._viewer, "canvas"):
            self._viewer.canvas = tuple(tl.size)
        key = repr(live)
        if key == getattr(self, "_live_key", None):
            return
        self._live_key = key
        f = getattr(self._viewer, "set_overlays", None)
        if f:
            self._viewer.gfx = self._gfx
            f(tl.size, live)
        self._notify({"type": "comp", "pending": [[a, b] for a, b, _ in live]})

    def _audio_edl(self, tl, by, sigs, bypass=None):
        """섞은 소리 조각이 모두 준비됐으면 그 목록, 아니면 None (영상에 든 원래 소리로 재생)."""
        lay = resolve.audio_layout(tl, self._bypass if bypass is None else bypass)
        if not tl.end:
            return None
        if not lay:
            return self._fallback_audio(tl, by)      # 소리 클립이 없으면 무음 (영상 속 소리가 새어 나오지 않게)
        parts = []
        for _, t0, n in prep.chunks(tl.end):
            segs = prep.chunk_segs(lay, t0, n)
            path = prep.chunk_path(self._cache, prep.chunk_key(segs, t0, n, sigs))
            if not prep.chunk_ok(path, n):              # 없거나 길이가 틀린 조각은 쓰지 않는다
                return self._fallback_audio(tl, by)
            parts.append((path, n))
        return prep.audio_edl(parts)

    def _fallback_audio(self, tl, by):
        """섞은 소리를 만드는 동안 틀 소리: 원본 소리를 타임라인 자리 그대로, 소리 없는 클립·빈 곳은 무음.
        (영상 속 소리에 맡기면 소리 트랙이 없는 클립을 건너뛰어 뒤 클립 대사가 앞당겨 나온다)"""
        gap = getattr(self, "_gap", None)
        if not gap or not os.path.exists(gap):
            return None
        rows = resolve.fallback_audio(tl, lambda mid: bool(by.get(mid) and by[mid].audio and os.path.exists(by[mid].path)))
        if not rows:
            return None

        def q(p):
            return f"%{len(p.encode('utf-8'))}%{p}"
        lines = ["# mpv EDL v0"]
        for mid, src, dur in rows:
            if mid is None:
                while dur > 0:                          # 무음은 검은 화면 파일(10분)의 소리를 잘라 쓴다
                    n = min(dur, 590 * TPS)
                    lines.append(f"{q(gap)},0,{n / TPS:.6f}")
                    dur -= n
            else:
                lines.append(f"{q(by[mid].path)},{src / TPS:.6f},{dur / TPS:.6f}")
        return "\n".join(lines) + "\n"

    def _queue_prep(self, p, bypass=None):
        """모자란 준비물을 대기열에 넣는다. 재생 위치에 가까운 소리 조각부터. bypass: 처리 전 모습용(비교 화면)."""
        tl, by = p.timeline, p.media_by_id()
        sigs = {m.id: m.sig for m in p.media}
        root = self._cache
        used = {c.media for _, c in tl.clips() if c.media}
        looking = self._queue_cadence(p)
        want = {f"cad:{m.sig}" for m in p.media if m.id in used} | {prep.proxy_path(root, m) for m in p.media if m.id in used}
        for j in self._q.pending():                              # 타임라인에서 지운 영상의 준비는 그만둔다 (되돌리면 다시)
            if j.kind in ("cadence", "proxy") and j.key not in want:
                self._q.cancel(job_id=j.id)
        for m in p.media:
            if m.id not in used or not os.path.exists(m.path):
                continue
            if m.id not in looking and prep.needs_proxy(m) and not os.path.exists(prep.proxy_path(root, m)) and not self._diag.skip_proxy(m):
                conf = prep.needs_conform(m)     # 24fps로 정리하는 사본은 컷 연결 화면과 짝이라 컷 연결 줄에서 먼저
                self._q.add("proxy", lambda ctx, m=m: prep.make_proxy(root, m, ctx), lane="seam" if conf else "heavy",
                            prio=8 if conf else 5,
                            key=prep.proxy_path(root, m), label=os.path.basename(m.path))
            if m.audio and m.sig not in self._waves:
                self._q.add("wave", lambda ctx, m=m: (m.sig, prep.make_wave(root, m)), lane="light", prio=3,
                            key=prep.wave_path(root, m), label=os.path.basename(m.path))
        pos = {c.id: c for _, c in tl.clips()}
        imgs = frozenset(m.id for m in p.media if m.kind == "image")
        for s in tl.seams:
            if s.kind not in ops.TRANSITIONS or resolve.is_image_seam(s, pos, imgs):
                continue
            left, right, z0, _ = resolve.seam_zone(s, pos)
            if any(c and (by.get(c.media) is None or not os.path.exists(by[c.media].path)) for c in (left, right)):
                continue
            k = resolve.seam_key(s, left, right, sigs, (tl.fps, tl.size))
            if not os.path.exists(prep.render_path(root, k)):
                fxk = {c.id: resolve.fx_key(sigs.get(c.media, c.media), c.fx) for c in (left, right) if c and c.kind == "media"}
                if any(v and not os.path.exists(prep.render_path(root, v)) and self._seams.fails.get(v, 0) < 2 for v in fxk.values()):
                    continue                       # 색감·옷 색 화면이 다 되면 그 화면으로 만든다
                fxp = {i: prep.render_path(root, v) for i, v in fxk.items() if v and os.path.exists(prep.render_path(root, v))}
                spec = prep.seam_spec(s, left, right, by, tl.fps, tl.size, lambda c, fxp=fxp: fxp.get(c.id))
                near = 9 if abs(z0 - self.pos) < 30 * TPS else 6
                self._q.add("tr", lambda ctx, k=k, spec=spec: prep.render_seam(root, k, spec, ctx), lane="light",
                            prio=near, key=k, label=ops.TR_NAMES.get(s.kind, ""))
        self._sound.queue(p)
        self._diag.queue(p)
        lay = resolve.audio_layout(tl, self._bypass if bypass is None else bypass)
        if lay:
            src = self._sound_src(by)
            for _, t0, n in prep.chunks(tl.end):
                segs = prep.chunk_segs(lay, t0, n)
                k = prep.chunk_key(segs, t0, n, sigs)
                if not prep.chunk_ok(prep.chunk_path(root, k), n):
                    if any(src(sg) is None for sg in segs):       # 소리 손질 결과가 아직 없으면 그 뒤에 섞는다
                        continue
                    near = 10 if t0 <= self.pos < t0 + n else 8
                    self._q.add("mix", lambda ctx, segs=segs, t0=t0, n=n, k=k: prep.mix_chunk(root, segs, t0, n, by, k, src),
                                lane="light", prio=near, key=k)

    def _sound_src(self, by):
        """섞을 때 쓸 소리 파일: 소리 손질(배경음악 없애기·구간 채우기)이 걸린 조각은 그 결과, 아직 없으면 None."""
        from .sound import spec_of

        def src(seg):
            m = by.get(seg.media)
            if not m:
                return ""
            sp = spec_of(seg.fx)
            if not sp:
                return m.path
            return self._sound.path(m, sp) if self._sound.ready(m, sp) else None
        return src

    def _job_event(self, job, what):
        self._tasks.on_job(job, what)
        if job.kind == "diag":
            self._diag.on_job_end(job, what)
        if what in ("error", "cancel") and job.kind == "seamprep" and job.tag:
            self._seams.sharp_wait.discard(tuple(job.tag.split("-")))        # 기다리는 자리가 막히지 않게
        if what in ("error", "cancel") and str(job.key or "").startswith("aiseam-"):
            self._seams.eye.on_fail(job)
        if what in ("error", "cancel") and str(job.key or "").startswith("gen:"):
            self._gen.on_drop(job.key)
        if job.key in self._after and what in ("done", "error", "cancel"):
            fn = self._after.pop(job.key)
            if what == "done":
                try:
                    fn(job)
                except Exception:      # noqa: BLE001
                    self._log.exception("작업 뒤처리 실패")
            elif what == "error":
                self._notify({"type": "error", "text": f"{job.label}을(를) 하지 못했습니다: {job.error}"})
        if job.kind == "seamstill" and what in ("done", "error", "cancel"):
            try:
                self._seams.on_still(job, what)
            except Exception:      # noqa: BLE001
                self._log.exception("정지 구간 알림 실패")
        if job.kind in ("seam", "seamapply", "seamprep", "seamzone", "fxr", "seamkind", "seamsimple", "seampre"):
            if what == "done":
                try:
                    self._seams.on_done(job)
                except Exception:      # noqa: BLE001
                    self._log.exception("컷 연결 적용 중 문제")
                    self._seams.busy = None          # 다음 컷 연결이 막히지 않게
                    self._seams.note.clear()
            elif what in ("error", "cancel"):
                self._log.warning("컷 연결 작업 %s %s: %s", what, job.kind, job.error)
                if job.kind in ("seamzone", "fxr") and what == "error":
                    self._seams.fails[job.key] = self._seams.fails.get(job.key, 0) + 1
                    self._notify({"type": "error", "text": f"{job.label}을(를) 만들지 못했습니다. 기록 폴더의 editor.log를 봐 주세요."})
                elif job.kind in ("seam", "seamapply", "seamprep", "seamkind", "seamsimple", "seampre"):
                    if what == "error" or job.kind == "seampre":
                        self._seams.on_error(job)
                    elif job.kind == "seamkind":
                        self._seams.kind_wait.discard(str(job.key or "")[len("kind-"):])      # 가벼운 판단만 그만둠: 하던 무거운 일은 그대로
                    else:
                        self._seams.busy = None
                        self._seams.note.clear()
                        self._seams.eye.sent.clear()
                self._schedule_reload(0.3, bg=True)
        if what == "error" and job.kind == "cadence":
            self._cad_fail[job.key] = self._cad_fail.get(job.key, 0) + 1
        if what == "error":
            self._log.warning("준비 작업 실패 %s %s: %s", job.kind, job.label, job.error)
            if job.kind == "proxy":
                self._notify({"type": "error", "text": f"가벼운 사본을 만들지 못했습니다 ({job.label}). 원본으로 재생합니다."})
            elif job.kind in ("tr", "comp", "punch"):
                if job.kind == "punch":
                    self._punch.fails[job.key] = self._punch.fails.get(job.key, 0) + 1
                self._notify({"type": "error", "text": f"{ {'tr': '전환', 'punch': '확대한 화면'}.get(job.kind, '이미지') }을(를) 준비하지 못했습니다 ({job.label}). 기록 폴더의 editor.log를 봐 주세요."})
        if what == "done" and job.kind == "ai":
            pass                                 # 화면 다시 넣기가 필요 없는 일
        elif what == "done":
            if job.kind == "wave":
                sig, data = job.result
                self._waves[sig] = prep.wave_b64(data)
                self._notify({"type": "waves"})
            else:
                if job.kind == "sound":
                    self._notify({"type": "waves"})
                self._schedule_reload(0.6, bg=True)
        if what in ("add", "done", "error", "cancel"):
            self._push_jobs()
            self._tasks.push(force=what != "add" or job.tag == "outfit")
            if job.tag == "outfit" and what in ("done", "error"):
                self._notify({"type": "refresh"})                # 타임라인의 '옷 색' 표시
        elif job.tag == "outfit":
            self._tasks.push(force=what == "start")          # 진행 막대 (0.4초에 한 번)

    def _push_jobs(self):
        pend = self._q.pending()
        proxy = sum(j.kind == "proxy" for j in pend)
        mix = sum(j.kind == "mix" for j in pend)
        tr = sum(j.kind in ("tr", "comp", "punch") for j in pend)
        sm = sum(j.kind in ("seam", "seamapply", "seamprep", "seamzone", "fxr", "colormatch") and j.tag != "outfit" for j in pend)
        of = sum(j.tag == "outfit" for j in pend)
        parts = []
        if of:
            parts.append(f"옷 색 맞추는 중 ({of}개 남음)")
        if sm:
            parts.append(f"컷 연결 처리 중 ({sm}개)")
        if tr:
            parts.append(f"전환·이미지 준비 중 ({tr}개)")
        if proxy:
            parts.append(f"가벼운 사본 만드는 중 ({proxy}개 남음)")
        if mix:
            parts.append("소리 섞는 중")
        note = " · ".join(parts)
        if note != self._job_note:
            self._job_note = note
            self._notify({"type": "jobs", "text": note, "busy": bool(pend)})

    @safe
    def waves(self):
        """소리 파형 (미디어 id → base64, 1초 100칸)."""
        p = self._ed.project
        out = {m.id: self._waves[m.sig] for m in p.media if m.sig in self._waves}
        out.update(self._sound.waves(p.timeline, p.media_by_id()))      # 소리 손질한 결과의 파형
        return {"waves": out}

    # ── 소리 손질 (NO BGM CAT) ─────────────────────────────
    @safe
    def parts_info(self):
        return {"parts": self._sound.parts_view()}

    @safe
    def pick_parts_folder(self, start=""):
        """부품을 둘 폴더 고르기 (고른 곳 안에 NoFrameCat_parts 를 만든다)."""
        from nfsound import parts as partsmod
        got = self._dialogs.pick_folder(start or os.path.dirname(partsmod.default_root())) if self._dialogs else None
        return {"root": partsmod.normalize(got) if got else ""}

    @safe
    def start_parts(self, root):
        if not root:
            raise ValueError("부품을 둘 폴더를 골라 주세요")
        self._sound.start_parts(root)
        return {"parts": self._sound.parts_view()}

    @safe
    def wave_detail(self, clip_id, a, b, n):
        """확대한 파형: 소재 시간 a~b를 n칸으로 (칸마다 가장 낮은·높은 값, -127~127). 소리 손질 결과가 있으면 그 소리로.
        → {"src": 어느 소리인지(열쇠), "mn", "mx": base64}"""
        import base64
        import subprocess
        import numpy as np
        from nfcore.proc import KW
        from .sound import clip_spec
        p = self._ed.project
        hit = p.timeline.find(clip_id)
        if not hit or not hit[1] or not hit[1].media:
            raise ValueError("소리 클립을 찾지 못했습니다")
        c = hit[1]
        m = p.media_by_id().get(c.media)
        if not m or not os.path.exists(m.path):
            raise ValueError("소재 파일이 없습니다")
        sp = clip_spec(c)
        path, src = m.path, c.media
        if sp and self._sound.ready(m, sp):
            from nfsound import clean
            path, src = self._sound.path(m, sp), "s:" + clean.result_key(m.sig, sp)
        n = max(1, min(4000, int(n)))
        a, b = max(0, int(a)), int(b)
        dur = max(1e-3, (b - a) / TPS)
        key = (path, a, b, n)
        cache = self.__dict__.setdefault("_wd_cache", {})
        if key not in cache:
            rate = 48000 if dur <= 20 else 16000 if dur <= 120 else 4000
            ff = mediamod.tools()[0]
            r = subprocess.run([ff, "-v", "error", "-nostdin", "-ss", f"{a / TPS:.6f}", "-t", f"{dur:.6f}", "-i", path,
                                "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"], capture_output=True, **KW)
            x = np.frombuffer(r.stdout[: len(r.stdout) // 4 * 4], np.float32)
            want = int(round(dur * rate))
            if len(x) < want:
                x = np.concatenate([x, np.zeros(want - len(x), np.float32)])
            edges = np.linspace(0, len(x), n + 1).astype(int)
            mn, mx = np.zeros(n, np.float32), np.zeros(n, np.float32)
            for i in range(n):
                seg = x[edges[i]:max(edges[i] + 1, edges[i + 1])]
                if len(seg):
                    mn[i], mx[i] = seg.min(), seg.max()
            q = lambda v: (np.clip(v, -1, 1) * 127).round().astype(np.int8).tobytes()
            if len(cache) > 24:
                cache.clear()
            cache[key] = (base64.b64encode(q(mn)).decode(), base64.b64encode(q(mx)).decode())
        mn, mx = cache[key]
        return {"src": src, "mn": mn, "mx": mx, "a": a, "b": b, "n": n}

    # ── 내보내기 ──────────────────────────────────────────
    def _save_dialog(self, start, name, kind):
        if not self._dialogs or not hasattr(self._dialogs, "save_file"):
            raise ValueError("저장 창을 열 수 없습니다")
        got = self._dialogs.save_file(start, name, kind)
        if not got:
            return None
        ext = {"mp4": ".mp4", "wav": ".wav", "mp3": ".mp3", "mov": ".mov", "mkv": ".mkv", "webm": ".webm", "m4v": ".m4v"}.get(kind, "")
        if ext and not got.lower().endswith(ext):
            got += ext
        return got

    @safe
    def export_start(self, kind, opts):
        """영상(mp4) · 소리만(wav/mp3) 내보내기. opts: {fmt, range: [t0, t1] | None, size: orig | 4k}. 저장 창을 먼저 연다."""
        if self._export.state:
            raise ValueError("이미 내보내는 중입니다")
        if not self._ed.timeline.end:
            raise ValueError("내보낼 클립이 없습니다")
        fmt = "mp4" if kind == "video" else (opts or {}).get("fmt", "wav")
        start = self._settings.get("export_dir") or (os.path.dirname(self._ed.path) if self._ed.path else self._settings.get("last_dir", ""))
        path = self._save_dialog(start, self._ed.project.name or "영상", fmt)
        if not path:
            return {"cancel": True}
        self._settings["export_dir"] = os.path.dirname(path)
        self._save_settings()
        self._export.start(kind, dict(opts or {}, fmt=fmt, path=path))
        return {"path": path}

    @safe
    def save_clip(self, clip_id, scope, fmt):
        """NO BGM CAT 저장: 소리 클립의 손질 결과를 원본 파일 전체(scope=file) 또는 타임라인에 쓴 부분만(clip)으로. fmt: mp3 | wav | video"""
        if self._export.state:
            raise ValueError("이미 내보내는 중입니다")
        p = self._ed.project
        hit = p.timeline.find(clip_id)
        if not hit or not hit[1] or not hit[1].media:
            raise ValueError("소리 클립을 찾지 못했습니다")
        c = hit[1]
        m = p.media_by_id()[c.media]
        name = nbc_name(m, c, scope, fmt)
        kind = fmt if fmt != "video" else os.path.splitext(name)[1].lstrip(".").lower()
        if fmt == "video" and m.kind != "video":
            raise ValueError("영상이 없는 소리 파일입니다. MP3나 WAV로 저장해 주세요")
        path = self._save_dialog(os.path.dirname(m.path), os.path.splitext(name)[0], kind)
        if not path:
            return {"cancel": True}
        self._export.start("clip", {"clip_id": clip_id, "scope": scope, "fmt": fmt, "path": path})
        return {"path": path}

    @safe
    def reveal_path(self, path):
        """내보낸 파일이 있는 폴더를 열고 그 파일을 고른다."""
        if os.name == "nt" and os.path.exists(path):
            import subprocess
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif os.name == "nt":
            os.startfile(os.path.dirname(path))
        return {}

    @safe
    def tasks(self):
        return {"tasks": self._tasks.view()}

    @safe
    def cancel_task(self, tid):
        """진행 카드의 멈추기: 부품 받기 · 배경음악 없애기 · 내보내기 · 옷 색 맞추기."""
        if tid == "parts":
            self._sound.cancel_parts()
        elif tid == "export":
            self._export.cancel()
        elif tid == "bgm":
            self._sound.cancel_bgm()
        elif tid == "outfit":
            self._outfit.stop()
        return {}

    @safe
    def cancel_parts(self):
        self._sound.cancel_parts()
        return {}

    @safe
    def sound_retry(self, clip_id):
        p = self._ed.project
        self._sound.retry(p.timeline, p.media_by_id(), clip_id)
        self._schedule_reload(0)
        return {}

    @safe
    def cache_info(self):
        return {"root": self._cache, "used_mb": prep.usage(self._cache) // 2**20, "limit_gb": prep.LIMIT // 2**30}

    @safe
    def change_cache(self):
        got = self._dialogs.pick_folder(self._cache) if self._dialogs else None
        if not got:
            return {"root": self._cache}
        self._cache = os.path.join(got, "NoFrameCat_cache") if os.path.basename(got) != "NoFrameCat_cache" else got
        self._set_cad_dir()
        self._settings["cache_root"] = self._cache
        self._save_settings()
        self._waves.clear()
        self._last_load = None
        self._schedule_reload(0)
        return {"root": self._cache, "settings": self._public_settings()}

    def _wait_gfx(self, most=1.5):
        """방금 넣거나 고친 그래픽은 첫 그림이 올 때까지 잠깐 기다렸다가 재생한다 (처음 몇 장이 빠져 보이지 않게 — 중간본 63)."""
        if getattr(self._viewer, "ov_report", None) is None:
            return
        t0, f = time.time(), self._ed.timeline.frame
        while time.time() - t0 < most:
            at = [self.pos + i * f for i in (0, 6, 12)]
            need = [(x["gfx"], (t - x["at"]) // x["f"]) for a, b, xs in self._live_next[0] for t in at if a <= t < b for x in xs if "gfx" in x]
            if not self._reload_timer and not self._reloading and all(self._gfx.frame(k, i) for k, i in need):
                here = sum("gfx" in x for a, b, xs in self._live_next[0] if a <= self.pos < b for x in xs)
                if getattr(self._viewer, "ov_n", 0) >= here:      # 재생기가 첫 그림을 얹었는지까지
                    break
            time.sleep(.03)

    @safe
    def play(self, on=None):
        if not self.playing and on is not False:
            self._wait_gfx()
        r = self._viewer.play(on)
        self._cmp_follow(play=r)
        if r:
            self._q.hold("heavy")               # 재생하는 동안은 무거운 준비 작업을 쉬게 한다
        else:
            self._q.release("heavy")
        ov = getattr(self._viewer, "ov_report", None)
        ov = ov() if ov else (0, 0)
        self._log.info("재생 %s → %s (목록 들어감: %s)%s", on, r, getattr(self._viewer, "_loaded", None), f" · 그사이 바로 얹은 장 {ov[0]}, 아직 못 그려 빠진 장 {ov[1]}" if any(ov) else "")
        return {"playing": r}

    @safe
    def seek(self, t):
        self.pos = max(0, min(int(t), self._ed.timeline.end))
        self._viewer.seek(self.pos)
        self._cmp_follow()
        return {}

    @safe
    def step(self, n):
        self._viewer.step(int(n), self.pos)
        return {}

    @safe
    @safe
    def view_zoom(self, zoom, pan_x=0.0, pan_y=0.0):
        """가운데 화면 크기 (맞춤·50%·75%·100%…). zoom: 맞춤 대비 log2 배율."""
        self._vz = (float(zoom), float(pan_x), float(pan_y))
        for v in (self._viewer, self._cmpv):
            z = getattr(v, "set_zoom", None) if v else None
            if z:
                z(*self._vz)
        return {}

    def _frame_src(self, t):
        """그 시간에 재생 화면에 깔린 영상 파일과 그 안의 초 (처리한 조각이 있으면 그것). 없으면 None."""
        p = self._ed.project
        tl, by = p.timeline, p.media_by_id()
        images = frozenset(m.id for m in p.media if m.kind == "image")
        seg = next(((g, f) for g, f in self._base_segs if g.start <= t < g.end and f and os.path.exists(f)), None)
        if seg:
            g, path = seg
            return path, ((g.under[1] if g.under else g.src_in) + t - g.start) / TPS
        base = next((c for a, b, c, _ in resolve._stacks(tl, images) if a <= t < b), None)
        if base is None or base.media not in by or not os.path.exists(by[base.media].path):
            return None
        m = by[base.media]
        px = prep.proxy_path(self._cache, m)
        path = px if prep.needs_proxy(m) and os.path.exists(px) and not self._diag.skip_proxy(m) else m.path
        return path, (base.src_in + t - base.start) / TPS

    @safe
    def frame_image(self, t, width=1280):
        """편집용 정지 화면: 그 시간에 밑에 깔린 영상 한 장 (이미지는 화면에서 따로 그린다). 없으면 검은 화면."""
        t = max(0, min(int(t), max(0, self._ed.timeline.end - self._ed.timeline.frame)))
        src = self._frame_src(t)
        if not src:
            return {"src": "", "t": t}
        path, at = src
        z = next((f(t) for a, b, f in self._zoom_live if a <= t < b), None)
        g = next((g for g, _ in self._base_segs if g.kind == "comp" and g.start <= t < g.end), None)
        if g and g.clip and not (g.under and g.under[2]):              # 이미지 밑의 확대한 클립
            pi = punch.params(next((c for _, c in self._ed.timeline.clips() if c.id == g.clip), None))
            z = punch.zoom_at(pi, g.src_in + t - g.start) if pi else z
        key = (path, round(at * 1000), width, z)
        if key not in self._frames:
            if len(self._frames) > 40:
                self._frames.clear()
            self._frames[key] = mediamod.frame_jpeg(path, at, width, z)
        return {"src": self._frames[key], "t": t}

    # ── 컷 연결 처리 ──────────────────────────────────────
    def _changed_async(self):
        """작업 일꾼이 편집을 바꿨을 때: 재생 목록과 화면을 새로."""
        self._schedule_reload(0)
        self._notify({"type": "refresh"})

    @safe
    def seam_detail(self, left, right, run=False):
        return {"seam": self._seams.detail(left, right, run=bool(run))}

    # ── 컷 체크리스트 창 (따로 뜨는 보통 창) ──────────────────
    def _cl_open(self):
        w = self._clwin
        try:
            return bool(w and w.is_open())
        except Exception:      # noqa: BLE001
            return False

    @safe
    def checklist(self, open=None, focus=None, first=False):
        """컷 체크리스트 창 켜기·끄기. open None: 바꾸기 ('－'로 내려 둔 창이면 다시 앞으로).
        focus: [앞 클립, 뒤 클립] 그 줄을 골라 열기. first: 첫 확인 전 줄을 골라 열기."""
        w = self._clwin
        if w is None:
            raise ValueError("컷 체크리스트 창을 열 수 없습니다")
        was = self._cl_open()
        mini = was and bool(getattr(w, "mini", False))
        want = (not was or mini) if open is None else bool(open)
        if want:
            if w.show():                     # 새로 띄운 창: 다 뜨면 cl_state()로 고친 칸·고를 줄을 받아 간다
                self._cl_wait = {"focus": focus, "first": bool(first)}
        else:
            w.hide()
        self._notify({"type": "cl", "open": want, "focus": focus, "first": bool(first and not was)})
        return {"open": want}

    def _cl_closed(self):
        """컷 체크리스트 창이 닫혔을 때 (✕ — 창은 아주 닫힌다. 고친 칸은 _cl_edits에 남아 다시 열면 채운다)."""
        self._notify({"type": "cl", "open": False})

    @safe
    def cl_state(self):
        """새로 뜬 컷 체크리스트 창이 처음 한 번: 남겨 둔 고친 칸과, 열면서 고를 줄."""
        wait, self._cl_wait = self._cl_wait, {}
        return {"edits": self._cl_edits, "focus": wait.get("focus"), "first": bool(wait.get("first"))}

    @safe
    def cl_save(self, edits):
        """컷 체크리스트 창에서 고친 칸 (아직 '이대로 작업' 전) — 창을 닫았다 열어도 남게."""
        self._cl_edits = dict(edits) if isinstance(edits, dict) else {}
        return {}

    @safe
    def cl_goto(self, at, label=""):
        """체크리스트에서 줄을 누름 → 편집 창이 그 컷 연결 1.5초 앞으로."""
        t = max(0, int(at) - int(1.5 * TPS))
        self._notify({"type": "goto", "t": t, "text": label})
        return {"t": t}

    @safe
    def cl_applied(self, text="", close=False):
        """체크리스트에서 '이대로 작업'을 한 뒤 편집 창을 새로 그리게. close: 체크리스트 창을 닫는다
        (창 자신이 부른 일이 먼저 돌아가도록 잠깐 뒤에 — 닫히는 창으로 답을 보내다 기다리지 않게)."""
        self._notify({"type": "refresh"})
        if text:
            self._notify({"type": "status", "text": text})
        if close and self._cl_open():
            def shut():
                if self._cl_open():
                    self._clwin.hide()
                    self._notify({"type": "cl", "open": False})
            t = threading.Timer(0.3, shut)
            t.daemon = True
            t.start()
        return {}

    def seam_table(self, all=False):
        """작업 전 컷 체크리스트 (컷 연결 처리가 아직 없는 자리들). all: 이미 작업한 자리도 (컷 체크리스트 다시 열기)."""
        return self._seams.table(bool(all))

    def seam_confirm(self, rows):
        """컷 체크리스트에서 고른 대로 작업한다. rows: [{left, right, kind: cont|shot|trans, color: bool, still: {a: cut|keep, b: ..}}]"""
        if not isinstance(rows, list):
            return {"error": "알 수 없는 요청입니다"}
        r = self._seams.confirm(rows)
        return self._changed(r)

    @safe
    def seam_choose(self, left, right, method, pick=None, opts=None, vi=None):
        self._seams.eye.drop((left, right))
        r = self._seams.choose(left, right, method, pick, opts, vi)
        return self._changed(r)

    @safe
    def seam_picks(self, left, right):
        """애매한 자리의 후보들 (보고 고르기 창)."""
        return {"picks": self._seams.picks(left, right)}

    @safe
    def seam_clip(self, left, right, vi):
        """후보 하나를 이어 본 짧은 영상."""
        return self._seams.pick_clip(left, right, int(vi))

    @safe
    def seam_pick(self, left, right, vi=None):
        """후보를 보고 고름 (vi 없음: 지금 그대로)."""
        self._seams.eye.drop((left, right))
        r = self._seams.pick(left, right, None if vi is None else int(vi))
        return self._changed(r)

    @safe
    def seam_reanalyze(self, left, right):
        self._seams.eye.drop((left, right))
        r = self._seams.reanalyze(left, right)
        return self._changed(r)

    @safe
    def seam_more(self, left, right):
        self._seams.eye.drop((left, right))
        r = self._seams.more(left, right)
        return self._changed(r)

    @safe
    def seam_label(self, left, right, answer):
        """지금 컷 연결 느낌 기록: answer = good(자연스러움) · bad(어색함)."""
        return {"ok": True, **self._seams.label(left, right, answer)}

    @safe
    def seam_still(self, left, right, side, act):
        """정지 구간: act = cut(줄이기) · force(소리가 있어도) · keep(그대로 두기) · undo(되돌리기)."""
        self._seams.eye.drop((left, right))
        r = self._seams.still_act(left, right, side, act)
        return self._changed(r)

    @safe
    def seam_ai(self, left, right):
        """컷 연결 패널의 'AI로 검사' — 지금 화면만 보고 알려 준다 (바꾸지 않음)."""
        self._seams.eye.look(left, right)
        return {}

    @safe
    def set_bypass(self, on):
        """처리 전 비교: 켜면 컷 연결 처리·색감 맞춤 없이 틀고 보여 준다."""
        self._bypass = bool(on)
        self._frames.clear()
        return self._changed()

    @safe
    def color_match(self, clip_id, ref_id, strength=1.0):
        """색감만 맞추기: clip_id 클립의 색감을 ref_id 클립에 맞춘다 (뒤에서 계산한 뒤 적용, 되돌리기 한 번)."""
        from . import seamwork as sw
        from .seams import _Cancel
        if not sw.ready():
            raise ValueError("색감 맞춤 엔진을 찾지 못했습니다 (NO FRAME CAT 설치를 확인해 주세요)")
        p = self._ed.project
        tl, by = p.timeline, p.media_by_id()
        (_, c), (_, r) = tl.find(clip_id), tl.find(ref_id)
        from nfcore import ops as _ops
        if any(x.id == _ops.SEAM_GRADE and x.on for x in c.fx):
            s = next((x for x in tl.seams if x.right == c.id and x.kind == "nfc"), None)
            if s and (s.pre or s.post):
                raise ValueError("이어짐 컷 연결에서 색을 맞춘 클립입니다 (컷 연결 처리 화면과 이어져 있어 따로 바꿀 수 없음). "
                                 "컷 체크리스트에서 그 컷 연결의 색 맞춤을 끄고 다시 해 주세요")
        tp, rp = by[c.media].path, by[r.media].path
        cr, rr = [c.src_in, c.src_in + c.dur], [r.src_in, r.src_in + r.dur]
        rname = os.path.basename(rp)
        root = self._cache

        keep = [x for x in c.fx if x.id not in (_ops.USER_MATCH, _ops.SEAM_MATCH, _ops.SEAM_GRADE)]

        def run(ctx):
            rfx, tfx = self._seams._a_fx(r), self._seams._chain(c, keep)       # (옷 색을 처음 훑을 수 있어 뒤에서)
            # 기준 클립은 걸린 효과까지 입힌 모습, 맞출 클립은 남는 효과(크기·위치 고정 등)만 입힌 모습으로 견준다
            cm = sw.color_match(rp, rr, tp, cr, _Cancel(ctx), ref_fx=rfx, tgt_fx=tfx)
            return {"ck": sw.save_obj(root, cm, "c"), "info": cm.info}

        def done(job):
            res = job.result
            with self._lock:
                try:
                    _, cc = self._ed.timeline.find(clip_id)
                except KeyError:
                    return
                from nfcore import ops as _ops
                drop = [x.id for x in cc.fx if x.id in (_ops.SEAM_GRADE, _ops.SEAM_MATCH)]
                self._ed.do("set_user_match", clip_id=clip_id, drop=drop,
                            fx=Fx("color_match", _ops.USER_MATCH, p={"ck": res["ck"], "strength": float(strength), "sharp": 1.0,
                                                                    "ref": rname, "info": sw._clean(res["info"]),
                                                                    "src": {"ref": r.media, "rr": rr, "tr": cr}}))
            i = res["info"]
            self._log.info("색감만 맞추기 %s ← 기준 %s: %s%s", os.path.basename(tp), rname, sw._clean(i),
                           f" (컷 연결 색 맞춤 {len(drop)}개를 대신함)" if drop else "")
            de = f" · 색 차이 {i.get('de_before')} → {i.get('de_after')}" if i.get("de_before") is not None else ""
            shp = i.get("sharp") or {}
            r = 1 + (shp.get("gain") or 0)
            who = "얼굴" if shp.get("by") == "얼굴" else "인물"
            sh = (f" · 선명도 맞춤: {who}이 기준 컷보다 {'조금 더' if r < 1.3 else '꽤' if r < 1.8 else '많이'} 흐려 또렷하게 (약 {r:.1f}배)"
                  if r - 1 > 0.05 else " · 선명도는 차이가 거의 없어 그대로")
            self._notify({"type": "toast", "text": f"색감 맞춤 — 기준: {rname} ({i.get('method', '')}){de}{sh}  (Ctrl+Z로 되돌리기)"})
            self._changed_async()
        self._after[f"cm-{clip_id}"] = done
        self._q.add("colormatch", run, lane="seam", prio=9, key=f"cm-{clip_id}", label="색감 맞추기")
        self._push_jobs()
        return {"pending": True}

    # ── 옷 색만 맞추기 ─────────────────────────────────────
    @safe
    def outfit_open(self, clip_ids):
        return self._outfit.open(list(clip_ids or ()))

    @safe
    def outfit_close(self):
        self._outfit.close()
        return {}

    @safe
    def outfit_ref_clip(self, clip_id, pos):
        return self._outfit.ref_clip(clip_id, pos)

    @safe
    def outfit_ref_file(self):
        """기준으로 쓸 이미지 파일 고르기."""
        got = self._dialogs.open_image(self._settings.get("last_dir") or "") if self._dialogs else None
        return self._outfit.ref_file(got) if got else {"cancel": True}

    @safe
    def outfit_pick_ref(self, x, y):
        return self._outfit.pick_ref(float(x), float(y))

    @safe
    def outfit_ref_fix(self, tool, x=0, y=0):
        """기준 화면에서 배낭 등을 빼기·되돌리기·자동 빼기 켬끔."""
        return self._outfit.ref_fix(tool, float(x or 0), float(y or 0))

    @safe
    def outfit_target(self, clip_id, pos):
        return self._outfit.target(clip_id, pos)

    @safe
    def outfit_pick_src(self, clip_id, pos, x, y):
        return self._outfit.pick_src(clip_id, pos, float(x), float(y))

    @safe
    def outfit_still(self, clip_id, pos):
        return self._outfit.still(clip_id, pos)

    @safe
    def outfit_four(self, clip_id, pos):
        return self._outfit.four(clip_id, pos)

    @safe
    def outfit_vals(self, vals, clip_id=None):
        return self._outfit.set_vals(vals, clip_id)

    @safe
    def outfit_fix(self, clip_id, pos, tool, x=0, y=0, x1=0, y1=0):
        return self._outfit.fix(clip_id, pos, tool, float(x or 0), float(y or 0), float(x1 or 0), float(y1 or 0))

    @safe
    def outfit_follow(self, clip_id):
        """네모를 친 배낭을 영상 내내 따라간다."""
        return self._outfit.follow(clip_id)

    @safe
    def outfit_ai_pick(self, clip_id, pos):
        return self._outfit.ai_pick(clip_id, pos)

    @safe
    def outfit_ai_check(self, clip_id, pos, many=False):
        return self._outfit.ai_check(clip_id, pos, bool(many))

    @safe
    def outfit_ai_tune(self, clip_id, pos):
        return self._outfit.ai_tune(clip_id, pos)

    # ── 생성 결함 찾기 (중간본 50) ─────────────────────────
    @safe
    def gen_info(self, clip_ids=()):
        """누르기 전에: 컷 수와 예상 비용."""
        return self._gen.info(clip_ids)

    @safe
    def gen_start(self, clip_ids=None, again=False):
        """clip_ids 없으면 전체 컷."""
        return {"n": self._gen.start(clip_ids or None, bool(again)), "gen": self._gen.view()}

    @safe
    def gen_stop(self):
        self._gen.stop()
        return {"gen": self._gen.view()}

    @safe
    def gen_picture(self, rid):
        return {"src": self._gen.picture(rid)}

    @safe
    def gen_skip(self, rid=None):
        """무시 (rid 없으면 무시한 것을 모두 다시 보이기)."""
        self._gen.skip(rid) if rid else self._gen.unskip()
        return {"gen": self._gen.view()}

    @safe
    def gen_cover(self, rid):
        return self._changed({"z": self._gen.cover(rid)})

    # ── 연결 컷 생성 (중간본 53, 54) ──────────────────────────
    @safe
    def order_open(self, kind, ids):
        """kind: redo(컷 하나 다시 만들기) | link(맞닿은 두 컷 사이 연결 영상)."""
        return {"order": self._order.open(kind, ids)}

    @safe
    def order_close(self):
        self._order.close()
        return {}

    @safe
    def order_set(self, vals):
        return {"order": self._order.set(vals)}

    @safe
    def order_seek(self):
        """원래 프롬프트와 레퍼런스를 Higgsfield 생성 기록에서 찾기 (중간본 60-1). 끝나면 seek 알림."""
        self._order.seek(True)
        return {"order": self._order.view()}

    @safe
    def order_dig(self):
        """오래된 기록까지 찾기: 공식 연결에 로그인하고 이어서 찾는다 (중간본 60-3)."""
        self._order.dig()
        return {"order": self._order.view()}

    @safe
    def order_renew(self):
        """60-1까지 쓴 컷: 원래 레퍼런스를 불러와 새로 쓰기 (중간본 60-3)."""
        return {"order": self._order.renew()}

    @safe
    def hist_out(self):
        """오래된 기록 보기의 로그아웃."""
        self._order.link.logout()
        return {"hist": self._order.link.on()}

    @safe
    def order_halt(self):
        self._order.halt()
        return {"order": self._order.view()}

    @safe
    def order_same(self):
        """원래 프롬프트 그대로 다시 뽑기 (중간본 60-2)."""
        return {"order": self._order.same()}

    @safe
    def order_ref(self, key, on):
        """레퍼런스 빼기 · 다시 넣기."""
        return {"order": self._order.toggle(key, bool(on))}

    @safe
    def order_swap(self, key, path=None):
        """레퍼런스 파일 바꾸기 (빈 자리면 넣기)."""
        if path is None:
            path = self._pick_refs(self._order.kind_of(key), False)
            if not path:
                return {"cancel": True}
            path = path[0]
        return {"order": self._order.replace(key, path)}

    def _pick_refs(self, kind, many):
        r = self._dialogs.open_ref(self._settings.get("ref_dir") or self._settings.get("last_dir", ""), kind, many) if self._dialogs else None
        if r:
            self._settings["ref_dir"] = os.path.dirname(r[0])
            self._save_settings()
        return r

    @safe
    def order_files(self, paths, key=None):
        """끌어다 놓은 파일들: 칸 위에 놓으면 그 칸을 바꾸고, 아니면 새로 더한다 (무엇인지는 칸에서 고른다)."""
        if key and len(paths) == 1:
            return {"order": self._order.replace(key, paths[0])}
        return self._attach_all(None, paths)

    def _attach_all(self, typ, paths):
        bad, n = [], 0
        for p in paths:
            kind = next((k for k, v in EXTS.items() if os.path.splitext(p)[1].lower() in v), "")
            try:
                self._order.attach(typ or {"image": "free", "video": "motion", "audio": "voice"}.get(kind, "free"), p)
                n += 1
            except ValueError as e:
                bad.append(f"{os.path.basename(p)}: {e}")
        if bad and not n:
            raise ValueError(bad[0])
        return {"order": self._order.view(), "n": n, "bad": bad}

    @safe
    def order_picture(self, iid):
        return {"src": self._order.picture(iid)}

    @safe
    def order_attach(self, typ, path=None):
        """첨부 더하기. typ: regen.ADD의 종류."""
        from . import regen
        if path is None:
            path = self._pick_refs(regen.ADD[typ][1], True)
            if not path:
                return {"cancel": True}
        return self._attach_all(typ, path if isinstance(path, list) else [path])

    @safe
    def order_base(self):
        return {"order": self._order.base()}

    @safe
    def order_look(self):
        """창이 열린 뒤 따로 재는 것: 두 컷이 이미 이어져 있는지."""
        return {"order": self._order.look_joined()}

    @safe
    def order_scan(self):
        """만들기 전에 AI가 시작 화면과 끝 화면을 견준다."""
        r = self._order.scan()
        return {"order": r, "usd": r.pop("usd", 0)}

    @safe
    def order_ai(self):
        r = self._order.ai()
        return {"order": r, "usd": r.pop("usd", 0)}

    @safe
    def order_answer(self):
        """질문에 적은 답을 넣어 지금 글을 고쳐 쓴다."""
        r = self._order.answer()
        return {"order": r, "usd": r.pop("usd", 0), "lines": r.pop("lines", 0)}

    @safe
    def order_soften(self):
        """내용 때문에 거부된 글에서 직접적인 표현만 중립적인 말로 (중간본 59-1)."""
        r = self._order.soften()
        return {"order": r, "usd": r.pop("usd", 0), "lines": r.pop("lines", 0)}

    @safe
    def order_back(self):
        return {"order": self._order.back()}

    @safe
    def order_draft(self, i):
        return {"order": self._order.draft(i)}

    @safe
    def order_refit(self):
        return {"order": self._order.refit()}

    @safe
    def order_copy(self, form="web"):
        return {"text": self._order.copy(form)}

    @safe
    def order_make(self):
        return self._order.make() | {"order": self._order.view()}

    @safe
    def order_new(self, path=None):
        """웹에서 만들어 내려받은 영상 고르기 (여러 개 가능) → 목록에 넣고 앞뒤 컷과 맞는지."""
        if path is None:
            got = self._dialogs.open_files(self._settings.get("last_dir", ""), True) if self._dialogs else None
            if not got:
                return {"cancel": True}
            path = got
        return {"order": self._order.add_new([path] if isinstance(path, str) else sorted(path, key=_natural))}

    @safe
    def order_view(self):
        return {"order": self._order.view()}

    # ── 만든 영상들 (중간본 55) ──
    @safe
    def take_look(self, tid):
        return {"order": self._order.look(tid)}

    @safe
    def take_pick(self, tid):
        return {"order": self._order.pick(tid)}

    @safe
    def take_play(self, tid):
        return self._order.play(tid)

    @safe
    def take_drop(self, tid):
        self._takes.drop(tid)
        self._order.unpick(tid)
        return {"order": self._order.view()}

    @safe
    def take_why(self, tid, why, note="", drop=False):
        """마음에 안 드는 이유만 남기기, 남기고 빼기 (중간본 60)."""
        self._order.blame(tid, why, note)
        if drop:
            self._takes.drop(tid)
            self._order.unpick(tid)
        return {"order": self._order.view()}

    @safe
    def take_mend(self, tid, why, note="", force=False):
        """이유 + 만든 영상 + 프롬프트를 견주어 지켜지지 않은 문장만 고친다."""
        r = self._order.mend(tid, why, note, bool(force))
        return {"order": r, "usd": r.pop("usd"), "found": r.pop("found"), "lines": r.pop("lines")}

    @safe
    def take_again(self, tid):
        self._takes.again(tid)
        return {"order": self._order.view()}

    @safe
    def hf_state(self, fresh=True):
        return {"hf": dict(self._takes.state(bool(fresh)), hist=self._order.link.on())}

    @safe
    def hf_login(self):
        self._takes.login()
        return {"hf": dict(self._takes.conn or {}, logging=True)}

    @safe
    def hf_space(self, wid):
        return {"hf": self._takes.space(wid)}

    def _hf(self, fn):
        from . import hfcli
        try:
            return dict(fn(), ok=True)
        except hfcli.HfError as e:
            return {"ok": False, "error": str(e), "code": e.code}

    @safe
    def hf_quote(self):
        """생성 비용 알아보기 (첨부를 올리지만 크레딧은 들지 않는다)."""
        return self._hf(lambda: {"quote": self._takes.ask()})

    @safe
    def hf_quote_final(self, tid, res="1080p"):
        return self._hf(lambda: {"quote": self._takes.ask_final(tid, res)})

    @safe
    def hf_start(self, count, total):
        """확인 버튼: 여기서부터 크레딧이 든다."""
        return self._hf(lambda: self._takes.start(count, total) | {"order": self._order.view()})

    @safe
    def order_done(self):
        """완료: 새 영상을 타임라인 제자리에 · 폴더는 휴지통 · 프롬프트는 내 PC에."""
        r = self._order.done()
        m = r.pop("fresh")
        if m:
            self.media_rev += 1
            threading.Thread(target=self._make_thumbs, args=([m],), daemon=True).start()
            self._tell_conform([m] if m.conform else [])
        return self._changed(r)

    # ── 프롬프트 사전 (중간본 59) ──
    @safe
    def dict_view(self):
        return {"dict": self._dict.view()}

    @safe
    def dict_set(self, on=None, src=None):
        return {"dict": self._dict.set(on, src)}

    @safe
    def dict_folder(self):
        """txt 사전 폴더 고르기 (만드는 사람의 프로그램에서만)."""
        if not dictdesk.OWNER:
            raise ValueError("이 프로그램에서는 사전 팩만 쓸 수 있습니다")
        p = self._dialogs.pick_folder(self._dict.cfg()["folder"] or self._settings.get("last_dir", "")) if self._dialogs else None
        return {"dict": self._dict.set(folder=p)} if p else {"cancel": True}

    @safe
    def dict_install(self, path=None):
        """사전 팩 넣기 (파일을 고르거나, 창에 끌어다 놓거나)."""
        if path is None:
            path = self._dialogs.open_pack(self._settings.get("last_dir", "")) if self._dialogs else None
            if not path:
                return {"cancel": True}
        r = self._dict.install(path)
        return {"dict": self._dict.view(), **r}

    @safe
    def lesson_add(self, word, what, how="", src="", good=False):
        """내 교훈 한 줄 (중간본 59-2). 사전 원본이 아니라 NFC_교훈.txt에만 더한다."""
        self._dict.lessons.add(word, what, how, src, bool(good))
        self._log.info("교훈 더함")
        return {"dict": self._dict.view()}

    @safe
    def lesson_cand(self, did, ok, word=None, what=None, how=None):
        """교훈 후보: 더하기(고쳐서도) 또는 버리기 (중간본 60)."""
        self._dict.drafts.take(did, word, what, how) if ok else self._dict.drafts.drop(did)
        return {"dict": self._dict.view()}

    @safe
    def lesson_all(self, ok):
        """보이는 후보를 모두 더하거나 버리기."""
        n = 0
        for r in self._dict.drafts.cands():
            try:
                self._dict.drafts.take(r["id"]) if ok else self._dict.drafts.drop(r["id"])
                n += 1
            except ValueError as e:
                self._log.info("교훈 후보를 건너뜀: %s", e)
        return {"dict": self._dict.view(), "n": n}

    @safe
    def lesson_bring(self):
        """정리해 두신 교훈_모음.txt를 후보로 (원본은 읽기만)."""
        n, skip = self._dict.bring()
        return {"dict": self._dict.view(), "n": n, "skip": skip}

    @safe
    def lesson_drop(self, key):
        self._dict.lessons.drop(key)
        return {"dict": self._dict.view()}

    @safe
    def dict_make(self, version, scope):
        path = self._save_dialog(self._settings.get("export_dir") or self._settings.get("last_dir", ""), "NFC_사전_" + re.sub(r'[\\/:*?"<>|\s]+', "_", str(version))[:40], "nfcdict")
        if not path:
            return {"cancel": True}
        if not path.lower().endswith(".nfcdict"):
            path += ".nfcdict"
        return {**self._dict.make(path, version, scope), "path": path, "dict": self._dict.view()}

    # ── 기록 관리 (중간본 58) ──
    @safe
    def notes_view(self):
        return {"notes": self._records.view()}

    @safe
    def notes_set(self, what, on):
        return {"notes": self._records.set(what, on)}

    @safe
    def notes_list(self, what):
        return {"rows": self._records.list(what)}

    @safe
    def notes_clips(self, key):
        return {"clips": self._records.clips(key)}

    @safe
    def notes_delete(self, what, key=None):
        return {"notes": self._records.delete(what, key)}

    @safe
    def notes_text(self, what):
        return self._records.pack(what)

    @safe
    def notes_save(self, what):
        """보여 준 글 그대로 파일 하나로."""
        name, ext = {"seam": ("NFC 이음새 기록", "txt"), "prompt": ("성공한 프롬프트", "txt")}[what]
        path = self._save_dialog(self._settings.get("export_dir") or self._settings.get("last_dir", ""), name, ext)
        if not path:
            return {"cancel": True}
        if not path.lower().endswith("." + ext):
            path += "." + ext
        return {"n": self._records.save(what, path), "path": path}

    @safe
    def open_link(self, dest):
        """정해 둔 주소만 브라우저로 연다."""
        from nfcore import bridge
        url = {"node": "https://nodejs.org/ko/download", "higgsfield": "https://higgsfield.ai/"}.get(dest) or (bridge.DESTS.get(dest) or {}).get("url")
        if url:
            import webbrowser
            webbrowser.open(url)
        return {}

    # ── 펀치 인 (중간본 48) ───────────────────────────────
    @safe
    def sound_join(self, left, right):
        """두 영상 사이의 소리가 어디서 바뀌는지와 옮길 수 있는 길이."""
        tl = self._ed.timeline
        room = ops.sound_room(tl, left, right, self._ed.media_dur())
        return {"off": ops.sound_offset(tl, left, right), "room": room and list(room)}

    @safe
    def levels(self, clip_ids=(), ref=None, kinds=None):
        """컷마다 다른 음량 고르게: 지금 크기와 제안."""
        return {"rows": self._levels.look(clip_ids or (), ref, kinds)}

    @safe
    def trim_frames(self, clip_id, first, n=1, width=200):
        """트림 화면: 그 클립 소재의 프레임들 {번호: 화면}."""
        return {"frames": self._trim.frames(clip_id, first, n, width)}

    @safe
    def punch_add(self, clip_ids, mode="hold", z=1.2, at="here"):
        return self._changed({"n": self._punch.add(clip_ids, mode, float(z), at)})

    @safe
    def punch_cut(self, clip_id, t, z=1.2):
        self._punch.cut(clip_id, int(t), float(z))
        return self._changed()

    @safe
    def punch_set(self, clip_id, vals, n=0):
        """오른쪽 칸에서 바꾼 값 (놓았을 때). 끄는 동안 보던 값은 거둔다."""
        with self._lock:
            self._punch.settle(n)
            self._ed.do("set_punch", clip_id=clip_id, **vals)
        return self._changed()

    @safe
    def punch_try(self, clip_id, vals, n):
        self._punch.attempt(clip_id, vals, int(n))
        return {}

    @safe
    def punch_still(self, clip_id, t=None):
        return self._punch.picture(clip_id, t)

    @safe
    def punch_face(self, clip_id, t=None):
        return {"face": self._punch.face(clip_id, t)}

    @safe
    def outfit_apply(self, skip_ids=()):
        n = self._outfit.apply(skip_ids or ())
        return self._changed({"n": n})

    @safe
    def outfit_set(self, clip_id, vals):
        """오른쪽 칸의 막대 (이미 적용한 클립). vals: {"keep"|"bright"|"mult"|"tone": 값}."""
        from .outfitdesk import LIMIT
        _, c = self._ed.timeline.find(clip_id)
        x = next((x for x in c.fx if x.id == ops.OUTFIT), None)
        if not x:
            raise ValueError("옷 색을 맞춘 클립이 아닙니다")
        ok = LIMIT if x.p.get("v") else ("mult",)              # 중간본 43에서 적용한 것은 진하기만
        v = {k: round(float(min(LIMIT[k][1], max(LIMIT[k][0], n))), 3) for k, n in (vals or {}).items() if k in ok}
        q = dict(x.p, **v)
        if not q.get("bags"):
            q.pop("bag", None)
        if not q.get("tone"):
            q.pop("tone", None)                                # 안 쓴 값은 적지 않는다 (전에 만든 화면을 그대로 쓰게)
        self._outfit.set({clip_id: q}, label="옷 색 조절")
        return self._changed()

    @safe
    def outfit_clear(self, clip_ids):
        """옷 색 맞춤 지우기."""
        ids = [c.id for _, c in self._ed.timeline.clips() if c.id in set(clip_ids) and any(x.id == ops.OUTFIT for x in c.fx)]
        with self._lock:
            self._ed.do("set_outfit", label="옷 색 맞춤 지우기", sets={i: None for i in ids})
        return self._changed({"n": len(ids)})

    @safe
    def save_clip_frame(self, clip_id):
        """클립에 보이는 마지막 프레임을 원본 크기 PNG로 (원본 영상 옆에 저장)."""
        _, c = self._ed.timeline.find(clip_id)
        m = self._ed.project.media_by_id()[c.media]
        return {"path": mediamod.save_frame(m.path, (c.src_in + c.dur - self._ed.timeline.frame) / TPS,
                                            m.dur <= c.src_in + c.dur)}

    @safe
    def save_clip_tail(self, clip_id, seconds=2.0):
        """클립에 보이는 끝 seconds초를 영상으로 (소리 포함, 원본 영상 옆에 저장)."""
        _, c = self._ed.timeline.find(clip_id)
        m = self._ed.project.media_by_id()[c.media]
        end = (c.src_in + c.dur) / TPS
        return {"path": mediamod.save_tail(m.path, max(0.0, end - float(seconds)), min(float(seconds), end))}

    def ui_log(self, text):
        """화면에서 일어난 일을 기록에 남긴다 (문제를 찾을 때)."""
        self._log.info("화면: %s", str(text)[:300])
        return {}

    @safe
    def image_data(self, media_id):
        """이미지 미리보기 (투명한 곳 그대로, 긴 쪽 1600까지)."""
        m = self._ed.project.media_by_id()[media_id]
        if m.id not in self._imgs:
            self._imgs[m.id] = mediamod.image_preview(m.path, os.path.join(self._cache, "thumb"), m.sig)
        return {"src": self._imgs[m.id]}

    def _cmp_follow(self, play=None):
        """비교 화면을 원본 화면에 맞춰 같이 움직인다 (같은 장면, 당겨 붙인 만큼 맞춰서)."""
        v = self._cmpv
        if not v or not self._cmp_last:
            return
        try:
            if play is False or (play is None and not self.playing):
                v.play(False)
            v.seek(self._cmp_time(self.pos))
            if play:
                v.play(True)
        except Exception:      # noqa: BLE001
            self._log.exception("비교 화면 따라가기 실패")

    # ── 진단 ──────────────────────────────────────────────
    @safe
    def diag_list(self):
        return {"rows": self._diag.rows(), **self._diag.view(), "settings": self._diag.settings()}

    @safe
    def diag_answer(self, checks, heavy=None, ask=True):
        """불러오기 질문의 답 (진단할 것 · 큰 영상 편집 방식 · 다음부터 묻지 않기)."""
        self._diag.answer(checks, heavy, ask)
        self._schedule_reload(0)
        return self._changed()

    @safe
    def diag_apply(self, fid, fix_id):
        f = self._diag.find(fid)
        if not f:
            raise ValueError("이미 처리했거나 지금 타임라인에 없는 항목입니다")
        with self._lock:
            dg.apply(self._ed, f, fix_id)
        label = next(x.label for x in f.fixes if x.id == fix_id)
        return self._changed({"did": f"제안 적용: {label}"})

    @safe
    def diag_ignore(self, fid):
        f = self._diag.find(fid)
        if not f:
            raise ValueError("이미 처리했거나 지금 타임라인에 없는 항목입니다")
        with self._lock:
            dg.ignore(self._ed, f)
        return self._changed({"did": "제안 무시 (다시 진단해도 나오지 않습니다)"})

    @safe
    def diag_compare(self, fid=None, fix_id=None):
        """비교 화면에 이 고침 하나만 적용한 모습을 띄운다. fid 없으면 끈다."""
        if not fid:
            self._cmp = None
            self._cmp_ear = "main"
            self._cmp_ears()
            self._cmp_unload_if_idle()
        else:
            f = self._diag.find(fid)
            fix = next((x for x in (f.fixes if f else ()) if x.id == fix_id), None)
            if not fix:
                raise ValueError("비교할 제안이 없습니다")
            self._cmp = {"mode": "diag", "id": fid, "fix": fix_id, "label": fix.label, "title": f.title}
            if not self._settings.get("compare"):
                self._settings["compare"] = True
                self._save_settings()
            if not self._cmp_viewer():
                self._notify({"type": "status", "text": "비교 화면은 재생 엔진이 준비된 뒤에 열립니다"})
        self._cmp_last = None
        self._schedule_reload(0)
        return {"view": self._view(), "settings": self._public_settings()}

    @safe
    def cmp_ear(self, side):
        """어느 쪽 소리를 들을지: main(원본) | cmp(수정 예시)."""
        self._cmp_ear = "cmp" if side == "cmp" else "main"
        self._cmp_ears()
        return {"view": self._view()}

    @safe
    def cmp_mode(self, mode=None, ref=None):
        """비교 화면 보기: None(끔) · ba(처리 전과 같이 재생) · ref(기준 한 장: prev·next·match:<클립>·저장한 기준 id)."""
        if mode == "ba":
            self._cmp = {"mode": "ba", "label": BA_LABEL}
        elif mode == "ref":
            self._cmp = {"mode": "ref", "ref": ref or "prev"}
        elif mode is None:
            self._cmp = None
        else:
            raise ValueError("알 수 없는 비교 방식입니다")
        if not self._cmp or self._cmp["mode"] == "ref":
            self._cmp_ear = "main"
        self._cmp_ears()
        if self._cmp and not self._settings.get("compare"):
            self._settings["compare"] = True
            self._save_settings()
        if self._cmp and self._cmp["mode"] == "ba" and not self._cmp_viewer():
            self._notify({"type": "status", "text": "비교 화면은 재생 엔진이 준비된 뒤에 열립니다"})
        self._cmp_unload_if_idle()
        self._cmp_last = None
        self._schedule_reload(0)
        return {"view": self._view(), "settings": self._public_settings()}

    @safe
    def cmp_ref_image(self, ref, t):
        """기준 한 장 (재생 위치 t 기준): {src, label, clip, t}."""
        return self._refs.image(ref, int(t))

    @safe
    def cmp_refs(self):
        return {"refs": self._refs.list()}

    @safe
    def cmp_ref_save(self, t):
        """지금 화면을 기준으로 저장 (그 순간 모습 그대로, 30장까지 — 넘으면 오래된 것부터 지움)."""
        r = self._refs.save(int(t))
        self._cmp = {"mode": "ref", "ref": r["id"]}
        if not self._settings.get("compare"):
            self._settings["compare"] = True
            self._save_settings()
        return {"view": self._view(), "settings": self._public_settings(), "refs": self._refs.list(), "saved": r}

    @safe
    def cmp_ref_delete(self, rid):
        self._refs.delete(rid)
        if self._cmp and self._cmp.get("ref") == rid:
            self._cmp = {"mode": "ref", "ref": "prev"}
        return {"view": self._view(), "refs": self._refs.list()}

    def layout(self, rect, dpr=1.0, rect2=None):
        host = getattr(self._viewer, "host", None)
        if host and self._cmpv is not None:
            r2 = dict(rect2 or {"x": 0, "y": 0, "w": 0, "h": 0})
            r2["show"] = bool(r2.get("show")) and bool(self._cmp) and self._cmp.get("mode") != "ref"
            host.dpr = dpr or 1.0
            host.place(self._cmpv.name, r2)
        key = (round(rect.get("w", 0)), round(rect.get("h", 0)), bool(rect.get("show")), dpr)
        if key != self._layout_seen:
            self._layout_seen = key
            self._log.info("재생 칸 배치 %s dpr=%s 엔진=%s", {k: round(v) if isinstance(v, float) else v for k, v in rect.items()},
                           dpr, type(self._viewer).__name__)
        if host:
            host.dpr = dpr or 1.0
            host.place(self._viewer.name, rect)
        return {}

    def _close(self):
        self._closed.set()
        if self._cmpv:
            try:
                self._cmpv.close()
            except Exception:      # noqa: BLE001
                pass
        self._q.close()
        self._sound.close()
        if self._ed.history.dirty:
            self._autosave_now()            # 저장하지 않고 닫으면 다음에 복구할 수 있게 남긴다
        else:
            self._drop_autosaves()
        try:
            self._viewer.close()
        except Exception:       # noqa: BLE001
            pass

"""진단 창구 (5단계): 소재 측정 → 검사 → 목록·적용·무시·비교 화면.

- 측정은 소재마다 한 번(diagprobe, light 줄). 검사는 측정값과 타임라인만 보므로 편집할 때마다 다시 돌려도 가볍다.
- 영상을 불러오면 한 번 묻는다: 진단할 것 · 큰 영상(1080 넘음) 편집 방식 · 다음부터 묻지 않기.
  답을 받기 전에는 새 소재 측정과 큰 영상의 가벼운 사본 만들기를 미룬다.
"""
from __future__ import annotations

import os
import threading

from nfcore import diagnose as dg

from . import diagchecks, diagprobe, prep

DEFAULT_CHECKS = {"video": True, "deform": True, "audio": True}
TIMELINE_CHECKS = ("gap", "sync")


class _Probe:
    def __init__(self, desk):
        self.desk = desk

    def get(self, m):
        if m is None:
            return None
        return self.desk.data.get(m.sig)


class DiagDesk:
    def __init__(self, api):
        self.api = api
        self.data = {}             # 소재 sig → 측정값
        self.wait = set()          # 불러오기 질문의 답을 기다리는 소재 id
        self.busy = set()          # 측정 중인 소재 sig
        self.rev = 0
        self._cache = (None, None)
        self._lock = threading.RLock()

    # ── 설정 ──
    def settings(self):
        s = self.api._settings
        return {"checks": {**DEFAULT_CHECKS, **(s.get("diag_checks") or {})}, "ask": s.get("diag_ask", True),
                "heavy": s.get("heavy_mode", "light")}

    def heavy(self, m):
        return m.kind == "video" and bool(m.size) and m.size[1] > 1080

    def skip_proxy(self, m):
        """큰 영상: 답을 기다리는 중이거나 '원본 그대로'면 가벼운 사본을 만들지 않는다 (24fps 정리는 꼭 필요해서 예외)."""
        if not self.heavy(m) or prep.needs_conform(m):
            return False
        return m.id in self.wait or self.settings()["heavy"] == "orig"

    def on_import(self, new):
        """새로 불러온 소재. 물어야 하면 질문 내용을 돌려준다."""
        st = self.settings()
        if not st["ask"] or not new:
            return None
        with self._lock:
            self.wait |= {m.id for m in new}
        return {"ids": [m.id for m in new], "big": any(self.heavy(m) for m in new), **st}

    def answer(self, checks, heavy, ask):
        s = self.api._settings
        s["diag_checks"] = {k: bool((checks or {}).get(k, True)) for k in DEFAULT_CHECKS}
        if heavy in ("light", "orig"):
            s["heavy_mode"] = heavy
        s["diag_ask"] = bool(ask)
        self.api._save_settings()
        with self._lock:
            self.wait.clear()
            self.rev += 1

    # ── 측정 ──
    def queue(self, p):
        api = self.api
        root = api._cache
        used = {c.media for _, c in p.timeline.clips() if c.media}
        st = self.settings()["checks"]
        if not any(st.values()):
            return
        for m in p.media:
            if m.id not in used or m.id in self.wait or m.kind not in ("video", "audio") or not os.path.exists(m.path):
                continue
            if m.sig in self.data or m.sig in self.busy:
                continue
            d = diagprobe.load(root, m)
            if d:
                self.data[m.sig] = d
                self.rev += 1
                continue
            if prep.needs_conform(m) and not os.path.exists(prep.proxy_path(root, m)):
                continue                                        # 24fps로 정리한 사본이 생긴 뒤에 잰다 (시간이 맞게)
            self.busy.add(m.sig)
            key = diagprobe.path(root, m)

            def done(job, m=m):
                self.busy.discard(m.sig)
                if job.result:
                    self.data[m.sig] = job.result
                with self._lock:
                    self.rev += 1
                self.push()
            api._after[key] = done
            api._q.add("diag", lambda ctx, m=m: diagprobe.measure(root, m, ctx), lane="light", prio=2, key=key,
                       label=os.path.basename(m.path))

    def on_job_end(self, job, what):
        if job.kind == "diag" and what in ("error", "cancel"):
            for m in self.api._ed.project.media:
                if diagprobe.path(self.api._cache, m) == job.key:
                    self.busy.discard(m.sig)
            self.push()

    # ── 검사 ──
    def _only(self):
        st = self.settings()["checks"]
        names = set(TIMELINE_CHECKS)
        for g, on in st.items():
            if on:
                names |= set(diagchecks.GROUPS.get(g, ()))
        return names

    def findings(self, p=None):
        p = p or self.api._ed.project
        key = (id(p.timeline), self.rev, tuple(sorted(self._only())))
        with self._lock:
            if self._cache[0] == key:
                return self._cache[1]
        try:
            out = dg.run(p, probe=_Probe(self), only=self._only())
        except Exception:      # noqa: BLE001  진단 때문에 편집이 막히지 않게
            self.api._log.exception("진단 실패")
            out = []
        with self._lock:
            self._cache = (key, out)
        return out

    def find(self, fid):
        return next((f for f in self.findings() if f.id == fid), None)

    def view(self):
        p = self.api._ed.project
        return {"count": len(dg.open_findings(p, self.findings(p))), "busy": len(self.busy),
                "waiting": bool(self.wait)}

    def rows(self):
        p = self.api._ed.project
        tl = p.timeline
        names = {m.id: os.path.basename(m.path) for m in p.media}
        out = []
        for f in dg.open_findings(p, self.findings(p)):
            at = dg.locate(tl, f)
            t0, t1 = min(a["t0"] for a in at), max(a["t1"] for a in at)
            out.append({"id": f.id, "check": f.check, "kind": f.kind, "title": f.title, "note": f.note, "on": f.on,
                        "level": f.level, "conf": f.conf, "unsure": f.conf < 0.8, "t0": t0, "t1": t1, "places": len(at),
                        "name": names.get(f.media, ""),
                        "fixes": [{"id": x.id, "label": x.label, "note": x.note} for x in f.fixes]})
        return out

    def push(self):
        self.api._notify({"type": "diag", **self.view()})

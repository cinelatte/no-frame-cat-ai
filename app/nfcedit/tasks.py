"""기다려야 하는 작업 알림 — 노캣 말풍선(영어, 모든 작업)과 오른쪽 아래 진행 카드(큰 작업).

노캣 말풍선: 컷 연결 분석·처리를 묶음으로 세어 '끝난 곳 / 전체' (Analyzing cuts 2/5).
진행 카드: 컷 연결은 자리마다 한 장 — 그 자리에 붙은 일(job.tag = '앞클립-뒤클립')을 모두 세어
막대를 채우고, 그 자리의 일이 하나도 안 남으면 카드가 끝난다(화면에서 Done!).
부품 받기·배경음악 없애기는 각자 진행률을 가진 곳(SoundDesk)에서 받는다.
"""
from __future__ import annotations

import os
import threading
import time

GROUPS = {   # 말풍선 묶음: (수를 세는 일, 묶음을 이어 주는 일)
    "cutscan": ({"seamkind"}, {"seamkind", "seamstill"}),
    "cutwork": ({"seamsimple", "seam"}, {"seamsimple", "seam", "seamapply", "seamprep"}),
}
CUT_KINDS = {"seamkind", "seamstill", "seamsimple", "seam", "seamapply", "seamprep"}
CUT_WORK = {"seamsimple", "seam", "seamapply", "seamprep"}
STAGE = {"seamkind": "컷 연결 판단하는 중", "seamstill": "정지 구간 찾는 중", "seam": "이음매 만드는 중", "seampre": "이음매 만드는 중",
         "seamsimple": "바로 붙이는 중", "seamapply": "적용하는 중", "seamprep": "처리 화면 준비하는 중",
         "colormatch": "색감 맞추는 중"}
SMALL = [   # 말풍선에만: (일 종류, 영어 문구)
    ({"cadence"}, "Checking frames"),
    ({"proxy"}, "Making proxies"),
    ({"seamzone", "fxr"}, "Rendering cuts"),
    ({"tr", "comp"}, "Preparing transitions"),
    ({"punch"}, "Zooming in"),
    ({"colormatch"}, "Matching color"),
    ({"mix"}, "Mixing audio"),
    ({"ai"}, "Asking AI"),
]


def _eta(sec):
    if sec is None:
        return ""
    if sec < 60:
        return "1분 안쪽 남음"
    return f"약 {int(round(sec / 60))}분 남음"


class Tasks:
    def __init__(self, api):
        self.api = api
        self.b = {}              # 묶음 → {"tags": 자리들, "done": 끝난 자리들} (말풍선 '끝난 곳 / 전체')
        self.t = {}              # 컷 연결 자리(tag) → {"t0", "n", "N", "f"} — 진행 카드
        self.o = {}              # 옷 색 맞추기: 화면 열쇠 → 끝났는지 (노캣 말풍선·진행 카드 "끝난 수 / 전체")
        self.o_t0 = 0.0
        self.seen = {}           # 카드 id → 처음 보인 때 (나중에 시작한 작업을 위에)
        self._lock = threading.Lock()
        self._sent, self._last = 0.0, None

    def on_job(self, job, what):
        with self._lock:
            if job.tag == "outfit":
                if what == "add":
                    if not self.o:
                        self.o_t0 = time.time()
                    self.o[job.key] = False
                elif what in ("done", "error"):
                    self.o[job.key] = True
                elif what == "cancel":
                    self.o.pop(job.key, None)
            if job.tag and job.kind in CUT_KINDS:
                c = self.t.get(job.tag)
                if what == "add":
                    if c is None:
                        c = self.t[job.tag] = {"t0": time.time(), "n": 0, "N": 0, "f": 0.0}
                    c["N"] += 1
                elif what in ("done", "error", "cancel") and c:
                    c["n"] = min(c["N"], c["n"] + 1)
            for g, (count, keep) in GROUPS.items():      # 말풍선: 일의 수가 아니라 컷 연결 자리 수 (카드 수와 맞게)
                if job.kind not in count or what != "add":
                    continue
                b = self.b.setdefault(g, {"tags": set(), "done": set()})
                tag = job.tag or f"job{job.id}"
                b["tags"].add(tag)
                b["done"].discard(tag)

    def view(self):
        q = self.api._q
        pend = q.pending()
        kinds = {}
        for j in pend:
            kinds.setdefault(j.kind, []).append(j)
        out = []
        ex = getattr(self.api, "_export", None)
        if ex and ex.state:
            f = ex.state.get("f") or 0
            word = "Saving" if ex.state.get("kind") == "clip" else "Exporting"
            out.append({"id": "export", "big": True, "bubble": f"{word} {int(f * 100)}%", "title": ex.state.get("title", "내보내는 중"),
                        "detail": ex.state.get("msg", ""), "f": f, "stop": "export"})
        tk = getattr(self.api, "_takes", None)
        c = tk.card() if tk else None
        if c:
            out.append(c)
        sd = self.api._sound
        pt = sd.parts
        if pt.get("state") == "busy":
            f = pt.get("f") or 0
            out.append({"id": "parts", "big": True, "bubble": f"Downloading {int(f * 100)}%", "title": "부품 받는 중",
                        "detail": pt.get("msg", "").replace("받는 중: ", ""), "f": f, "stop": "parts"})
        busy = [v for v in sd.st.values() if v["state"] in ("busy", "wait")]
        bgm = [v for k, v in sd.st.items() if v["state"] in ("busy", "wait") and v.get("bgm")]
        if bgm:
            run = next((v for v in bgm if v["state"] == "busy"), bgm[0])
            f = run.get("f") or 0
            more = f" · {len(bgm)}개" if len(bgm) > 1 else ""
            out.append({"id": "bgm", "big": True, "bubble": f"Removing BGM {int(f * 100)}%" + (f" (+{len(bgm) - 1})" if len(bgm) > 1 else ""),
                        "title": "배경음악 없애는 중" + more, "detail": (run.get("name") or "") + (" · " if run.get("name") else "") + (run.get("msg") or ""),
                        "f": f, "stop": "bgm"})
        elif any(not v.get("bgm") for v in busy):
            out.append({"id": "fill", "big": False, "bubble": "Filling audio..."})
        oj = [j for j in pend if j.tag == "outfit"]
        with self._lock:
            if not oj:
                self.o = {}
            else:
                n, N = sum(self.o.values()), max(len(self.o), len(oj))
                run = [j for j in oj if j.status == "run"]
                f = min(.99, (n + sum(j.progress or 0 for j in run)) / max(1, N))
                el = time.time() - self.o_t0
                name = self._clip_name(getattr(run[0], "clip", None)) if run else ""
                out.append({"id": "outfit", "big": True, "bubble": f"Matching outfits {n}/{N}", "title": f"옷 색 맞추는 중 · {n} / {N}",
                            "detail": " · ".join(x for x in (name, _eta(el / f * (1 - f)) if run and f > .03 else "" if run else "기다리는 중") if x),
                            "f": f, "stop": "outfit", "end": "옷 색 맞추기", "clips": [getattr(j, "clip", "") for j in run]})
        if getattr(getattr(self.api, "_outfit", None), "prep", 0):
            out.append({"id": "outfitprep", "big": False, "bubble": "Preparing preview..."})
        try:                                           # '이어짐'으로 넘겨 차례를 기다리는 자리 (무거운 분석은 하나씩 넣는다)
            waits = ["-".join(p) for p in list(self.api._seams.go)]
        except Exception:       # noqa: BLE001
            waits = []
        # 미리 시험하던 자리를 '이대로 작업'으로 넘기면 그때부터 보통 작업처럼 보인다 (그전에는 알리지 않는다: 사용자가 시킨 일이 아니다)
        pre = getattr(getattr(self.api, "_seams", None), "pre", None)
        prej = [j for j in pend if j.kind == "seampre"] if pre and pre.get("fast") else []
        with self._lock:
            if prej:
                self.b.setdefault("cutwork", {"tags": set(), "done": set()})["tags"].add(prej[0].tag)
            for g, (count, keep) in GROUPS.items():       # 노캣 말풍선: 묶음 전체에서 끝난 곳 수
                b = self.b.get(g)
                if not b:
                    continue
                if not any(k in kinds for k in keep) and not (g == "cutwork" and prej):
                    del self.b[g]
                    continue
                live_tags = {j.tag or f"job{j.id}" for j in pend if j.kind in CUT_KINDS}
                if g == "cutwork":
                    b["tags"] |= set(waits)
                    live_tags |= set(waits)
                b["done"] |= {t for t in b["tags"] if t not in live_tags}     # 그 자리의 일이 다 끝남 (= 카드 끝)
                n, N = len(b["done"]), len(b["tags"])
                word = "Analyzing" if g == "cutscan" else "Processing"
                out.append({"id": g, "big": False, "bubble": f"{word} cuts {n}/{N}"})
            live = {}                                      # 진행 카드: 컷 연결 자리마다 한 장
            for j in pend:
                if j.tag and j.kind in CUT_KINDS:
                    live.setdefault(j.tag, []).append(j)
            for j in prej:
                live.setdefault(j.tag, []).append(j)
            for tag in [t for t in self.t if t not in live]:
                del self.t[tag]
            for tag in waits:
                if tag not in live:
                    live[tag] = []
            rows = self._seam_rows() if live else {}
            for tag, js in live.items():
                c = self.t.get(tag) or {"t0": time.time(), "n": 0, "N": 1, "f": 0.0}
                run = [j for j in js if j.status == "run"]
                f = (c["n"] + sum(j.progress or 0 for j in run)) / max(1, c["N"])
                f = c["f"] = max(c["f"], min(0.99, f))             # 1.0은 이 자리 일이 정말 다 끝날 때만, 뒤로 가지 않게
                el = time.time() - c["t0"]
                eta = el / f * (1 - f) if f > 0.02 else None
                work = any(j.kind in CUT_WORK for j in js) or tag in waits
                stage = next((STAGE[j.kind] for j in run if j.kind in STAGE), "" if run else "기다리는 중")
                no, names = rows.get(tag, (None, ""))
                title = (f"컷 연결 {no}번" if no else "컷 연결") + (" · 처리 중" if work else " · 판단 중")
                detail = " · ".join(x for x in (names, stage, _eta(eta) if run else "") if x)
                out.append({"id": "cut:" + tag, "big": True, "title": title, "detail": detail, "f": f})
        now = time.time()
        for x in out:                                     # 나중에 시작한 큰 작업이 위에
            self.seen.setdefault(x["id"], now)
        for k in [k for k in self.seen if k not in {x["id"] for x in out}]:
            del self.seen[k]
        big = sorted([x for x in out if x.get("big")], key=lambda x: -self.seen[x["id"]])
        out = big + [x for x in out if not x.get("big")]
        for ks, text in SMALL:
            js = [j for k in ks for j in kinds.get(k, []) if j.tag != "outfit"]
            if js:
                out.append({"id": text, "big": False, "bubble": text + (f" ({len(js)} left)" if len(js) > 1 and "proxies" in text else "...")})
        return out

    def _clip_name(self, cid):
        try:
            p = self.api._ed.project
            return os.path.splitext(os.path.basename(p.media_by_id()[p.timeline.find(cid)[1].media].path))[0]
        except Exception:       # noqa: BLE001
            return ""

    def _seam_rows(self):
        """자리(tag) → (컷 체크리스트의 줄 번호, '앞 → 뒤' 이름). 잠금 없이 읽고, 못 읽으면 빈 칸."""
        out = {}
        try:
            api = self.api
            tl, by = api._ed.project.timeline, api._ed.project.media_by_id()
            nm = lambda m: os.path.splitext(os.path.basename(by[m].path))[0]      # noqa: E731
            for i, (a, b) in enumerate(api._seams.boundaries(tl, by), 1):
                out[a.id + "-" + b.id] = (i, f"{nm(a.media)} → {nm(b.media)}")
        except Exception:       # noqa: BLE001
            pass
        return out

    def push(self, force=False):
        now = time.time()
        if not force and now - self._sent < 0.4:
            return
        v = self.view()
        if v == self._last and not force:
            return
        self._sent, self._last = now, v
        self.api._notify({"type": "tasks", "tasks": v})

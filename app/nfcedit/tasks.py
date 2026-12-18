"""기다려야 하는 작업 알림 — 노캣 말풍선(영어, 모든 작업)과 오른쪽 아래 진행 카드(큰 작업만).

작업 대기열의 일들을 묶음(group)으로 센다. 묶음이 시작되면 그때부터 넣은 일의 수(N)와 끝난 수(n)를 세고,
걸린 시간으로 남은 시간을 어림한다. 묶음에 든 일이 하나도 안 남으면 그 묶음은 끝난다.
  컷 연결 분석: seamkind(자리마다 하나) — '3 / 10곳'
  컷 연결 처리: seamsimple·seam(자리마다 하나) — 뒤따르는 적용·화면 만들기 일은 수를 세지 않고 묶음만 이어 준다
부품 받기·배경음악 없애기는 각자 진행률을 가진 곳(SoundDesk)에서 받는다.
"""
from __future__ import annotations

import threading
import time

GROUPS = {   # 묶음: (수를 세는 일, 묶음을 이어 주는 일)
    "cutscan": ({"seamkind"}, {"seamkind", "seamstill"}),
    "cutwork": ({"seamsimple", "seam"}, {"seamsimple", "seam", "seamapply", "seamprep", "seamsharp"}),
}
SMALL = [   # 말풍선에만: (일 종류, 영어 문구)
    ({"proxy"}, "Making proxies"),
    ({"seamzone", "fxr"}, "Rendering cuts"),
    ({"tr", "comp"}, "Preparing transitions"),
    ({"colormatch"}, "Matching color"),
    ({"mix"}, "Mixing audio"),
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
        self.b = {}              # 묶음 → {"t0", "n", "N"}
        self._lock = threading.Lock()
        self._sent, self._last = 0.0, None

    def on_job(self, job, what):
        with self._lock:
            for g, (count, keep) in GROUPS.items():
                if job.kind not in keep:
                    continue
                b = self.b.get(g)
                if what == "add" and job.kind in count:
                    if b is None:
                        b = self.b[g] = {"t0": time.time(), "n": 0, "N": 0}
                    b["N"] += 1
                elif what in ("done", "error", "cancel") and job.kind in count and b:
                    b["n"] = min(b["N"], b["n"] + 1)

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
        with self._lock:
            for g, (count, keep) in GROUPS.items():
                b = self.b.get(g)
                live = any(k in kinds for k in keep)
                if not b:
                    continue
                if not live:
                    del self.b[g]
                    continue
                n, N = b["n"], max(b["N"], b["n"])
                el = time.time() - b["t0"]
                eta = el / n * (N - n) if n else None
                if g == "cutscan":
                    out.append({"id": g, "big": True, "bubble": f"Analyzing cuts {n}/{N}", "title": f"컷 연결 분석 중 · {n} / {N}곳",
                                "detail": _eta(eta), "f": n / N if N else 0})
                else:
                    out.append({"id": g, "big": True, "bubble": f"Processing cuts {n}/{N}", "title": f"컷 연결 처리 중 · {min(n + 1, N)} / {N}곳",
                                "detail": _eta(eta), "f": n / N if N else 0})
        for ks, text in SMALL:
            js = [j for k in ks for j in kinds.get(k, [])]
            if js:
                out.append({"id": text, "big": False, "bubble": text + (f" ({len(js)} left)" if len(js) > 1 and "proxies" in text else "...")})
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

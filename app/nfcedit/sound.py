"""소리 손질 (NO BGM CAT 통합): 배경음악 없애기 · 구간 채우기.

소리 클립의 효과로 적는다 (되돌리기·저장이 그대로 된다):
  nobgm {strong, voice, denoise, loud}  — 배경음악 없애기 (세기·처리 설정)
  fill  {ranges: [[a, b], ...]}         — 비슷한 배경 소리로 채울 구간 (소재 시간)
같은 소재·같은 설정이면 결과 파일 하나를 함께 쓴다 (캐시 sound/). 결과가 준비되기 전에는 원래 소리로 튼다.
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time

from nfsound import clean, nbc

from .media import tools


def spec_of(pairs):
    """효과 (kind, p) 목록 → 소리 손질 설정, 없으면 None. 끈 효과는 부르는 쪽에서 뺀다."""
    bgm, fills = None, []
    for k, p in pairs:
        if isinstance(p, str):
            p = json.loads(p)
        if k == "nobgm":
            bgm = {x: bool(p.get(x)) for x in ("strong", "voice", "denoise", "loud")}
        elif k == "fill":
            fills += [list(map(int, r)) for r in p.get("ranges", [])]
    if bgm is None and not fills:
        return None
    return {"bgm": bgm, "fills": sorted(fills)}


def clip_spec(c):
    return spec_of((x.kind, x.p) for x in c.fx if x.on)


class SoundDesk:
    def __init__(self, api):
        self.api = api
        self.st = {}             # 결과 열쇠 → {"state": wait|busy|done|error|need, "f", "msg"}
        self._worker = None
        self._wlock = threading.Lock()
        self._sent = 0.0
        self.nbc = {"ok": False, "reason": "", "root": ""}
        threading.Thread(target=self.find, daemon=True).start()

    # ── NO BGM CAT 찾기 ─────────────────────────────
    def find(self):
        self.nbc = nbc.locate(self.api._settings.get("nbc_root", ""))
        self.api._log.info("NO BGM CAT: %s", self.nbc.get("root") or self.nbc.get("reason"))
        return self.nbc

    def set_root(self, root):
        py, why = nbc.check_root(root)
        if not py:
            raise ValueError(why)
        self.api._settings["nbc_root"] = root
        self.api._save_settings()
        with self._wlock:
            if self._worker:
                self._worker.close()
            self._worker = None
        self.find()
        for k, v in list(self.st.items()):          # 찾지 못해 멈췄던 것은 다시 한다
            if v["state"] in ("need", "error"):
                del self.st[k]

    def _get_worker(self):
        with self._wlock:
            if self._worker is None:
                if not self.nbc.get("ok"):
                    self.find()
                if not self.nbc.get("ok"):
                    raise nbc.NbcError(self.nbc.get("reason") or "NO BGM CAT을 찾지 못했습니다.", "NEED")
                self._worker = nbc.Worker(self.nbc, self.api._log)
            return self._worker

    def close(self):
        with self._wlock:
            if self._worker:
                self._worker.close()

    # ── 결과 ───────────────────────────────────────
    def path(self, m, spec):
        return clean.result_path(self.api._cache, m.sig, spec)

    def ready(self, m, spec):
        p = self.path(m, spec)
        return os.path.exists(p) and os.path.exists(clean.wave_file(p))

    def wanted(self, tl, by):
        """소리 손질이 걸린 소리 클립 → {클립 id: (소재, 설정, 열쇠)}."""
        out = {}
        for t in tl.tracks:
            if t.kind != "audio":
                continue
            for c in t.clips:
                sp = clip_spec(c) if c.media else None
                m = by.get(c.media) if sp else None
                if m and m.audio and os.path.exists(m.path):
                    out[c.id] = (m, sp, clean.result_key(m.sig, sp))
        return out

    def queue(self, p):
        by = p.media_by_id()
        for _, (m, sp, key) in self.wanted(p.timeline, by).items():
            if self.ready(m, sp):
                self.st[key] = {"state": "done", "f": 1.0, "msg": ""}
                continue
            if self.st.get(key, {}).get("state") in ("error", "need", "busy", "wait"):
                continue
            self.st[key] = {"state": "wait", "f": 0.0, "msg": "기다리는 중"}
            self.api._q.add("sound", lambda ctx, m=m, sp=sp, key=key: self._run(ctx, m, sp, key), lane="sound",
                            prio=7 if sp.get("bgm") else 9, key="sound:" + key, label=os.path.basename(m.path))

    def _run(self, ctx, m, sp, key):
        self.st[key] = {"state": "busy", "f": 0.0, "msg": "준비 중"}
        self._push(force=True)
        t0 = time.time()

        def prog(f, msg):
            self.st[key] = {"state": "busy", "f": round(f, 3), "msg": msg}
            self._push()
        try:
            w = self._get_worker() if sp.get("bgm") else None
            out = clean.make(self.api._cache, m, sp, tools(), w, prog, lambda: ctx.job._cancel)
        except nbc.NbcError as e:
            self.st[key] = {"state": "need" if e.code == "NEED" else "error", "f": 0.0, "msg": e.msg}
            self.api._log.warning("소리 손질 실패 %s %s %s\n%s", m.path, e.code, e.msg, e.detail)
            self._push(force=True)
            raise RuntimeError(e.msg)
        except Exception as e:      # noqa: BLE001
            self.st[key] = {"state": "error", "f": 0.0, "msg": "소리를 손질하지 못했습니다. 기록 폴더의 editor.log를 봐 주세요."}
            self.api._log.exception("소리 손질 실패 %s", m.path)
            self._push(force=True)
            raise
        if out is None:
            self.st.pop(key, None)
            self._push(force=True)
            return None
        self.st[key] = {"state": "done", "f": 1.0, "msg": ""}
        self.api._log.info("소리 손질 %s %s %.1f초", os.path.basename(m.path), json.dumps(sp, ensure_ascii=False), time.time() - t0)
        self._push(force=True)
        return out

    def retry(self, tl, by, clip_id):
        w = self.wanted(tl, by).get(clip_id)
        if w:
            self.st.pop(w[2], None)

    # ── 화면 ───────────────────────────────────────
    def view(self, tl, by):
        out = {}
        for cid, (m, sp, key) in self.wanted(tl, by).items():
            s = self.st.get(key) or ({"state": "done", "f": 1.0, "msg": ""} if self.ready(m, sp) else {"state": "wait", "f": 0, "msg": ""})
            out[cid] = dict(s, wave="s:" + key if s["state"] == "done" else "", bgm=bool(sp.get("bgm")))
        return out

    def _push(self, force=False):
        now = time.time()
        if not force and now - self._sent < 0.4:
            return
        self._sent = now
        p = self.api._ed.project
        self.api._notify({"type": "sound", "sound": self.view(p.timeline, p.media_by_id())})

    def waves(self, tl, by):
        out = {}
        for _, (m, sp, key) in self.wanted(tl, by).items():
            wf = clean.wave_file(self.path(m, sp))
            if ("s:" + key) not in out and os.path.exists(wf):
                with open(wf, "rb") as f:
                    out["s:" + key] = base64.b64encode(f.read()).decode()
        return out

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

from nfsound import clean, parts as partsmod, runner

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
        self._stopped = set()    # 진행 카드에서 멈춘 결과 열쇠
        self.parts = {"state": "none", "f": 0.0, "msg": ""}      # 부품 받기: none | busy | done | error
        self._pjob = None

    # ── 부품 (PyTorch·모델) ─────────────────────────
    def parts_root(self):
        return self.api._settings.get("parts_root", "")

    def _status(self):
        """부품 상태 (화면을 그릴 때마다 부르므로 2초 동안은 다시 보지 않는다)."""
        now = time.time()
        c = getattr(self, "_pst", None)
        if c and c[0] == self.parts_root() and now - c[1] < 2.0:
            return c[2]
        st = partsmod.status(self.parts_root())
        self._pst = (self.parts_root(), now, st)
        return st

    def parts_view(self):
        st = self._status()
        if st["ok"]:
            self.parts = {"state": "done", "f": 1.0, "msg": ""}
        return dict(st, state=self.parts["state"], f=self.parts["f"], msg=self.parts["msg"],
                    default=self._default(), need_text=partsmod.gb(st["need"]))

    def _default(self):
        if not getattr(self, "_droot", None):
            self._droot = partsmod.default_root()
        return self._droot

    def parts_ok(self):
        return self._status()["ok"]

    def start_parts(self, root):
        root = partsmod.normalize(root)
        if self.parts["state"] == "busy":
            return
        self.api._settings["parts_root"] = root
        self.api._save_settings()
        self._pst = None
        self.parts = {"state": "busy", "f": 0.0, "msg": "받을 준비 중"}
        self._push_parts(force=True)

        def run(ctx):
            try:
                partsmod.install(root, self._parts_prog, lambda: ctx.job._cancel, self.api._log)
            except partsmod.Cancel:
                self.parts = {"state": "none", "f": 0.0, "msg": "받기를 멈췄습니다. 다시 받으면 받은 부분부터 이어 받습니다."}
                self._push_parts(force=True)
                return None
            except partsmod.PartsError as e:
                self.parts = {"state": "error", "f": 0.0, "msg": str(e)}
                self.api._log.warning("부품 받기 실패: %s", e)
                self._push_parts(force=True)
                raise RuntimeError(str(e))
            except Exception:      # noqa: BLE001
                self.parts = {"state": "error", "f": 0.0, "msg": "부품을 받지 못했습니다. 기록 폴더의 editor.log를 봐 주세요."}
                self.api._log.exception("부품 받기 실패")
                self._push_parts(force=True)
                raise
            self.parts = {"state": "done", "f": 1.0, "msg": ""}
            self._pst = None
            self.api._log.info("배경음악 없애기 부품 준비 끝: %s", root)
            for k, v in list(self.st.items()):          # 부품을 기다리던 것은 다시 한다
                if v["state"] in ("need", "error"):
                    del self.st[k]
            self._push_parts(force=True)
            self.api._schedule_reload(0)
            return root
        self._pjob = self.api._q.add("parts", run, lane="net", prio=9, key="parts", label="배경음악 없애기 부품")

    def cancel_parts(self):
        self.api._q.cancel(key="parts")

    def _parts_prog(self, f, msg):
        self.parts = {"state": "busy", "f": round(f, 3), "msg": msg}
        self._push_parts()

    def _push_parts(self, force=False):
        now = time.time()
        if not force and now - getattr(self, "_psent", 0) < 0.5:
            return
        self._psent = now
        self.api._notify({"type": "parts", "parts": self.parts_view()})
        self.api._tasks.push(force=force)

    def _get_worker(self):
        with self._wlock:
            if self._worker is None:
                if not self.parts_ok():
                    raise runner.NbcError("배경음악 없애기 부품을 아직 받지 않았습니다.", "NEED")
                self._worker = runner.Worker(self.parts_root(), tools()[0], self.api._log)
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
            if sp.get("bgm") and not self.parts_ok():                 # 부품을 받은 뒤에 한다
                self.st[key] = {"state": "need", "f": 0.0, "msg": "배경음악 없애기 부품을 받으면 시작합니다"}
                self._push(force=True)
                continue
            self.st[key] = {"state": "wait", "f": 0.0, "msg": "기다리는 중", "bgm": bool(sp.get("bgm")), "name": os.path.basename(m.path)}
            self.api._q.add("sound", lambda ctx, m=m, sp=sp, key=key: self._run(ctx, m, sp, key), lane="sound",
                            prio=7 if sp.get("bgm") else 9, key="sound:" + key, label=os.path.basename(m.path))

    def _run(self, ctx, m, sp, key):
        meta = {"bgm": bool(sp.get("bgm")), "name": os.path.basename(m.path)}
        self.st[key] = dict(meta, state="busy", f=0.0, msg="준비 중")
        self._push(force=True)
        t0 = time.time()

        def prog(f, msg):
            if key in self._stopped:
                return
            self.st[key] = dict(meta, state="busy", f=round(f, 3), msg=msg)
            self._push()
        try:
            w = self._get_worker() if sp.get("bgm") else None
            out = clean.make(self.api._cache, m, sp, tools(), w, prog, lambda: ctx.job._cancel)
        except runner.NbcError as e:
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
            if key in self._stopped:
                self._stopped.discard(key)
                self.st[key] = dict(meta, state="error", f=0.0, msg="멈췄습니다. 오른쪽 클릭 → '다시 해 보기'로 이어서 합니다.")
            else:
                self.st.pop(key, None)
            self._push(force=True)
            return None
        self.st[key] = {"state": "done", "f": 1.0, "msg": ""}
        self.api._log.info("소리 손질 %s %s %.1f초", os.path.basename(m.path), json.dumps(sp, ensure_ascii=False), time.time() - t0)
        self._push(force=True)
        return out

    def cancel_bgm(self):
        """배경음악 없애기를 멈춘다 (기다리던 것까지). 효과는 그대로 남고, 다음에 다시 넣을 때 이어서 한다."""
        for k, v in list(self.st.items()):
            if v.get("bgm") and v["state"] in ("busy", "wait"):
                if v["state"] == "busy":
                    self._stopped.add(k)
                self.api._q.cancel(key="sound:" + k)
                self.st[k] = dict(v, state="error", f=0.0, msg="멈췄습니다. 오른쪽 클릭 → '다시 해 보기'로 이어서 합니다.")
        self._push(force=True)

    def retry(self, tl, by, clip_id):
        w = self.wanted(tl, by).get(clip_id)
        if w:
            self.st.pop(w[2], None)

    # ── 화면 ───────────────────────────────────────
    def view(self, tl, by):
        out = {}
        for cid, (m, sp, key) in self.wanted(tl, by).items():
            s = self.st.get(key) or ({"state": "done", "f": 1.0, "msg": ""} if self.ready(m, sp)
                                     else {"state": "need", "f": 0, "msg": "배경음악 없애기 부품을 받으면 시작합니다"}
                                     if sp.get("bgm") and not self.parts_ok() else {"state": "wait", "f": 0, "msg": ""})
            out[cid] = dict(s, wave="s:" + key if s["state"] == "done" else "", bgm=bool(sp.get("bgm")))
        return out

    def _push(self, force=False):
        now = time.time()
        if not force and now - self._sent < 0.4:
            return
        self._sent = now
        p = self.api._ed.project
        self.api._notify({"type": "sound", "sound": self.view(p.timeline, p.media_by_id())})
        self.api._tasks.push(force=force)

    def waves(self, tl, by):
        out = {}
        for _, (m, sp, key) in self.wanted(tl, by).items():
            wf = clean.wave_file(self.path(m, sp))
            if ("s:" + key) not in out and os.path.exists(wf):
                with open(wf, "rb") as f:
                    out["s:" + key] = base64.b64encode(f.read()).decode()
        return out

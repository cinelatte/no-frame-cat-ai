"""프롬프트 사전: 어디서 읽을지, 팩 넣기·만들기 (중간본 59).

- 만드는 사람의 프로그램(dictmake.py가 있음): txt 폴더 또는 사전 팩을 고르고, 팩을 만들 수 있다. 폴더는 읽기만 한다.
- 배포용(dictmake.py가 없음): 사전 팩만. 화면에도 폴더와 팩 만들기가 없다.
- 팩 자리: 자료 폴더 dict/사전.nfcdict (넣은 것) · dict/이전.nfcdict (바로 전 것) · 프로그램 assets/dict/*.nfcdict (함께 온 것).
  넣은 팩을 열 수 없으면 바로 전 것, 그것도 안 되면 함께 온 것으로 읽는다.
"""
from __future__ import annotations

import glob
import importlib.util
import os
import shutil
import threading
import time

from . import dictfind, dictpack, lessondraft, lessons

HERE = os.path.dirname(os.path.abspath(__file__))
OWNER = importlib.util.find_spec(__package__ + ".dictmake") is not None


class DictDesk:
    def __init__(self, api, data):
        self.api, self.root = api, os.path.join(data, "dict")
        self.lock, self.c, self.sig, self.fell = threading.RLock(), None, None, ""
        self.lessons = lessons.Lessons(self._places, api._log)
        self.drafts = lessondraft.Drafts(os.path.join(self.root, "초안.json"), self.lessons, api._log)

    # ── 설정 ──
    def cfg(self):
        d = {"on": True, "src": "folder" if OWNER else "pack", "folder": ""} | (self.api._settings.get("dict") or {})
        return d if OWNER else dict(d, src="pack", folder="")

    def _places(self):
        """교훈 파일을 둘 자리: 고른 사전 폴더의 옆(본문 폴더의 바깥) → 자료 폴더."""
        out, d = [], self.cfg()
        if d["folder"]:
            from . import dictmake
            try:
                b = os.path.abspath(dictmake.folder(d["folder"]))
                up = os.path.dirname(b)
                out.append(up if os.path.basename(b) == "사전" and up != os.path.dirname(up) else b)
            except ValueError:
                pass
        return out + [self.root]

    def _old(self):
        """사용자가 정리해 둔 교훈_모음.txt (고른 사전 폴더의 옆 '실패사례'). 없으면 빈 글."""
        p = os.path.join(self._places()[0], "실패사례", lessondraft.FILE) if self.cfg()["folder"] else ""
        return p if p and os.path.exists(p) else ""

    def bring(self):
        p = self._old()
        if not p:
            raise ValueError("고른 사전 폴더 옆에서 '실패사례' 폴더의 교훈_모음.txt를 찾지 못했습니다")
        try:
            table = [x.strip() for r in self.load().tables.get("주의단어", []) for x in r[0].split(",")]
        except ValueError:
            table = []
        return self.drafts.bring(p, table)

    def _packs(self):
        """읽어 볼 차례의 팩들."""
        mine, old = os.path.join(self.root, "사전" + dictpack.EXT), os.path.join(self.root, "이전" + dictpack.EXT)
        with_app = sorted(glob.glob(os.path.join(HERE, "..", "assets", "dict", "*" + dictpack.EXT)), reverse=True)
        return [p for p in (mine, old, *with_app) if os.path.exists(p)]

    def why(self):
        """지금 쓸 수 없는 까닭 (쓸 수 있으면 빈 글). 파일을 다 읽지는 않는다."""
        d = self.cfg()
        if not d["on"]:
            return "사전 참고를 꺼 두셨습니다"
        if d["src"] == "folder":
            if not d["folder"]:
                return "사전 폴더를 아직 고르지 않으셨습니다"
            from . import dictmake
            try:
                dictmake.folder(d["folder"])
            except ValueError:
                return "사전 폴더를 찾지 못했습니다"
            return ""
        if not self._packs():
            return "넣은 사전 팩이 없습니다"
        return "" if dictpack.key_of(self.root) else "이 프로그램에는 사전 팩을 여는 열쇠가 없습니다"

    # ── 읽기 (메모리에만) ──
    def load(self):
        """→ Content. 바뀌지 않았으면 읽어 둔 것을 그대로."""
        with self.lock:
            d, w = self.cfg(), self.why()
            if w:
                raise ValueError(w)
            t = time.time()
            if d["src"] == "folder":
                from . import dictmake
                sig = ("folder", d["folder"], dictmake.stamp(dictmake.folder(d["folder"])))
                if sig != self.sig or self.c is None:
                    self.c, self.sig, self.fell = dictmake.read_folder(d["folder"]), sig, ""
                    self.api._log.info("프롬프트 사전: 폴더 %d개 항목 %.1f초", len(self.c.items), time.time() - t)
                return self.c
            ps, key, err = self._packs(), dictpack.key_of(self.root), None
            sig = ("pack", [(p, os.path.getsize(p), os.stat(p).st_mtime_ns) for p in ps])
            if sig == self.sig and self.c is not None:
                return self.c
            for i, p in enumerate(ps):
                try:
                    self.c, self.sig = dictpack.read(p, key), sig
                    self.fell = "넣은 팩을 열 수 없어 전에 쓰던 팩으로 읽고 있습니다" if i else ""
                    self.api._log.info("프롬프트 사전: 팩 %s · %d개 항목 %.1f초%s", self.c.meta.get("version"), len(self.c.items), time.time() - t, " (앞의 팩을 열지 못함)" if i else "")
                    return self.c
                except dictpack.PackError as e:
                    err = err or e
                    self.api._log.warning("사전 팩을 열지 못함: %s", e)
            raise ValueError(str(err))

    def ready(self):
        """미리 읽어 두기 (연결 컷 창을 열 때 뒤에서)."""
        if not self.why():
            def run():
                try:
                    self.load()
                except Exception as e:      # noqa: BLE001  사전을 못 읽어도 프롬프트는 쓸 수 있다
                    self.api._log.warning("프롬프트 사전을 읽지 못함: %s", e)
            threading.Thread(target=run, daemon=True, name="dict").start()

    def free(self):
        with self.lock:
            self.c = self.sig = None

    def words(self, text):
        """주의 단어 표와 대조 (읽어 둔 사전이 있을 때만)."""
        c = self.c
        return self.lessons.words(text) + (dictfind.words(c, text) if c is not None and self.cfg()["on"] else [])

    # ── 창 ──
    def view(self, full=True):
        d, why = self.cfg(), self.why()
        out = {"owner": OWNER, "on": d["on"], "src": d["src"], "folder": d["folder"], "why": why, "count": 0, "fell": "", "packs": self._heads()}
        if full and (not why or why.startswith("사전 참고를")):
            try:
                if not why:
                    c = self.load()
                    out.update(count=len(c.items), version=c.meta.get("version", ""), made=c.meta.get("made", ""), fell=self.fell)
            except ValueError as e:
                out["why"] = str(e)
        ls = self.lessons.files()
        out.update(cands=[{k: r.get(k) for k in ("id", "word", "what", "how", "cuts", "ok", "st")} | {"n": len(r["takes"])} for r in self.drafts.cands()], doubts=self.drafts.doubts(), old=bool(self._old()), need=lessondraft.NEED,
                   lessons=self.lessons.rows(), lesson_at=next((p for p in ls if os.path.exists(p)), ls[0]))
        if OWNER:
            from . import dictmake
            out.update(scopes=list(dictmake.SCOPES.items()), key=dictpack.key_of(self.root) is not None, today=time.strftime("%Y.%m.%d"))
        return out

    def _heads(self):
        for p in self._packs()[:1]:
            try:
                h, _raw = dictpack.head(p)
                return [{"name": h.get("name", ""), "version": h.get("version", ""), "made": h.get("made", ""), "count": h.get("count", 0), "scope": h.get("scope", "full")}]
            except dictpack.PackError:
                return [{"name": "열 수 없는 팩", "version": "", "made": "", "count": 0, "scope": ""}]
        return []

    def set(self, on=None, src=None, folder=None):
        d = dict(self.api._settings.get("dict") or {})
        if on is not None:
            d["on"] = bool(on)
        if OWNER and src in ("folder", "pack"):
            d["src"] = src
        if OWNER and folder:
            from . import dictmake
            d.update(folder=dictmake.folder(folder), src="folder")
        self.api._settings["dict"] = d
        self.api._save_settings()
        self.free()
        return self.view()

    def install(self, path):
        """사전 팩 넣기: 끝까지 열어 보고 나서 바꾼다. 전에 쓰던 팩은 하나 남겨 둔다."""
        key = dictpack.key_of(self.root)
        c = dictpack.read(path, key)
        os.makedirs(self.root, exist_ok=True)
        mine, old = os.path.join(self.root, "사전" + dictpack.EXT), os.path.join(self.root, "이전" + dictpack.EXT)
        if os.path.abspath(path) != os.path.abspath(mine):
            shutil.copyfile(path, mine + ".part")
            if os.path.exists(mine):
                os.replace(mine, old)
            os.replace(mine + ".part", mine)
        self.free()
        self.api._log.info("사전 팩 넣음: %s · %d개 항목", c.meta.get("version"), len(c.items))
        return {"version": c.meta.get("version", ""), "count": len(c.items)}

    def make(self, out, version, scope):
        """txt 폴더 → 팩 파일 (만드는 사람의 프로그램에서만)."""
        if not OWNER:
            raise ValueError("이 프로그램에서는 사전 팩을 만들 수 없습니다")
        from . import dictmake
        d = self.cfg()
        if not d["folder"]:
            raise ValueError("사전 폴더를 먼저 골라 주세요")
        if scope not in dictmake.SCOPES:
            raise ValueError("담을 범위를 골라 주세요")
        c = dictmake.read_folder(d["folder"])
        h = dictmake.write(c, out, dictmake.new_key(self.root), " ".join(str(version).split())[:40] or time.strftime("%Y.%m.%d"), scope)
        self.api._log.info("사전 팩 만듦: %s · %s · %d개 항목 · %.1fMB", h["version"], scope, h["count"], os.path.getsize(out) / 1e6)
        return {"count": h["count"], "size": os.path.getsize(out)}

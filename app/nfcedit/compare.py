"""비교 화면의 기준 한 장 (중간본 28).

기준 고르기
- prev: 재생 위치 컷의 앞 컷 마지막 프레임 · next: 뒤 컷 첫 프레임 (재생 위치를 옮기면 따라 바뀐다)
- match:<클립>: 그 클립에 건 색감·선명도 맞춤의 기준 컷 (색감만 맞추기 → 고른 기준 컷, 컷 체크리스트 맞춤 → 앞 컷)
- 저장한 기준: 저장한 순간의 모습 그대로 한 장 (나중에 그 컷을 고쳐도 바뀌지 않음). 30장까지, 넘으면 오래된 것부터 지운다.
  프로젝트마다 편집기 자료 폴더 refs/<프로젝트 id>/ 에 둔다 (되돌리기와 상관없이 남는다).
그림은 재생 화면에 보이는 그대로(처리한 조각이 있으면 그것)에서 뽑는다. 이미지 겹침은 넣지 않는다.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import threading
import time
import uuid

from nfcore import ops
from nfcore.proc import KW as NOWIN
from nfcore.time import TPS, tc

from .media import tools

MAX_REFS = 30
REF_W = 1920
BA_LABEL = "처리 전 (컷 연결 처리 · 색감 · 선명도 맞춤을 끈 모습)"


def _jpeg(path, at, width, out=None):
    ff = tools()[0]
    cmd = [ff, "-v", "error", "-nostdin", "-ss", f"{max(0.0, at):.4f}", "-i", path, "-frames:v", "1",
           "-vf", f"scale='min({width},iw)':-2", "-q:v", "2"]
    if out:
        r = subprocess.run(cmd + ["-y", out], capture_output=True, **NOWIN)
        return bool(r.returncode == 0 and os.path.exists(out))
    r = subprocess.run(cmd + ["-f", "image2pipe", "-vcodec", "mjpeg", "-"], capture_output=True, **NOWIN)
    return r.stdout if r.returncode == 0 else b""


def _uri(b):
    return "data:image/jpeg;base64," + base64.b64encode(b).decode() if b else ""


class RefDesk:
    def __init__(self, api):
        self.api = api
        self._lock = threading.Lock()
        self._mem = {}                           # (경로, 초, 너비) → data URI

    # ── 저장한 기준 ──
    def _dir(self):
        pid = self.api._ed.project.id or "new"
        return os.path.join(self.api._data, "refs", pid)

    def _index(self):
        return os.path.join(self._dir(), "refs.json")

    def list(self):
        try:
            with open(self._index(), encoding="utf-8") as f:
                rows = json.load(f)
        except (OSError, ValueError):
            rows = []
        return [r for r in rows if os.path.exists(os.path.join(self._dir(), r["file"]))]

    def _write(self, rows):
        os.makedirs(self._dir(), exist_ok=True)
        tmp = self._index() + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.replace(tmp, self._index())

    def save(self, t):
        api = self.api
        src = api._frame_src(t)
        if not src:
            raise ValueError("이 자리에는 저장할 화면이 없습니다")
        path, at = src
        with self._lock:
            rows = self.list()
            rid = "r" + str(int(time.time() * 1000)) + uuid.uuid4().hex[:4]
            os.makedirs(self._dir(), exist_ok=True)
            if not _jpeg(path, at, REF_W, os.path.join(self._dir(), rid + ".jpg")):
                raise ValueError("화면을 저장하지 못했습니다")
            c = self._clip_at(t)
            name = self._name(c) if c else ""
            row = {"id": rid, "file": rid + ".jpg", "name": name, "t": t,
                   "label": f"{name} · {tc(t, api._ed.timeline.fps)}" if name else tc(t, api._ed.timeline.fps)}
            rows.append(row)
            while len(rows) > MAX_REFS:                      # 오래된 것부터
                old = rows.pop(0)
                try:
                    os.remove(os.path.join(self._dir(), old["file"]))
                except OSError:
                    pass
            self._write(rows)
        return row

    def delete(self, rid):
        with self._lock:
            rows = self.list()
            keep = [r for r in rows if r["id"] != rid]
            for r in rows:
                if r["id"] == rid:
                    try:
                        os.remove(os.path.join(self._dir(), r["file"]))
                    except OSError:
                        pass
            self._write(keep)

    # ── 한 장 고르기 ──
    def _clips(self):
        """맨 아래 영상 트랙의 클립 (컷 순서)."""
        tl = self.api._ed.timeline
        tr = next((t for t in tl.tracks if t.kind == "video"), None)
        return sorted([c for c in (tr.clips if tr else ()) if c.kind == "media"], key=lambda c: c.start)

    def _clip_at(self, t):
        cs = self._clips()
        return next((c for c in cs if c.start <= t < c.start + c.dur), None) \
            or next((c for c in reversed(cs) if c.start <= t), None)

    def _name(self, c):
        m = self.api._ed.project.media_by_id().get(c.media)
        return os.path.basename(m.path) if m else ""

    def _frame(self, t, width=1280):
        src = self.api._frame_src(t)
        if not src:
            return ""
        path, at = src
        key = (path, round(at * 1000), width)
        if key not in self._mem:
            if len(self._mem) > 60:
                self._mem.clear()
            self._mem[key] = _uri(_jpeg(path, at, width))
        return self._mem[key]

    def _neighbor(self, c, side):
        cs = self._clips()
        if side == "prev":
            return next((x for x in reversed(cs) if x.start + x.dur <= c.start and x.id != c.id), None)
        return next((x for x in cs if x.start >= c.start + c.dur and x.id != c.id), None)

    def _edge(self, ref, c):
        """기준 컷에서 고칠 컷에 가장 가까운 프레임 (앞에 있으면 끝, 뒤에 있으면 처음)."""
        fr = self.api._ed.timeline.frame
        return ref.start + ref.dur - fr if ref.start < c.start else ref.start

    def image(self, ref, t):
        fr = self.api._ed.timeline.frame
        if ref and not ref.startswith(("prev", "next", "match:")):
            row = next((r for r in self.list() if r["id"] == ref), None)
            if not row:
                return {"src": "", "label": "저장한 기준을 찾지 못했습니다", "clip": "", "key": ref}
            with open(os.path.join(self._dir(), row["file"]), "rb") as f:
                return {"src": _uri(f.read()), "label": "저장한 기준 · " + row["label"], "clip": "", "key": ref}
        if ref.startswith("match:"):
            return self._match(ref[6:])
        c = self._clip_at(t)
        if c is None:
            return {"src": "", "label": "영상이 없습니다", "clip": "", "key": ref}
        n = self._neighbor(c, "prev" if ref == "prev" else "next")
        if n is None:
            return {"src": "", "label": "앞 컷이 없습니다" if ref == "prev" else "뒤 컷이 없습니다", "clip": c.id, "key": f"{ref}:{c.id}"}
        tt = n.start + n.dur - fr if ref == "prev" else n.start
        what = "앞 컷 끝" if ref == "prev" else "뒤 컷 처음"
        return {"src": self._frame(tt), "label": f"{what} · {self._name(n)}", "clip": c.id, "t": tt, "key": f"{ref}:{c.id}:{n.id}"}

    def _match(self, clip_id):
        tl = self.api._ed.timeline
        try:
            _, c = tl.find(clip_id)
        except KeyError:
            return {"src": "", "label": "색감을 맞춘 클립이 없습니다", "clip": "", "key": "match:" + clip_id}
        cm = next((x for x in c.fx if x.on and x.kind == "color_match"), None)
        ref = None
        if cm and cm.id == ops.USER_MATCH:                   # 색감만 맞추기: 고른 기준 컷
            src = cm.p.get("src") or {}
            rr = src.get("rr") or [0, 0]
            for x in self._clips():
                if x.media == src.get("ref") and x.src_in < rr[1] and x.src_in + x.dur > rr[0] and x.id != c.id:
                    ref = x
                    break
            if ref is None and src.get("ref"):               # 기준 컷을 타임라인에서 지웠으면 그 소재에서 바로
                m = self.api._ed.project.media_by_id().get(src["ref"])
                if m and os.path.exists(m.path):
                    at = (rr[1] - tl.frame) / TPS
                    key = (m.path, round(at * 1000), 1280)
                    if key not in self._mem:
                        self._mem[key] = _uri(_jpeg(m.path, at, 1280))
                    return {"src": self._mem[key], "label": f"색감 맞춤 기준 · {os.path.basename(m.path)} (타임라인에 없음)",
                            "clip": c.id, "key": f"match:{c.id}:{rr[1]}"}
        if ref is None:                                      # 컷 체크리스트 맞춤 · 그 밖: 앞 컷
            ref = self._neighbor(c, "prev")
        if ref is None:
            return {"src": "", "label": "기준 컷이 없습니다", "clip": c.id, "key": "match:" + clip_id}
        tt = self._edge(ref, c)
        return {"src": self._frame(tt), "label": f"색감 맞춤 기준 · {self._name(ref)}", "clip": c.id, "t": tt,
                "key": f"match:{c.id}:{ref.id}"}

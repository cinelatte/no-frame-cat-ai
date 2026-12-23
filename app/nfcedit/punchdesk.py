"""펀치 인(화면 확대) 일감: 확대한 조각을 뒤에서 만들고, 다 되기 전과 막대를 끄는 동안은 재생 화면에서 바로 확대해 보인다.

- 계산은 nfcore/punch.py 한 곳. 여기서는 조각 목록에 끼우고(weave), 준비된 재료부터 만들고, 얼굴을 찾아 기준점을 정한다.
- 바로 보기(live)는 재생 엔진의 확대·이동 설정을 쓰므로 파일을 만들지 않는다. 자리가 정확한 것은 만들어 둔 조각이다.
"""
from __future__ import annotations

import os

from nfcore import ops, punch
from nfcore.time import TPS

from . import prep

ZOOM = 1.2               # 처음 넣는 배율
LABEL = "펀치 인"


class PunchDesk:
    def __init__(self, api):
        self.api = api
        self.trying = {}         # 끄는 동안 시험해 보는 값 {클립 id: 설정}
        self.shut = 0            # 이 번호까지의 시험 값은 이미 기록함 (늦게 온 요청이 다시 켜지 않게)
        self.want = {}           # 가운데 화면·비교 화면이 각각 필요로 하는 조각
        self.fails = {}

    # ── 재생 목록에 끼우기 ────────────────────────────────
    def weave(self, segs, tl, by, sigs, bypass=False, main=True):
        """확대한 조각으로 바꾼 목록. main: 가운데 화면(바로 보기를 함께 정한다)."""
        root = self.api._cache
        segs, todo, live = punch.apply(tl, segs, sigs, by, prep.view_size(tl.size), bypass=bypass,
                                       cached=lambda k: os.path.exists(prep.render_path(root, k)),
                                       attempt=dict(self.trying) if main else None)
        self.want[main] = set(todo)
        self._queue(todo, tl, by)
        return (segs, live) if main else segs

    def _queue(self, todo, tl, by):
        api, root = self.api, self.api._cache
        for j in api._q.pending():                              # 배율을 바꿔 필요 없어진 것은 그만
            if j.kind == "punch" and not any(j.key in w for w in self.want.values()):
                api._q.cancel(job_id=j.id)
        for k, sp in todo.items():
            if os.path.exists(prep.render_path(root, k)) or self.fails.get(k, 0) >= 2:
                continue
            path = self._base(sp, by)
            if not path:
                continue                                         # 색을 맞춘 화면·24fps 사본이 다 되면 그 위에 만든다
            same = prep._same(by[sp["media"]].size, tl.size)
            near = 10 if abs(sp["near"] - api.pos) < 15 * TPS else 6
            api._q.add("punch", lambda ctx, k=k, sp=sp, path=path, same=same: prep.render_punch(root, k, sp, path, same, tl.fps, ctx),
                       lane="light", prio=near, key=k, label=LABEL)

    def _base(self, sp, by):
        what, ref = sp["base"]
        if what == "cache":
            f = prep.render_path(self.api._cache, ref)
            return f if os.path.exists(f) else None
        m = by.get(ref)
        if m is None or not os.path.exists(m.path):
            return None
        px = prep.proxy_path(self.api._cache, m)
        if prep.needs_conform(m):
            return px if os.path.exists(px) else None
        return px if m.size and m.size[1] > prep.PROXY_H and os.path.exists(px) else m.path      # 1080 이하는 원본에서 (사본보다 선명)

    # ── 끄는 동안 바로 보기 ───────────────────────────────
    def attempt(self, clip_id, p, n):
        """막대·틀을 끄는 동안: 아직 기록하지 않은 값으로 보인다. n: 화면이 매긴 차례."""
        with self.api._lock:
            if n <= self.shut:
                return
            _, c = self.api._ed.timeline.find(clip_id)
            self.trying = {clip_id: ops.punch_params(c, **p)}
        self.api._schedule_reload(0)

    def settle(self, n=None):
        """끌기가 끝남: n번까지의 시험 값을 거둔다."""
        self.shut, self.trying = max(self.shut, n or 0), {}

    # ── 기준점 ───────────────────────────────────────────
    def still(self, clip_id, t=None):
        """그 클립의 확대 전 화면 한 장 → (파일, 초, 소재 시간). t: 타임라인 시간 (클립 밖이면 가운데)."""
        api = self.api
        p = api._ed.project
        by = p.media_by_id()
        _, c = p.timeline.find(clip_id)
        m = by[c.media]
        f = p.timeline.frame
        t = c.src_in + ((t - c.start) if t is not None and c.start <= t < c.end else c.dur // 2)
        t = max(c.src_in, min(t, c.src_in + c.dur - f))
        fx, _ = api._fx_file(clip_id, p.timeline, {x.id: x.sig for x in p.media})
        px = prep.proxy_path(api._cache, m)
        path = fx or (px if os.path.exists(px) else m.path)
        return path, t / TPS, t

    def picture(self, clip_id, t=None):
        from . import media
        path, at, src = self.still(clip_id, t)
        return {"src": media.frame_jpeg(path, at, 640), "at": src}

    def face(self, clip_id, t=None):
        """그 화면에서 가장 큰 얼굴의 가운데 (0~1). 없으면 None."""
        import subprocess
        import numpy as np
        from . import media
        from .outfitdesk import finder
        try:
            fd = finder()
        except ValueError:
            return None
        path, at, _ = self.still(clip_id, t)
        W, H = 960, 540
        r = subprocess.run([media.tools()[0], "-v", "error", "-ss", f"{max(0.0, at):.4f}", "-i", path, "-frames:v", "1", "-vf",
                            prep._fill(W, H), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, **prep.NOWIN)
        if len(r.stdout) < W * H * 3:
            return None
        got = fd.find(np.frombuffer(r.stdout[:W * H * 3], np.uint8).reshape(H, W, 3))
        if not got:
            return None
        L = max(got, key=lambda q: float(np.ptp(q, 0).max()))
        c = (L.min(0) + L.max(0)) / 2
        return [round(float(min(1, max(0, c[0] / W))), 4), round(float(min(1, max(0, c[1] / H))), 4)]

    def spot(self, clip_id, t=None):
        try:
            return self.face(clip_id, t) or [.5, .5]
        except Exception:      # noqa: BLE001  얼굴을 못 찾아도 확대는 된다
            self.api._log.exception("펀치 인 얼굴 찾기 실패")
            return [.5, .5]

    # ── 편집 ─────────────────────────────────────────────
    def add(self, clip_ids, mode="hold", z=ZOOM, at="here"):
        """고른 영상 클립들에 넣는다. 기준점은 클립마다 얼굴(없으면 가운데). at: here(재생 위치, 밖이면 가운데) · first(첫 화면)."""
        api = self.api
        tl = api._ed.timeline
        imgs = {m.id for m in api._ed.project.media if m.kind != "video"}
        rows = []
        for tr, c in tl.clips():
            if c.id in set(clip_ids) and tr.kind == "video" and c.kind == "media" and c.media not in imgs and not tr.lock:
                x, y = self.spot(c.id, c.start if at == "first" else api.pos)
                rows.append(("set_punch", dict(clip_id=c.id, mode=mode, z=z, x=x, y=y)))
        if not rows:
            raise ValueError("확대할 영상 클립을 고르세요")
        with api._lock:
            api._ed.batch(rows, LABEL)
        return len(rows)

    def cut(self, clip_id, t, z=ZOOM):
        """재생 위치에서 나누고 뒤 조각만 확대 (되돌리기 한 번)."""
        api = self.api
        tr, c = api._ed.timeline.find(clip_id)
        if not c.start < t < c.end:
            raise ValueError("재생 위치를 이 클립 안에 두세요")
        x, y = self.spot(clip_id, t)
        with api._lock:
            api._ed.do("cut_punch", clip_id=clip_id, t=t, z=z, x=x, y=y)

"""트림 화면: 컷 앞뒤 화면을 나란히 보며 한 프레임씩 다듬을 때 쓰는 화면들 (중간본 49).

자르는 일은 nfcore/ops.trim_cut. 여기서는 클립의 소재 프레임을 필요한 만큼만 꺼낸다 (트림 화면을 열었을 때만).
색감·옷 색을 맞춘 화면이 있으면 그 화면에서, 펀치 인은 그 배율대로 잘라서 보인다. 컷 연결 처리(모핑 등)는 걸지 않는다.
"""
from __future__ import annotations

import base64
import os
import subprocess
from collections import OrderedDict

from nfcore import punch

from . import media, prep

KEEP = 400            # 기억해 둘 화면 수


class TrimDesk:
    def __init__(self, api):
        self.api = api
        self.kept = OrderedDict()

    def _source(self, clip_id):
        api, p = self.api, self.api._ed.project
        by = p.media_by_id()
        _, c = p.timeline.find(clip_id)
        m = by[c.media]
        fx, _ = api._fx_file(clip_id, p.timeline, {x.id: x.sig for x in p.media})
        px = prep.proxy_path(api._cache, m)
        path = fx or (px if os.path.exists(px) else m.path)
        # 24fps 사본이 아직이면 원본에서 같은 시간의 화면으로
        return c, m, path, prep.needs_conform(m) and path == m.path, p.timeline

    def frames(self, clip_id, first, n, width=200):
        """소재 프레임 first부터 n장 → {프레임 번호: data URI}. 소재 밖은 빠진다."""
        c, m, path, loose, tl = self._source(clip_id)
        f = tl.frame
        width = max(64, min(1920, int(width)))
        a, b = max(0, int(first)), min(int(first) + min(60, int(n)), m.dur // f)
        p = punch.params(c)
        zoom = lambda i: punch.zoom_at(p, i * f) if p else None                      # noqa: E731
        key = lambda i: (path, i, width, zoom(i))                                    # noqa: E731
        want = [i for i in range(a, b) if key(i) not in self.kept]
        while want:
            n = 1
            while n < len(want) and want[n] == want[0] + n and zoom(want[n]) == zoom(want[0]):
                n += 1
            for i, src in zip(want[:n], self._pull(path, want[0], n, width, zoom(want[0]), tl.fps, loose)):
                self.kept[key(i)] = src
            want = want[n:]
        out = {}
        for i in range(a, b):
            if key(i) in self.kept:
                self.kept.move_to_end(key(i))
                out[i] = self.kept[key(i)]
        while len(self.kept) > KEEP:
            self.kept.popitem(last=False)
        return out

    @staticmethod
    def _pull(path, first, n, width, zoom, fps, loose):
        rate = f"{fps[0]}/{fps[1]}"
        at = max(0.0, (first - .4) * fps[1] / fps[0])                               # 반 프레임쯤 앞에서 찾아야 바로 그 프레임이 나온다
        vf = ([f"fps={rate}"] if loose else []) + (["crop=iw/{0}:ih/{0}:(iw-ow)*{1}:(ih-oh)*{2}".format(*zoom)] if zoom and zoom[0] > 1.0001 else [])
        r = subprocess.run([media.tools()[0], "-v", "error", "-ss", f"{at:.5f}", "-i", path, "-an", "-frames:v", str(n), "-vf",
                            ",".join(vf + [f"scale='min({width},iw)':-2:flags=bilinear"]), "-fps_mode", "passthrough", "-q:v", "4",
                            "-f", "image2pipe", "-vcodec", "mjpeg", "-"], capture_output=True, **prep.NOWIN)
        parts = r.stdout.replace(b"\xff\xd9\xff\xd8", b"\xff\xd9\x00SPLIT\x00\xff\xd8").split(b"\x00SPLIT\x00") if r.stdout else []
        return ["data:image/jpeg;base64," + base64.b64encode(x).decode() for x in parts]


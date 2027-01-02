"""그래픽(텍스트·도형·이동 경로)을 움직이는 그림 파일로 (중간본 62).

그리는 일은 화면의 gfx.js가 한다. 여기서는 필요한 그림을 화면에 부탁하고(jobs), 받은 장면들을(put) 투명한 영상(PNG가 든 MOV)으로 묶는다.
재생용 합성(prep.render_comp)과 내보내기가 같은 파일을 쓴다 → 화면에서 본 모습 그대로 나간다.
합성이 끝나기 전에 재생하면 재생기가 frame()으로 그때그때의 그림을 가져가 영상 위에 바로 얹는다 (중간본 63). 그래서 그림은 재생 위치부터 그려 오는 대로 쓴다.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import threading
import time
from collections import OrderedDict

from nfcore import gfx
from nfcore.proc import KW as NOWIN
from nfcore.resolve import cache_key
from nfcore.time import TPS

from . import fontlist, prep
from .media import tools

PNG = b"\x89PNG\r\n\x1a\n"
MAX_PUT = 64 << 20
KEEP = 300 << 20                     # 합성 전에 바로 얹을 그림을 메모리에 들고 있는 한도


def spec_of(c, canvas, fps):
    """클립 → (열쇠, 화면에 부탁할 일). 크기는 미리 보기(1080까지)와 내보내기(원본 크기)가 다르다."""
    f = TPS * fps[1] // fps[0]
    job = {"gfx": gfx.local(c), "dur": c.dur, "n": max(1, c.dur // f), "frame": f, "canvas": list(canvas), "view": list(prep.view_size(canvas))}
    return cache_key("gfx", gfx.VER, job), job


class GfxDesk:
    def __init__(self, api):
        self.api = api
        self.lock = threading.Lock()
        self.want = {}                   # 열쇠 → {"job", "who": {"view", "export"}, "parts": [png], "said"}
        self.bad = {}                    # 그리지 못한 열쇠 → 까닭
        self.got = OrderedDict()         # 다 받은 것: 열쇠 → {"parts", "order", "box"} (재생기가 바로 얹는 데 쓴다)
        self.loading = set()

    def path(self, key):
        return os.path.join(self.api._cache, "gfx", key + ".mov")

    def box(self, key):
        """만들어 둔 그림의 자리 {"x","y","w","h","n"} (화면 픽셀). 아직이면 None."""
        try:
            with open(self.path(key)[:-4] + ".json", encoding="utf-8") as f:
                b = json.load(f)
            return b if os.path.exists(self.path(key)) else None
        except (OSError, ValueError):
            return None

    def ask(self, jobs, who="view", at=None):
        """필요한 그림들 {열쇠: 일}. 전에 부탁했다가 필요 없어진 것은 그만둔다. at: {열쇠: 클립 시작} — 재생 위치에 가까운 것부터 그린다."""
        fresh = False
        with self.lock:
            for k in [k for k, w in self.want.items() if k not in jobs]:
                self.want[k]["who"].discard(who)
                if not self.want[k]["who"]:
                    del self.want[k]
            for k, j in jobs.items():
                if k in self.bad and who == "view":
                    continue
                if k not in self.want:
                    self.want[k] = {"job": j, "who": {who}, "parts": []}
                    fresh = True
                else:
                    self.want[k]["who"].add(who)
                if at and k in at:
                    self.want[k]["at"] = at[k]
        if fresh:
            self.api._notify({"type": "gfx"})

    def jobs(self):
        pos, out = self.api.pos, []
        with self.lock:
            for k, w in self.want.items():
                i, n = (pos - w.get("at", pos)) // w["job"]["frame"], w["job"]["n"]
                out.append((0 if 0 <= i < n else 1, abs(i), {"key": k, **w["job"], "from": max(0, min(n - 1, i)) if 0 <= i < n else 0}))
        return [j for _, _, j in sorted(out, key=lambda x: x[:2])]

    def put(self, key, frames, order=None, box=None, error=None, done=True):
        """그린 장면들 (base64 PNG, 서로 다른 것만). order: 장마다 몇 번째 그림인지 (아직 안 그린 장은 -1). done: 다 그렸는지."""
        with self.lock:
            w = self.want.get(key)
        if not w:
            return {"stop": True}
        if error:
            self.api._log.error("그래픽 그리기 실패: %s", str(error)[:400])
            with self.lock:
                self.bad[key] = str(error)[:200]
                self.want.pop(key, None)
            self.api._notify({"type": "error", "text": "그래픽을 그리지 못했습니다: " + str(error)[:120]})
            return {"stop": True}
        for s in frames or ():
            if len(s) > MAX_PUT:
                raise ValueError("그림이 너무 큽니다")
            b = base64.b64decode(s.split(",")[-1])
            if not b.startswith(PNG):
                raise ValueError("그림이 아닙니다")
            w["parts"].append(b)
        if order is not None and box:
            w["box"] = {k: int(box[k]) for k in ("x", "y", "w", "h")}
            w["order"] = [int(i) for i in order]                     # 그림을 받은 뒤에 (재생기가 다른 줄에서 읽는다)
        if order is None or not done:
            return {}
        self._pack(key, w, w["order"], box)
        with self.lock:
            self.want.pop(key, None)
            self._keep(key, w["parts"], w["order"], w["box"])
        self.api._schedule_reload(bg=True)
        return {"done": True}

    def _keep(self, key, parts, order, box):
        """(잠근 채로) 다 받은 그림을 들고 있는다. 많아지면 오래된 것부터 버린다."""
        self.got[key] = {"parts": parts, "order": order, "box": box}
        self.got.move_to_end(key)
        while len(self.got) > 1 and sum(len(b) for g in self.got.values() for b in g["parts"]) > KEEP:
            self.got.popitem(last=False)

    def frame(self, key, i):
        """재생기: i번째 장의 그림 (이름, PNG, 자리). 아직 안 그렸으면 None."""
        with self.lock:
            w = self.got.get(key) or self.want.get(key)
            if key in self.got:
                self.got.move_to_end(key)
        if not w:
            if key not in self.loading and self.box(key):            # 전에 만들어 둔 것: 파일에서 꺼낸다
                self.loading.add(key)
                threading.Thread(target=self._load, args=(key,), daemon=True, name="gfxload").start()
            return None
        order, box = w.get("order"), w.get("box")
        if not order or not box:
            return None
        j = order[max(0, min(len(order) - 1, i))]
        return None if j < 0 else ((key, j), w["parts"][j], box)

    def _load(self, key):
        try:
            b = self.box(key)
            r = subprocess.run([tools()[0], "-v", "error", "-i", self.path(key), "-c:v", "copy", "-f", "image2pipe", "-"], capture_output=True, **NOWIN)
            data, at, parts, order = r.stdout, 0, [], []
            while data[at:at + 8] == PNG:
                p = at + 8
                while True:                                          # 조각(길이·이름·내용·검사)마다 건너뛰어 IEND까지
                    n, kind = int.from_bytes(data[p:p + 4], "big"), data[p + 4:p + 8]
                    p += 12 + n
                    if kind == b"IEND" or p >= len(data):
                        break
                one = data[at:p]
                if not parts or parts[-1] != one:
                    parts.append(one)
                order.append(len(parts) - 1)
                at = p
            if order:
                with self.lock:
                    self._keep(key, parts, order, b)
        except Exception:      # noqa: BLE001  바로 얹기가 안 되면 합성본을 기다리면 된다
            self.api._log.exception("만들어 둔 그래픽 꺼내기 실패")
        finally:
            self.loading.discard(key)

    def _pack(self, key, w, order, box):
        n, parts = w["job"]["n"], w["parts"]
        if len(order) != n or not parts or max(order) >= len(parts) or min(order) < 0:
            raise ValueError("그림 수가 맞지 않습니다")
        out = self.path(key)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        part = out + f".{threading.get_ident()}.part.mov"
        rate = f"{TPS}/{w['job']['frame']}"
        p = subprocess.Popen([tools()[0], "-v", "error", "-y", "-f", "image2pipe", "-c:v", "png", "-framerate", rate, "-i", "-", "-c:v", "copy", part],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **NOWIN)
        err = []
        t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
        t.start()
        try:
            for i in order:
                p.stdin.write(parts[i])
            p.stdin.close()
        except OSError:
            pass
        p.wait()
        t.join(5)
        if p.returncode or not os.path.exists(part):
            raise RuntimeError("그래픽 그림을 묶지 못했습니다: " + b"".join(err).decode("utf-8", "replace")[-300:])
        b = {k: int(box[k]) for k in ("x", "y", "w", "h")}
        with open(out[:-4] + ".json", "w", encoding="utf-8") as f:
            json.dump({**b, "n": n}, f)
        os.replace(part, out)

    def wait(self, ctx, jobs, say=lambda left: None):
        """내보내기: 그림이 다 올 때까지 기다린다."""
        need = {k: j for k, j in jobs.items() if not self.box(k)}
        for k in need:
            self.bad.pop(k, None)
        self.ask(need, "export")
        t0, last = time.time(), (len(need), 0)
        try:
            while True:
                left = [k for k in need if not self.box(k)]
                if not left:
                    return
                bad = next((self.bad[k] for k in left if k in self.bad), None)
                if bad:
                    raise RuntimeError("그래픽을 그리지 못했습니다: " + bad)
                with self.lock:
                    now = (len(left), sum(len(w["parts"]) for w in self.want.values()))
                if now != last:
                    t0, last = time.time(), now
                elif time.time() - t0 > 180:
                    raise RuntimeError("그래픽을 그리는 화면이 답하지 않습니다")
                say(len(left))
                for _ in range(10):
                    ctx.check()
                    time.sleep(.05)
                if time.time() - t0 > 3:
                    self.api._notify({"type": "gfx"})              # 알림을 놓쳤을 때
        finally:
            self.ask({}, "export")

    def fonts(self):
        return fontlist.families()

"""애매한 이음새는 후보를 짧은 영상으로 보여 주고 고르게 하고, 고른 답을 남긴다 (중간본 57).

- 방법을 시험할 때 이어 본 화면을 작은 영상으로 남겨 둔다 (캐시 seam/pv). 확실한 자리는 자동으로 하고, 애매할 때만 묻는다.
- 애매함: 점수와 검사가 서로 다르게 나왔거나, 아주 매끄럽지는 않은데 점수가 비슷한 다른 방법이 있거나, 통과한 방법은 없지만 거의 된 것이 있을 때.
- 고른 것·되돌린 것·바꾼 것·느낌은 자료 폴더 labels/picks.jsonl 에 한 줄씩, 그때 본 영상은 labels/seams 에 남긴다.
  '이음새 화면 + 잰 값 + 사용자의 답'이 한 벌이라 나중에 자연스러움을 가리는 눈을 가르치는 데 그대로 쓸 수 있다. 모두 이 PC 안에만 있다.
"""
import base64
import json
import os
import shutil
import subprocess
import threading
import time

import cv2
import numpy as np

from . import prep
from . import seamwork as sw

PV_W = 960               # 미리 보기 영상의 긴 변
MAX = 3                  # 보여 줄 후보 수
CLEAN = 1.0              # 점수가 이 아래이고 검사를 통과하면 더 묻지 않는다
NEAR = 0.4               # 이만큼 안의 점수 차이는 '비슷함'
GAP = 0.8                # 검사는 못 넘었지만 점수는 이만큼 넘게 더 좋으면 '서로 다름'
PEAK, SPIKE = 2.2, 6.0   # 그런 후보라도 컷 순간 변화가 이보다 크면 보여 주지 않는다 (눈에 띄게 튐)
KEEP = 400               # 남겨 둘 기록 영상 묶음 수
EASY = {"cut": "바로 붙이기", "dissolve": "짧게 섞기", "morph": "모양을 옮겨 잇기", "overlap": "천천히 겹치기", "plain": "그냥 붙이기", "hardcut": "색만 맞춰 붙이기", "shot": "장면이 바뀌는 자리에서 잇기"}

MIX = ("shot", "cut", "dissolve", "morph", "overlap")


class Tape:
    """이어 본 화면들을 작은 영상 파일로 (창이 트는 형식)."""

    def __init__(self, out, W, H):
        from . import media, takedesk
        k = PV_W / max(W, H)
        k = min(1.0, k)
        self.size = max(2, int(round(W * k / 2)) * 2), max(2, int(round(H * k / 2)) * 2)
        self.out, self.tmp = out, out + ".part" + takedesk.PLAY_EXT
        os.makedirs(os.path.dirname(out), exist_ok=True)
        args = takedesk.PLAY
        i = args.index("-c:a") if "-c:a" in args else len(args)
        self.p = subprocess.Popen([media.tools()[0], "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "%dx%d" % self.size,
                                   "-r", str(sw.FPS), "-i", "-", "-an", *args[:i], *[x for x in args[i:] if x in ("-movflags", "+faststart")], self.tmp],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **prep.NOWIN)

    def write(self, frames):
        try:
            for f in frames:
                self.p.stdin.write(np.ascontiguousarray(cv2.resize(f, self.size, interpolation=cv2.INTER_AREA)).tobytes())
            self.p.stdin.close()
            ok = self.p.wait() == 0
        except OSError:
            ok = False
            self.p.kill()
            self.p.wait()
        if ok:
            os.replace(self.tmp, self.out)
        elif os.path.exists(self.tmp):
            os.remove(self.tmp)
        return ok


def make(out, frames):
    """미리 보기 영상을 만든다. 못 만들어도 컷 연결은 그대로 하므로 되는지만 돌려준다."""
    try:
        return Tape(out, frames[0].shape[1], frames[0].shape[0]).write(frames)
    except Exception:      # noqa: BLE001
        return False


# ── 애매한지 가리기 ───────────────────────────────────────

def _ok(v):
    return bool((v.get("check") or {}).get("pass", True))


def _spot(v):
    p = v["dec"]
    return p["a_end"], p["b_start"]


def _soft(v):
    """검사는 못 넘었지만 눈으로 보면 괜찮을 수도 있는 후보인지."""
    c = v.get("check") or {}
    return v["key"] == "cut" and not c.get("ghost") and not c.get("err") and c.get("peak", 9) <= PEAK and c.get("spike", 9) <= SPIKE


def judge(variants, methods, kind=None):
    """→ (까닭 또는 "", 보여 줄 방법 번호들[추천이 맨 앞]). 까닭: differ 점수와 검사가 다름 · close 비슷함 · almost 통과한 것이 없지만 거의 됨"""
    if not methods or (kind or {}).get("hardcut"):
        return "", []
    vs = [(m["vi"], variants[m["vi"]]) for m in methods]
    top_i, top = vs[0]
    mix = [(i, v) for i, v in vs if v["key"] in MIX]
    s = lambda v: v["score"]["total"]      # noqa: E731
    good = [(i, v) for i, v in mix if _ok(v)]
    soft = sorted([(i, v) for i, v in mix if not _ok(v) and _soft(v)], key=lambda x: s(x[1]))
    why = ""
    if _ok(top) and top["key"] in MIX:
        if soft and s(soft[0][1]) <= s(top) - GAP:
            why = "differ"
        elif top.get("more") and any(not v.get("more") and s(v) <= s(top) + 0.3 for _, v in soft):
            why = "close"                    # 덜 자르는 자리가 거의 같은 점수인데 검사만 살짝 못 넘음
        elif s(top) >= CLEAN and any(s(v) - s(top) <= NEAR and v["key"] != top["key"] for i, v in good):
            why = "close"
    elif not good and soft and s(soft[0][1]) < 1.5:
        why = "almost"
    first = [(top_i, top)] if _ok(top) and top["key"] != "plain" else []
    rest = [x for x in (soft[:1] if why in ("differ", "almost") or top.get("more") else []) + good + soft if x[0] != (first[0][0] if first else None)]
    out, seen = [], set()
    for strict in (True, False):               # 방법이 서로 다른 것부터, 모자라면 자르는 자리가 다른 것도
        for i, v in first + rest:
            k = v["key"] if strict else (v["key"], _spot(v))
            if len(out) >= MAX or i in out or k in seen or (v["key"], _spot(v)) in seen:
                continue
            if out and s(v) > s(variants[out[0]]) + 2.0:          # 크게 못한 것은 보여 주지 않는다
                continue
            out.append(i)
            seen |= {v["key"], (v["key"], _spot(v))}
        seen = {x for x in seen if isinstance(x, tuple)}
    return why, out


def fill(show, variants, methods, has, kind=None):
    """사용자가 직접 눌러 볼 때: 보여 줄 것이 3개가 안 되면 시험한 다른 방법으로 채운다 (못한 까닭은 note가 붙인다)."""
    if (kind or {}).get("hardcut"):
        return show
    out = list(show)
    for strict in (True, False):               # 방법이 다른 것부터, 모자라면 자르는 자리가 다른 것
        for m in methods:
            i = m["vi"]
            v = variants[i]
            if len(out) >= MAX or i in out or not has(i):
                continue
            if any((variants[j]["key"] == v["key"]) if strict else (variants[j]["key"], _spot(variants[j])) == (v["key"], _spot(v)) for j in out):
                continue
            if v["key"] == "plain" and any(variants[j]["key"] == "hardcut" for j in out):
                continue                       # 색만 맞춘 것과 거의 같은 화면
            out.append(i)
    return out


SAY = {"differ": "점수로는 뚜렷이 갈리지 않는 자리입니다. 이어 보고 더 자연스러운 쪽을 골라 주세요.",
       "close": "비슷하게 나온 방법이 있는 자리입니다. 이어 보고 더 자연스러운 쪽을 골라 주세요.",
       "almost": "완전히 깔끔한 방법은 찾지 못해 지금은 그냥 붙여 두었습니다. 아래에서 괜찮은 것이 있으면 골라 주세요.",
       "": "시험해 본 방법들입니다. 이어 보고 바꿀 수 있습니다."}


def where(v, ar, br):
    """어디를 얼마나 자르는지."""
    a, b = (ar[1] - v["dec"]["a_end"]) / sw.TPS, (v["dec"]["b_start"] - br[0]) / sw.TPS
    t = [f"앞 영상 끝 {a:.2f}초" if a > .01 else "", f"뒤 영상 앞 {b:.2f}초" if b > .01 else ""]
    return ", ".join(x for x in t if x) + "를 자름" if any(t) else "자르지 않음"


def note(v, best=None):
    """후보 한 줄 설명 (사용자 말로). best: 추천한 것 (많이 못하면 그렇다고 적는다)."""
    f = v["dec"]
    n = (v.get("ghost") or {}).get("n") or 0
    c = v.get("check") or {}
    t = {"shot": "되풀이된 부분을 빼고 화면이 바뀌는 자리에서 이음 (섞지 않음)", "hardcut": "자르지 않고 색만 맞춰 붙임", "plain": "아무 처리 없이 붙임",
         "cut": "섞지 않고 이 자리에서 잘라 붙임", "dissolve": f"{max(n, 2)}장 동안 살짝 섞음", "morph": f"{max(n, 2)}장 동안 모양을 옮김",
         "overlap": f"{f['pre'] // sw.FRAME + 1 if not n else n}장 동안 겹쳐 넘김"}.get(v["key"], "")
    if v["key"] == "shot":
        if not (v.get("shot") or {}).get("still", True):
            t += " · 빼는 부분에 새로운 동작이 있음"
    elif c.get("ghost"):
        t += " · 두 겹으로 비침"
    elif not _ok(v):
        t += " · 컷 순간이 튀어 보임" if c.get("peak", 0) > PEAK or c.get("spike", 0) > SPIKE or v["score"]["total"] > 5 else " · 컷 순간이 조금 튈 수 있음"
    if (v.get("drift") or {}).get("pen", 0) >= .5:
        t += " · 카메라가 저절로 움직이는 것처럼 보임"
    if v.get("spoken"):
        t += " · 말소리가 잘림" if v["key"] == "shot" else " · 말소리가 조금 잘림"
    if best and best is not v and _ok(best) and v["score"]["total"] > best["score"]["total"] + 2:
        t += " · 추천보다 많이 어색함"
    return t


# ── 기록 (보고 지우고 꺼내는 것은 records.py) ─────────────
def method_rows(res):
    """시험한 방법마다 남길 것: 점수·검사·두 겹·한 군데 튐·자른 자리."""
    return [{"vi": i, "key": v["key"], "pick": v.get("pick"), "label": v["label"], "score": v["score"], "check": v.get("check"),
             "ghost": v.get("ghost"), "jump": v.get("jump"), "drift": v.get("drift"), "spoken": bool(v.get("spoken")), "a_end": v["dec"]["a_end"], "b_start": v["dec"]["b_start"], "pre": v["dec"]["pre"], "post": v["dec"]["post"],
             "at": v.get("at"), "info": {k: (v["dec"].get("info") or {}).get(k) for k in ("shape_px", "ghost_px", "move_px", "speed", "follow", "sharp")}}
            for i, v in enumerate(res.get("variants") or [])]


class Notes:
    """고른 것·되돌린 것·바꾼 것을 남긴다 (자료 폴더 labels, 이 PC 안에만)."""

    def __init__(self, data):
        self.dir = os.path.join(data, "labels")
        self.lock = threading.Lock()

    def add(self, what, ver, sigs, names, orig, res, vi, rec=None, shown=(), before=None, clips=None, **more):
        """what: pick 후보를 보고 고름 · keep 보고 그대로 둠 · change 패널에서 바꿈 · undo 되돌림 · good/bad 느낌.
        vi: 고른(되돌린) 방법 번호, rec: 추천이던 번호, shown: 보여 준 번호들, clips: {번호: 미리 보기 파일}"""
        t = time.strftime("%Y%m%d-%H%M%S")
        keep = ("cands", "kind", "sync", "n", "scene")
        row = {"t": t, "what": what, "ver": ver, "sigs": sigs, "names": names, "orig": orig, "vi": vi, "rec": rec, "shown": list(shown), "before": before,
               "seen": {k: res.get(k) for k in keep}, **more,
               "methods": method_rows(res)}
        with self.lock:
            os.makedirs(self.dir, exist_ok=True)
            want = {i for i in [vi, rec, *shown] if i is not None}
            files = {i: p for i, p in (clips or {}).items() if i in want and os.path.exists(p)}
            if files:
                d, n = os.path.join(self.dir, "seams", t), 1
                while os.path.exists(d):
                    n += 1
                    d = os.path.join(self.dir, "seams", f"{t}-{n}")
                os.makedirs(d)
                for i, p in files.items():
                    shutil.copyfile(p, os.path.join(d, f"{i}{os.path.splitext(p)[1]}"))
                row["clips"] = os.path.basename(d)
                self._trim()
            with open(os.path.join(self.dir, "picks.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(sw._clean(row), ensure_ascii=False) + "\n")
        return row

    def _trim(self):
        """오래된 기록 영상은 치운다 (기록 글은 그대로)."""
        root = os.path.join(self.dir, "seams")
        for n in sorted(os.listdir(root))[:-KEEP]:
            shutil.rmtree(os.path.join(root, n), ignore_errors=True)


def load(path):
    from . import takedesk
    with open(path, "rb") as f:
        return f"data:{takedesk.PLAY_TYPE};base64," + base64.b64encode(f.read()).decode("ascii")

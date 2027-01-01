"""NFC 밖에서 만든 컷의 프롬프트와 첨부를 Higgsfield 생성 기록에서 찾는다 (중간본 60-1, 60-2). 크레딧은 들지 않는다.

공식 CLI의 `generate list`와 `generate get`만 쓴다. 영상 파일은 보내지 않는다. 짝짓는 순서 (모두 저절로):
1. 파일 이름에 작업 번호가 있으면(hf_날짜_시각_번호.mp4) 그 작업을 바로 연다. 오래된 것도 된다.
2. 이름을 바꿨으면 최근 100개에서 파일 크기가 1바이트까지 같은 것 → 없으면 처음부터 끝까지 화면이 같은 것(키우거나 다시 압축한 파일).
3. 없으면 전에 받아 쌓아 둔 것, 그다음 공식 연결(hfmcp)로 파일의 날짜부터 거슬러 올라가며 전체 기록. CLI의 목록은 100개가 끝이고 다음 쪽이 없다(사용자의 PC에서 확인).
4. 업스케일한 기록처럼 프롬프트가 없으면, 그 기록이 재료로 쓴 영상의 작업을 연다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

from . import hfcli, media, prep

STEP = 100                           # CLI가 한 번에 주는 최근 기록의 수
KEEP = 5000                          # PC에 쌓아 두는 기록 수
LOOKS = 12                           # 처음부터 끝까지 견주는 화면 수
SAME, LOW = .985, .9                 # 거의 모든 화면이 SAME 이상, 가장 다른 화면도 LOW 이상이면 같은 영상
BY = {"id": "파일 이름의 작업 번호", "bytes": "파일 크기가 똑같은 기록", "look": "처음부터 끝까지 화면이 같은 기록"}
_len = {}                            # 주소 → 파일 크기 (이번에 켠 동안)


def _first(d, keys, kind=str):
    for src in (d, d.get("params"), d.get("result"), d.get("results")):
        for k in keys if isinstance(src, dict) else ():
            v = src.get(k)
            if isinstance(v, kind) and not isinstance(v, bool) and v != "":
                return v
    return None


def _when(v):
    try:
        if isinstance(v, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(v)):
            v = float(v)
            return v / 1000 if v > 1e11 else v
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError):
        return 0.0


def record(d):
    """CLI가 준 작업 하나 → {id, url, small, prompt, cut, at, model, dur} 또는 None."""
    if isinstance(d, dict) and isinstance(d.get("job"), dict):
        d = d["job"]
    if not isinstance(d, dict) or not isinstance(d.get("id") or d.get("job_id"), str):
        return None
    url = _first(d, ("result_url", "video_url", "url")) or ""
    small = _first(d, ("min_result_url",)) or ""
    dur = _first(d, ("duration",), (int, float, str))
    try:
        dur = float(dur)
    except (TypeError, ValueError):
        dur = 0.0
    return {"id": d.get("id") or d.get("job_id"), "url": url if hfcli.good_url(url) else "", "small": small if hfcli.good_url(small) else "", "prompt": (_first(d, ("prompt",)) or "").strip(),
            "cut": any(isinstance(x, dict) and x.get("prompt_truncated") for x in (d, d.get("params"), d.get("result"))), "at": _when(d.get("created_at") or 0), "dur": dur,
            "model": str(_first(d, ("display_name", "model", "job_set_type", "job_type")) or "")}


def raw(job, log=None):
    d = hfcli.js(hfcli.run(["generate", "get", job, "--json"], 30, log))
    d = d[0] if isinstance(d, list) and d else d
    return d["job"] if isinstance(d, dict) and isinstance(d.get("job"), dict) else d


def history(n, log=None):
    """최근에 만든 영상 n개 (새것부터)."""
    d = hfcli.js(hfcli.run(["generate", "list", "--video", "--size", str(n), "--json"], 60, log))
    rows = d if isinstance(d, list) else next((v for _k, v in hfcli._walk(d) if isinstance(v, list)), []) if d else []
    return [r for r in map(record, rows) if r]


def medias(d):
    """작업에 쓴 첨부 {"image": [{url, id}], "video": …, "audio": …} — 넣은 차례대로. 모양을 정확히 모르므로 이름과 주소로 읽는다."""
    out, seen = {"image": [], "video": [], "audio": []}, set()

    def kind_of(*names):
        for x in names:
            m = re.search(r"image|photo|picture|video|audio|voice|sound", str(x or "").lower())
            if m:
                return {"photo": "image", "picture": "image", "voice": "audio", "sound": "audio"}.get(m[0], m[0])
        return ""

    def leaf(v):
        """{url, id, 종류를 말하는 글}"""
        if isinstance(v, str):
            return {"url": v if hfcli.good_url(v) else "", "id": v if hfcli.UUID.fullmatch(v) else "", "say": []}
        got = {"url": "", "id": "", "say": []}
        for k, x in v.items():
            if isinstance(x, dict):
                q = leaf(x)
                got = {"url": got["url"] or q["url"], "id": got["id"] or q["id"], "say": got["say"] + q["say"] + [k]}
            elif isinstance(x, str):
                if hfcli.good_url(x) and not re.search("thumb|preview|min_|poster", k):
                    got["url"] = got["url"] or x
                elif hfcli.UUID.fullmatch(x) and re.search("id$|value", k):
                    got["id"] = got["id"] or x
                elif re.search("type|kind|role", k):
                    got["say"].append(x)
        return got

    def take(v, hint):
        q = leaf(v)
        ext = os.path.splitext(q["url"].split("?")[0])[1].lower()
        kind = kind_of(*q["say"], hint, {".mp4": "video", ".mov": "video", ".webm": "video", ".mp3": "audio", ".wav": "audio", ".m4a": "audio"}.get(ext, "image" if ext in (".png", ".jpg", ".jpeg", ".webp") else ""))
        mark = q["id"] or q["url"]
        if kind and mark and not {q["id"], q["url"]} & seen:
            seen.update(x for x in (q["id"], q["url"]) if x)
            out[kind].append({"url": q["url"], "id": q["id"]})
    for k, v in ((d or {}).get("params") or {}).items():
        if re.search("image|video|audio|media|reference|input", k) and isinstance(v, (list, dict, str)):
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, (dict, str)):
                    take(x, k)
    return out


def shape(d):
    """기록의 모양만 (값 없이) — 읽지 못했을 때 고칠 수 있게 기록에 남긴다."""
    p = (d or {}).get("params") or {}
    return ", ".join(k + ("[" + "·".join(sorted(v[0]))[:120] + "]" if isinstance(v, list) and v and isinstance(v[0], dict) else "[]" if isinstance(v, list) else "") for k, v in sorted(p.items()))[:700]


def size_of(url):
    """받지 않고 파일 크기만 (모르면 0)."""
    if url not in _len:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": "NoFrameCat"}), timeout=8) as r:
                _len[url] = int(r.headers.get("Content-Length") or 0)
        except (OSError, ValueError):
            return 0
    return _len[url]


def _eye(src, t):
    """t초의 작은 회색 화면 (주소도 된다)."""
    w, h = 160, 90
    try:
        r = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-ss", f"{max(0, t):.3f}", "-i", src, "-an", "-vf", f"scale={w}:{h}:flags=area,format=gray", "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=20, **prep.NOWIN)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return np.frombuffer(r.stdout, np.uint8).astype(float) if len(r.stdout) == w * h else None


def alike(a, b):
    """같은 때의 화면 묶음 둘이 같은 영상인지 → (열에 여덟은 이만큼 같음, 가장 다른 곳). 밝기·색·크기를 만진 것은 같게 본다."""
    q = []
    for x, y in zip(a, b):
        if x is None or y is None:
            q.append(0.0)
        elif x.std() < 2 and y.std() < 2:                           # 둘 다 검은 화면: 견줄 것이 없다
            continue
        else:
            q.append(float(np.corrcoef(x, y)[0, 1]) if min(x.std(), y.std()) > .5 else 0.0)
    return (sorted(q)[len(q) // 5], min(q)) if len(q) >= max(1, len(a) // 4) else (0.0, 0.0)


class Store:
    """받은 기록을 PC에 쌓아 둔다: 지금의 최근 컷이 나중에 한도 밖으로 밀려나도 찾을 수 있게."""

    def __init__(self, path=""):
        self.path, self.d = path, {}
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            pass

    def add(self, rows):
        for r in rows:
            was = self.d.get(r["id"]) or {}
            self.d[r["id"]] = {**was, **{k: v for k, v in r.items() if v or k not in was}}

    def save(self):
        if not self.path:
            return
        keep = sorted(self.d.values(), key=lambda r: -r["at"])[:KEEP]
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({r["id"]: r for r in keep}, f, ensure_ascii=False)
        os.replace(self.path + ".tmp", self.path)


def _source(d, skip):
    """이 작업이 재료로 쓴 영상을 만든 작업의 번호들 (주소의 파일 이름이나 첨부의 번호에서)."""
    out = []
    for x in medias(d)["video"]:
        name = hfcli.UUID.findall(x["url"].split("?")[0].rsplit("/", 1)[-1])
        out += [v for v in name + [x["id"]] if v and v not in skip and v not in out]
    return out[:4]


def _pick(hits, log, deep=3):
    """화면이 같은 기록들 가운데 원래 프롬프트가 있는 것. 업스케일한 기록에는 없으므로 그 바탕이 된 작업을 따라간다."""
    best, more, been = None, [], {r["id"] for r in hits}
    for r in hits:
        try:
            d = raw(r["id"], log)
            x = record(d)
        except hfcli.HfError as e:
            if e.code in ("login", "none", "workspace"):
                raise
            d, x = None, None
        if not x or len(x["prompt"]) < len(r["prompt"]):
            x = dict(r, prompt="" if r["cut"] else r["prompt"])      # 전문을 받지 못하면 잘린 글은 쓰지 않는다
        if x["prompt"]:
            got = dict(x, model=x["model"] or r["model"], at=x["at"] or r["at"], medias=medias(d), shape=shape(d))
            if best is None or sum(map(len, got["medias"].values())) > sum(map(len, best["medias"].values())):
                best = got
        elif d and deep:
            more += [{"id": v, "prompt": "", "cut": False, "model": "", "at": 0} for v in _source(d, been)]
    if best is None and more:
        best = _pick(more, log, deep - 1)
        if log:
            log.info("생성 기록 찾기: 프롬프트가 없는 기록(업스케일)이라 바탕이 된 작업 %d개를 엶 · %s", len(more), "찾음" if best else "없음")
    return best


def find(path, dur, store=None, log=None, tell=None, stop=None, past=None):
    """path(길이 dur초)를 만든 기록 → {prompt, model, at, by, medias} 또는 {"miss": 살펴본 수}. 불러온 영상과 화면이 같은 생성 영상은 하나뿐이므로 그것을 찾으면 끝이다.
    tell(살펴본 수, 모두): 창에 알림 (모두는 화면을 견줄 때만). stop(): 사용자가 그만 찾기를 눌렀는지. past(시각): 그보다 앞에 만든 기록 한 쪽 (hfmcp.Link.page, 로그인했을 때만)."""
    store, seen, tell, stop = store or Store(), set(), tell or (lambda n, of=0: None), stop or (lambda: False)
    m = hfcli.UUID.search(os.path.basename(path))

    def done(hits, by):
        hit = _pick(hits, log) if hits else None
        if hit and log:
            log.info("생성 기록 찾기: %s · 살펴본 기록 %d개 · 첨부 %s · 기록의 모양 %s", BY[by], len(seen), {k: len(v) for k, v in hit["medias"].items()}, hit["shape"])
        return hit and {"prompt": hit["prompt"], "model": hit["model"], "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(hit["at"])) if hit["at"] else "", "by": by, "medias": hit["medias"]}
    if m:
        try:
            got = done([{"id": m[0], "prompt": "", "cut": False, "model": "", "at": 0}], "id")
        except hfcli.HfError as e:
            if e.code != "bad":
                raise
            got = None
        if got:
            return got
    size = os.path.getsize(path)
    at = [dur * (.04 + .92 * k / (LOOKS - 1)) for k in range(LOOKS)]
    mine = []

    def among(rows, look=True):
        """이 기록들 가운데 같은 영상. look=False면 파일 크기만 보고 화면은 미룬다."""
        new = [r for r in rows if r["id"] not in seen and (r["small"] or r["url"])]
        seen.update(r["id"] for r in rows)
        tell(len(seen))
        new = [r for r in new if not r["dur"] or abs(r["dur"] - dur) < 1.01]
        with ThreadPoolExecutor(8) as ex:
            for r, n in zip(new, ex.map(lambda r: r.get("n") or size_of(r["url"]) if r["url"] else 0, new)):
                r["n"] = n
        store.add(new)
        same = [r for r in new if r["n"] == size]
        got = done(same, "bytes")
        if got or stop():
            return got
        return eyes(new) if look else later.extend(new)

    def eyes(new):
        """처음부터 끝까지 화면이 같은 영상."""
        if not mine:
            mine.extend(_eye(path, t) for t in at)
        mid = LOOKS // 2
        src = lambda r: r["small"] or r["url"]                                          # noqa: E731
        with ThreadPoolExecutor(8) as ex:                           # 가운데 한 장으로 거르고, 남은 것만 처음부터 끝까지
            near = [r for r, f in zip(new, ex.map(lambda r: None if stop() else _eye(src(r), at[mid]), new)) if f is not None and mine[mid] is not None and (alike([mine[mid]], [f])[0] > LOW or mine[mid].std() < 2)]
            hits, top = [], 0.0
            for r in near:
                lo, worst = alike(mine, list(ex.map(lambda t, r=r: _eye(src(r), t), at)))
                top = max(top, lo)
                if lo >= SAME and worst >= LOW:
                    hits.append(r)
        if log and new:
            log.info("생성 기록 찾기: 길이가 맞는 %d개 가운데 %d개를 끝까지 견줌, 가장 같은 값 %.3f", len(new), len(near), top)
        return done(hits, "look")

    got, deep, later, pages = None, False, [], 0
    try:
        for n in () if stop() else (STEP, 50, 20):                  # 최근 것: CLI. 이보다 많이는 받지 못한다
            try:
                rows = history(n, log)
            except hfcli.HfError as e:
                if e.code != "bad":
                    raise
                if n == 20 and not store.d and not past:
                    raise
                continue
            store.add(rows)
            got = among(rows)
            break
        if not got and not stop():                                  # 전에 받아 쌓아 둔 것
            got = among([r for r in store.d.values() if r["id"] not in seen])
        if not got and past and not stop():                         # 오래된 것: 공식 연결. 파일의 날짜부터 거슬러 올라간 다음, 그 뒤에 만든 것
            day = min(time.time(), os.path.getmtime(path) + 86400)
            for when, end in ((day, 0), (time.time() + 60, day)):
                while when and when > end and not got and not stop():
                    rows, nxt = past(when)
                    store.add(rows)
                    got = among(rows, pages < 2)                    # 가까운 두 쪽은 화면까지, 그 앞은 빠른 것(크기)부터 끝까지
                    pages += 1
                    when = nxt if nxt and nxt < when else None
            for k in range(0, len(later), 40):
                if got or stop():
                    break
                tell(k, len(later))
                got = eyes(later[k:k + 40])
            deep = not got and not stop()
    finally:
        store.save()
    if log and not got:
        log.info("생성 기록 찾기: 없음 (살펴본 기록 %d개 · %s)%s", len(seen), "전체" if deep else "최근 것만", " · 그만 찾기" if stop() else "")
    return got or {"miss": len(seen), "stopped": bool(stop()), "deep": deep}


def fetch(url, folder):
    """첨부 하나를 받아 둔다 → 경로. 같은 주소는 한 번만."""
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    out = os.path.join(folder, hashlib.sha1(url.encode()).hexdigest()[:16] + (ext if re.fullmatch(r"\.[a-z0-9]{2,4}", ext) else ".png"))
    if not os.path.exists(out):
        hfcli.download(url, out)
    return out

"""NFC 밖에서 만든 컷의 프롬프트를 Higgsfield 생성 기록에서 찾는다 (중간본 60-1). 크레딧은 들지 않는다.

공식 CLI의 `generate list`(최근 것만)와 `generate get`만 쓴다. 영상 파일은 보내지 않는다. 짝짓는 순서:
1. 파일 이름에 작업 번호가 있으면(hf_날짜_시각_번호.mp4, 웹에서 받은 이름 그대로) 그 작업을 바로 연다. 오래된 것도 된다.
2. 이름을 바꿨으면: 최근 영상들의 파일 크기를 물어 지금 파일과 1바이트까지 같은 것.
3. 다시 압축하거나 키운 파일이면(사용자가 누를 때만): 길이가 같은 것들의 작은 영상에서 세 곳의 화면을 견준다.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

from . import hfcli, media, prep

SIZES = (100, 50, 20)                # 한 번에 받을 기록 수 (CLI에는 다음 쪽이 없다)
LOOK = 16                            # 화면까지 견주는 수
SAME = .985                          # 세 곳의 화면이 모두 이만큼 같아야 한다
BY = {"id": "파일 이름의 작업 번호", "bytes": "파일 크기가 똑같은 기록", "look": "화면이 같은 기록"}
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


def one(job, log=None):
    d = hfcli.js(hfcli.run(["generate", "get", job, "--json"], 30, log))
    return record(d[0] if isinstance(d, list) and d else d)


def history(log=None):
    """최근에 만든 영상들 (새것부터)."""
    for n in SIZES:
        try:
            d = hfcli.js(hfcli.run(["generate", "list", "--video", "--size", str(n), "--json"], 45, log))
            break
        except hfcli.HfError as e:
            if e.code != "bad" or n == SIZES[-1]:
                raise
    rows = d if isinstance(d, list) else next((v for _k, v in hfcli._walk(d) if isinstance(v, list)), []) if d else []
    return [r for r in map(record, rows) if r]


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
    """두 묶음의 화면이 얼마나 같은지 0~1 (가장 다른 곳의 값). 밝기·색을 만진 것은 같게 본다."""
    q = []
    for x, y in zip(a, b):
        if x is None or y is None or x.std() < 1 or y.std() < 1:
            return 0.0
        q.append(float(np.corrcoef(x, y)[0, 1]))
    return min(q) if q else 0.0


def _full(r, log):
    """목록의 프롬프트는 잘려 있을 수 있어 그 작업을 열어 전문을 받는다."""
    try:
        x = one(r["id"], log)
    except hfcli.HfError:
        x = None
    best = x if x and len(x["prompt"]) >= len(r["prompt"]) else r
    return dict(r, prompt="" if best["cut"] and best is r else best["prompt"], model=r["model"] or best["model"], at=r["at"] or best["at"])


def find(path, dur, look=False, log=None):
    """path(길이 dur초)를 만든 기록 → {prompt, model, at, by} 또는 {"miss": 살펴본 수, "more": 화면으로 더 찾아볼 수 있는지}."""
    hit = None
    m = hfcli.UUID.search(os.path.basename(path))
    if m:
        try:
            hit = one(m[0], log)
        except hfcli.HfError as e:
            if e.code != "bad":
                raise
    by, rows = "id", []
    if not (hit and hit["prompt"]):
        rows = history(log)
        size, mine = os.path.getsize(path), os.path.getmtime(path)
        rows.sort(key=lambda r: (abs(r["dur"] - dur) > 1.01 if r["dur"] else 0, abs(r["at"] - mine)))
        hit, by = next((r for r in rows if m and r["id"].lower() == m[0].lower()), None), "id"
        if not hit:
            by = "bytes"
            with ThreadPoolExecutor(8) as ex:
                for i in range(0, len(rows), 16):
                    part = [r for r in rows[i:i + 16] if r["url"]]
                    hit = next((r for r, n in zip(part, ex.map(lambda r: size_of(r["url"]), part)) if n == size), None)
                    if hit:
                        break
        if not hit and look:
            by, at = "look", [dur * k for k in (.08, .5, .92)]
            near = [r for r in rows if (r["small"] or r["url"]) and (not r["dur"] or abs(r["dur"] - dur) < .6)][:LOOK]
            me = [_eye(path, t) for t in at]
            with ThreadPoolExecutor(4) as ex:
                q = list(ex.map(lambda r: alike(me, [_eye(r["small"] or r["url"], t) for t in at]), near))
            k = int(np.argmax(q)) if q else -1
            if log:
                log.info("생성 기록 찾기: 화면을 견준 것 %d개, 가장 같은 값 %.3f", len(q), q[k] if q else 0)
            hit = near[k] if q and q[k] >= SAME else None
        if hit:
            hit = _full(hit, log)
    if log:
        log.info("생성 기록 찾기: %s (살펴본 기록 %d개)", BY[by] if hit else "없음", len(rows))
    if not hit or not hit["prompt"]:
        return {"miss": len(rows), "blank": bool(hit), "more": not look and not hit and bool(rows)}
    return {"prompt": hit["prompt"], "model": hit["model"], "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(hit["at"])) if hit["at"] else "", "by": by}

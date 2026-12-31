"""사전 폴더(txt)를 읽고, 암호를 건 사전 팩으로 만든다 (중간본 59). 만드는 사람의 프로그램에만 있다 — 배포용 묶음에는 이 파일을 넣지 않고, 그러면 폴더 설정과 팩 만들기가 화면에도 없다.

폴더는 읽기만 한다. 원본·백업·실패사례·이미지사전은 읽지 않는다.
담는 범위: full 본문 그대로 · short 제목·쓰임·쓰는 법의 앞부분만 (영화 이름·출처·영화별 색인 없음)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import struct
import time
import zlib

from . import dictpack
from .dictfind import REF, TABLES, Content, plain

ITEM = re.compile(r"^([가-힣A-Z]{1,2}-\d+)\.\s")
SCOPES = {"full": "원문 전체", "short": "요점과 짧은 예문만"}
SHORT = {"쓰임": 160, "쓰는 법": 420, "지정할 것": 200}


def folder(path):
    """고른 자리에서 사전 본문 폴더 찾기 (프롬프트사전을 골라도, 그 안의 사전을 골라도)."""
    for p in (path, os.path.join(path, "사전")):
        try:
            if any(re.match(r"98_.+\.txt$", n) for n in os.listdir(p)):
                return p
        except OSError:
            pass
    raise ValueError("사전 문서를 찾지 못했습니다. '98_항목목록.txt'가 들어 있는 폴더를 골라 주세요")


def docs(base):
    out = {}
    for n in sorted(os.listdir(base), key=lambda x: (len(x.split("_")[0]), x)):
        m = re.match(r"^(\d{2,3})_.+\.txt$", n)
        if m:
            out[m[1]] = os.path.join(base, n)
    return out


def stamp(base):
    """폴더가 바뀌었는지 가리는 표시."""
    fs = [*docs(base).values(), *(os.path.join(base, "도구", t + ".txt") for t in TABLES)]
    return hashlib.sha1(json.dumps([[os.path.basename(p), os.path.getsize(p), os.stat(p).st_mtime_ns] for p in fs if os.path.exists(p)]).encode()).hexdigest()[:16]


def _lines(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n").split("\n")


def _table(base, name):
    p = os.path.join(base, "도구", name + ".txt")
    return [[x.strip() for x in ln.split("|")] for ln in _lines(p) if ln.strip() and not ln.startswith("#") and "|" in ln] if os.path.exists(p) else []


def read_folder(path):
    """txt 사전 → Content (찾기.py와 같은 규칙으로 읽는다)."""
    base = folder(path)
    D, items, lst, idx, scenes = docs(base), {}, {}, [], []
    for nn, p in D.items():
        if nn in ("00", "97", "98", "99"):
            continue
        if "영화별색인" in os.path.basename(p):
            cur = None
            for ln in [*_lines(p), ""]:
                if re.match(r"^#\d+", ln):
                    if cur:
                        scenes.append(cur)
                    cur = [ln]
                elif cur is not None and ln.strip() and ln[0] in " \t":
                    cur.append(ln.strip())
                elif cur:
                    scenes.append(cur)
                    cur = None
            continue
        key, buf = None, []
        for ln in [*"\n".join(_lines(p)).rstrip("\n").split("\n"), "═"]:
            m = ITEM.match(ln)
            if m or ln.startswith("═"):
                if key:
                    items[key] = "\n".join(buf)
                key, buf = (f"{nn} {m[1]}", [ln]) if m else (None, [])
            elif key:
                buf.append(ln)
    for ln in _lines(D["98"]):
        a = ln.rsplit(" | ", 4)
        m = re.match(r"^사전 (\d{2,3} [가-힣A-Z]{1,2}-\d+) \| (.*)$", a[0]) if len(a) == 5 else None
        if m:
            md, _, fo = a[2].replace("모델 ", "").partition(" · ")
            lst[m[1]] = (m[2], a[1], md, [x.strip() for x in a[4].replace("검색어:", "").split(",") if x.strip()], fo or "실사")
    for ln in _lines(D["97"]) if "97" in D else []:
        m = re.match(r"^(\S+)(?: \(같은 뜻: ([^)]*(?:\([^)]*\)[^)]*)*)\))? — (.*)$", ln)
        if m:
            idx.append((m[1], [m[1], *(x.strip() for x in (m[2] or "").split(",") if x.strip())], [f"{a} {b}" for a, b in REF.findall(m[3])]))
    if not items or not lst:
        raise ValueError("사전 문서에서 항목을 읽지 못했습니다")
    out = []
    for b in scenes:
        t = " / ".join(b)
        m = re.match(r"^#\d+ [^→]* · 형태 (\S+) →", t)
        out.append((t, list(dict.fromkeys(f"{a} {c}" for a, c in REF.findall(t) if f"{a} {c}" in items)), m[1] if m else "실사"))
    return Content(items, lst, idx, {t: _table(base, t) for t in TABLES}, [x for x in out if x[1]], {"stamp": stamp(base), "count": len(items)})


def shorten(c):
    """줄인 팩: 요점과 짧은 예문만. 영화 이름·출처·영화별 색인은 넣지 않는다."""
    items = {}
    for i, body in c.items.items():
        ls = plain(body).split("\n")
        out = [ls[0]]
        for ln in ls[1:]:
            m = re.match(r"- ([^:]{1,14}):\s*(.*)$", ln)
            if m and m[1] in SHORT:
                n, t = SHORT[m[1]], re.sub(r"\s*\((?:[^()\"]{0,60}#\d[^()\"]*)\)", "", m[2])
                out.append(f"- {m[1]}: " + (t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " …"))
        items[i] = "\n".join(out)
    return Content(items, {i: (v[0], "", *v[2:]) for i, v in c.lst.items()}, [(w, n, i) for w, n, i in c.idx], {**c.tables, "주의": [r[:2] for r in c.tables.get("주의", [])], "주의단어": [r[:3] for r in c.tables.get("주의단어", [])]}, [], c.meta)


def new_key(root):
    """팩 열쇠 만들기 (이미 있으면 그것). 이 PC의 자료 폴더에만 둔다."""
    p = os.path.join(root, dictpack.KEYFILE)
    k = dictpack.key_of(root)
    if k:
        return k
    if os.path.exists(p):
        raise ValueError("팩 열쇠 파일이 손상되었습니다. 예전에 복사해 둔 열쇠가 있으면 되돌려 놓아야 전에 만든 팩을 열 수 있습니다")
    os.makedirs(root, exist_ok=True)
    k = secrets.token_bytes(32)
    with open(p, "x", encoding="ascii") as f:
        f.write(k.hex())
    return k


def write(c, out, key, version, scope="full", name="NFC 프롬프트 사전"):
    """Content → 팩 파일. 다 만든 뒤 다시 열어 같은지 확인하고 제자리에 놓는다."""
    c = shorten(c) if scope == "short" else c
    raw = zlib.compress(json.dumps(dict(c.raw(), meta={}), ensure_ascii=False, separators=(",", ":")).encode(), 9)
    parts = [raw[i:i + dictpack.CHUNK] for i in range(0, len(raw), dictpack.CHUNK)]
    salt = secrets.token_bytes(16)
    h = json.dumps({"format": dictpack.FORMAT, "name": name, "version": version, "made": time.strftime("%Y-%m-%d"), "count": len(c.items), "scope": scope, "salt": salt.hex(), "blocks": [len(p) + 28 for p in parts]}, ensure_ascii=False).encode()
    k, tag, tmp = dictpack.derive(key, salt), hashlib.sha256(h).digest(), out + ".part"
    try:
        with open(tmp, "wb") as f:
            f.write(dictpack.MAGIC + struct.pack("<I", len(h)) + h)
            for i, p in enumerate(parts):
                n = secrets.token_bytes(12)
                b, t = dictpack._aes(k, n, tag + struct.pack("<I", i)).encrypt_and_digest(p)
                f.write(n + b + t)
        back = dictpack.read(tmp, key)
        if back.items != c.items or len(back.scenes) != len(c.scenes):
            raise ValueError("만든 팩을 다시 열어 보니 내용이 다릅니다")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dictpack.head(out)[0]

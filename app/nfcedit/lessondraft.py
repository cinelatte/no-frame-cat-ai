"""교훈 초안과 후보 (중간본 60). 사용자가 일일이 적지 않게, NFC가 쓰고 사용자는 승인만 한다.

- 초안: 영상과 프롬프트를 견줄 때마다 AI가 한 줄. 같은 일이면 새 줄이 아니라 횟수만 늘린다.
- 후보: 서로 다른 영상에서 NEED번 되풀이된 초안. 작업 중에는 묻지 않고 '프롬프트 사전' 창에 모아 둔다.
- 승인하면 lessons.py의 파일에 더하고, 버리면 다시 묻지 않는다. 승인한 뒤에도 같은 일이 되풀이되면 그 교훈이 맞지 않는 것일 수 있다고 알린다.
- 사용자가 정리해 둔 교훈_모음.txt도 후보로 가져온다 (원본은 읽기만).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from .lessons import Same

NEED = 2
KEEP = 300
FILE = "교훈_모음.txt"


def _grams(x):
    s = re.sub(r"[^0-9A-Za-z가-힣]", "", x).lower()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def alike(a, b):
    """두 줄이 같은 일을 말하는지 (AI가 짝을 짓지 못했을 때의 어림)."""
    x, y = (_grams(r["word"] + r["what"]) for r in (a, b))
    return bool(x and y) and len(x & y) / min(len(x), len(y)) > .6


class Drafts:
    def __init__(self, path, lessons, log):
        self.path, self.lessons, self.log, self.lock = path, lessons, log, threading.RLock()

    def rows(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, rows):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rows[-KEEP:], f, ensure_ascii=False)
        os.replace(self.path + ".tmp", self.path)

    def known(self, most=30):
        """견주는 AI에게 보일 '이미 적어 둔 것' (최근 것부터)."""
        rs = list(reversed(self.rows()))
        return ([r for r in rs if "no" not in r] + [r for r in rs if "no" in r and r["st"] == "done"])[:most]

    def note(self, lesson, take, cut, same=None):
        """초안 하나 → 그 초안의 id. same: AI가 같은 일이라고 한 초안의 id."""
        with self.lock:
            rows = self.rows()
            r = next((x for x in rows if x["id"] == same), None) or next((x for x in rows if x["st"] != "file" and alike(x, lesson)), None)
            if r is None:
                r = {"id": f"d{int(time.time() * 1000):x}{len(rows)}", **lesson, "takes": [], "cuts": [], "ok": 0, "st": "open", "after": 0, "at": time.strftime("%Y-%m-%d")}
                rows.append(r)
            if take not in r["takes"]:
                r["takes"].append(take)
                if r["st"] == "done":
                    r["after"] += 1                 # 승인한 교훈인데 또 일어남
            if cut and cut not in r["cuts"]:
                r["cuts"].append(cut)
            self._save(rows)
            return r["id"]

    def worked(self, did):
        """그 초안대로 고친 글로 만든 영상을 타임라인에 넣음."""
        with self.lock:
            rows = self.rows()
            for r in rows:
                if r["id"] == did:
                    r["ok"] += 1
                    self._save(rows)

    def cands(self):
        return [r for r in self.rows() if r["st"] == "file" or (r["st"] == "open" and len(r["takes"]) >= NEED)]

    def doubts(self):
        """승인한 뒤에도 되풀이된 것 → {교훈 key: 횟수}."""
        return {r["key"]: r["after"] for r in self.rows() if r["st"] == "done" and r.get("key") and r["after"] >= NEED}

    def take(self, did, word=None, what=None, how=None):
        """후보 승인 (고쳐서도)."""
        with self.lock:
            rows = self.rows()
            r = next((x for x in rows if x["id"] == did), None)
            if not r:
                raise ValueError("이미 처리한 후보입니다")
            for k, x in (("word", word), ("what", what), ("how", how)):
                if x is not None:
                    r[k] = " ".join(str(x).split())
            src = r["cuts"][0] if r["st"] == "file" else ", ".join(r["cuts"][:3]) + f" · {len(r['takes'])}번" + (f", 고친 뒤 성공 {r['ok']}번" if r["ok"] else "")
            try:
                r["key"] = self.lessons.add(r["word"], r["what"], r["how"], src)
            except Same as e:                       # 직접 적어 두신 것과 같음
                r["key"] = e.key
            r["st"] = "done"
            self._save(rows)

    def drop(self, did):
        with self.lock:
            rows = self.rows()
            for r in rows:
                if r["id"] == did:
                    r["st"] = "no"
            self._save(rows)

    def clear(self):
        """기록을 모두 지울 때: 아직 고르지 않은 초안만. 승인하거나 버린 것과 가져온 후보는 사용자가 정한 것이라 둔다."""
        with self.lock:
            rows = self.rows()
            keep = [r for r in rows if r["st"] != "open"]
            if len(keep) != len(rows):
                self._save(keep)

    # ── 사용자가 정리해 둔 교훈 가져오기 ──
    def bring(self, path, table=()):
        """교훈_모음.txt → 후보로 (원본은 읽기만). table: 사전의 주의 단어들. 전에 가져왔거나 버린 것은 다시 넣지 않는다. → (넣은 수, 건너뛴 수)"""
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            got = parse(f.read(), table)
        with self.lock:
            rows = self.rows()
            have = {r.get("no") for r in rows}
            mine = self.lessons.rows()
            new = [g for g in got["rows"] if g["no"] not in have and not any(alike(g, m) for m in mine)]
            for i, g in enumerate(new):
                rows.append({"id": f"f{int(time.time() * 1000):x}{i}", **g, "takes": [], "ok": 0, "st": "file", "after": 0, "at": time.strftime("%Y-%m-%d")})
            self._save(rows)
        return len(new), got["skip"] + len(got["rows"]) - len(new)


def _cut(x, n):
    x = " ".join(x.replace("|", "/").split())
    return x if len(x) <= n else x[:n - 1].rsplit(" ", 1)[0] + "…"


def parse(text, table=()):
    """교훈_모음.txt의 옛 양식과 새 양식 → {"rows": [{no, word, what, how, cuts}], "skip": 뺀 수}. 진행 방식, 이미지 모델, 해결하지 못한 것, 이미 주의 단어 표에 있는 것은 뺀다."""
    out, skip, known = [], 0, {t.lower() for t in table}
    for b in re.split(r"(?m)^(?=\[[가-힣]{1,2}-\d+\])", text)[1:]:
        h = re.match(r"\[([가-힣]{1,2}-\d+)\]\s*(.*)", b)
        f = {k.strip(): v.strip() for k, v in re.findall(r"(?m)^- ([^:\n]{1,12}):[ \t]*(.*)$", b)}
        kind, model, res = f.get("구분", ""), f.get("모델", ""), f.get("바뀐 결과", "")
        what, how = f.get("실패 결과") or f.get("증상", ""), f.get("바꾼 지시") or f.get("고친 방식", "")
        bad = f.get("실패한 지시") or f.get("원인", "")
        said = [q.strip().lower() for q in re.findall(r'["“]([A-Za-z][^"”]{1,60})["”]', bad)]
        if not what or not how or "진행" in kind or "결과 분석" in kind or kind == "사전 참조" or re.match(r"(미해결|\[)", how) or re.search(r"Banana|GPT|이미지", model) or re.match(r"(여전히 실패|미해결)", res) or (said and all(q in known for q in said)):
            skip += 1
            continue
        out.append({"no": h[1], "word": _cut(re.sub(r"\s*\((?:모음|추정)\)", "", h[2]), 110), "what": _cut(what, 240), "how": _cut(how, 400), "cuts": [f"교훈_모음 {h[1]}"]})
    return {"rows": out, "skip": skip}

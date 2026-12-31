"""내 교훈 (중간본 59-2): 만들어 보고 알게 된 것을 한 줄씩 적어 두고, 다음 프롬프트부터 쓴다.

- 사전 원본은 고치지 않는다. 교훈은 NFC_교훈.txt 하나에만 더한다. 자리는 고른 사전 폴더의 옆, 그런 폴더가 없으면 자료 폴더 dict/.
- 한 줄의 모양은 사전의 주의단어.txt와 같다: 말 | 무슨 일이 있었나 | 대신 쓰는 방식 | 근거. 맨 앞에 +가 있으면 잘 된 것.
- NFC가 마음대로 더하지 않는다. 적거나 승인한 것만 들어간다. 사용자가 메모장으로 고치거나 지워도 그대로 읽는다.
"""
from __future__ import annotations

import hashlib
import os
import re

NAME = "NFC_교훈.txt"
MOST = 14                                       # 한 번에 AI에게 보내는 줄 수
HEAD = """# NFC에서 적은 교훈입니다. 사전 원본이 아니라 이 파일에만 더해집니다. 고치거나 지우셔도 됩니다.
# 형식: 말(쉼표로 구분) | 무슨 일이 있었나 | 대신 쓰는 방식 | 근거      (맨 앞의 +는 잘 된 것)
"""


def _clean(x, n):
    return " ".join(str(x or "").replace("|", "/").split())[:n]


def parse(text):
    out = []
    for ln in text.replace("\ufeff", "").splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or "|" not in s:
            continue
        good = s.startswith("+")
        a = [x.strip() for x in s.lstrip("+ ").split("|")] + ["", "", ""]
        if a[0] and (a[1] or a[2]):
            out.append({"key": hashlib.sha1(s.encode()).hexdigest()[:12], "good": good, "word": a[0], "what": a[1], "how": a[2], "src": a[3]})
    return out


def terms(row):
    return [x.strip() for x in re.split(r"[,，]", row["word"]) if x.strip()]


def _hit(term, text):
    """그 말이 글에 있는지 → 걸린 말. 영어는 낱말로, 한글은 그대로."""
    if re.search("[가-힣]", term):
        i = re.sub(r"\s+", "", text).find(re.sub(r"\s+", "", term))
        return term if i >= 0 else ""
    m = re.search(r"(?<![A-Za-z])" + r"[\s\-]+".join(map(re.escape, re.split(r"[\s\-]+", term))) + r"(?:s|es|ed|ing)?(?![A-Za-z])", text, re.I)
    return m[0] if m else ""


class Lessons:
    def __init__(self, place, log):
        self.place, self.log = place, log       # place() → 폴더들 (맨 앞이 새로 더하는 자리)

    def files(self):
        return list(dict.fromkeys(os.path.join(d, NAME) for d in self.place()))

    @staticmethod
    def _read(p):
        try:
            with open(p, encoding="utf-8-sig", errors="replace", newline="") as f:
                return f.read()
        except OSError:
            return ""

    def rows(self):
        seen, out = set(), []
        for p in self.files():
            for r in parse(self._read(p)):
                if r["key"] not in seen:
                    seen.add(r["key"])
                    out.append(r)
        return out

    @staticmethod
    def _write(p, text):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(text)
        os.replace(p + ".tmp", p)

    def add(self, word, what, how="", src="", good=False):
        a = [_clean(word, 80), _clean(what, 200), _clean(how, 240), _clean(src, 60)]
        if not a[0]:
            raise ValueError("어떤 말이나 상황에 대한 교훈인지 적어 주세요")
        if not (a[1] or a[2]):
            raise ValueError("무슨 일이 있었는지나 대신 쓸 방법을 적어 주세요")
        ln = ("+ " if good else "") + " | ".join(a)
        if a[0].startswith("#"):
            raise ValueError("맨 앞의 #은 빼 주세요")
        if parse(ln)[0]["key"] in {r["key"] for r in self.rows()}:
            raise ValueError("같은 교훈이 이미 있습니다")
        err = None
        for p in self.files():
            t = self._read(p).replace("\r\n", "\n")
            try:
                self._write(p, (t.rstrip("\n") + "\n" if t.strip() else HEAD) + ln + "\n")
                return p
            except OSError as e:                # 사전 폴더 옆에 쓸 수 없으면 자료 폴더에
                err = e
        raise ValueError(f"교훈을 저장하지 못했습니다 ({err})")

    def drop(self, key):
        n = 0
        for p in self.files():
            t = self._read(p).replace("\r\n", "\n")
            ls = t.split("\n")
            keep = [ln for ln in ls if not any(r["key"] == key for r in parse(ln))]
            if len(keep) != len(ls):
                self._write(p, "\n".join(keep))
                n += 1
        return n

    # ── 쓰기 ──
    def words(self, text):
        """프롬프트에 걸린 '피할 것' → [(걸린 말, 무슨 일, 대신)]."""
        out = []
        for r in self.rows():
            h = "" if r["good"] else next((h for h in (_hit(t, text) for t in terms(r)) if h), "")
            if h:
                out.append((h, "내 교훈: " + (r["what"] or "이 말을 쓰지 않기로 함"), r["how"]))
        return out

    def sheet(self, topic):
        """프롬프트 쓰는 AI에게 줄 글. 이 컷의 글에 나온 말이 먼저."""
        rs = self.rows()
        rs = sorted(rs, key=lambda r: not any(_hit(t, topic) for t in terms(r)))[:MOST]
        if not rs:
            return ""
        return ("이 사용자가 직접 만들어 보고 확인한 교훈 (사전보다 먼저 따른다. 이 컷에 해당하는 것만 쓰고, 해당하지 않으면 무시한다)\n" +
                "\n".join(f"- [{'잘 됨' if r['good'] else '피할 것'}] {r['word']}: {r['what']}" + (f" → {r['how']}" if r["how"] else "") for r in rs))

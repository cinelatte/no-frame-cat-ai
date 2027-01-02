"""원래 레퍼런스: 컷을 만들 때 쓴 첨부를 그대로 다시 쓰고, 바꾸거나 빼면 프롬프트의 번호를 맞춘다 (중간본 60-2). 파일을 모르는 글·규칙만 둔다.

- 원래 프롬프트에서 번호와 설명을 읽어 첨부 자리를 만든다(slots). 파일은 생성 기록에서 받거나 사용자가 넣는다.
- 첨부가 달라지면 글 속의 번호를 이번 번호로 옮기고(follow), 뺀 것을 말하던 곳에는 표시를 남긴다(GONE). 다시 넣으면 표시가 번호로 돌아온다.
- 다시 만들기는 새로 쓰는 것이 아니라 원래 프롬프트에서 바꿀 것만 고치는 일이다(edit_base, EDIT).
"""
from __future__ import annotations

import difflib
import re

from .regen import _DROP, _HEAD, _KO, OLD, TOKEN, head, items, part, web

GONE = "[뺀 레퍼런스: {}]"
GONE_RE = re.compile(r"\[뺀 레퍼런스: ([^\]\n]+)\]")
_LEAD = re.compile(r"^[\s\-•*]*@(이미지|동영상|오디오)\s*(\d+)(?!\d)")
_SAVED = re.compile(r"<<<\s*[0-9a-f]{8}-[0-9a-f-]{27}\s*>>>", re.I)        # Higgsfield에 저장해 둔 요소 (<<<요소의 번호>>>)
# NFC가 쓴 첨부 줄: 이것은 사용자의 레퍼런스가 아니라 그때의 시작·끝 화면이다
_FRAMES = [("prev", "the shot to extend. this take extends"), ("first", "the first frame. the shot begins exactly"), ("nextfirst", "the last frame. at ")]

EDIT = """지금 할 일은 새로 쓰는 것이 아니라, 원래 프롬프트를 바탕으로 이번에 바꿀 것만 고치는 것이다. 이 글은 실제로 영상을 만든 글이다. 묶음의 이름과 순서가 앞의 규칙과 달라도 그대로 둔다.
- '바꿀 것'과 관련된 문장만 고치거나 한두 문장을 더한다. 나머지 문장은 글자 하나 바꾸지 않고 순서도 그대로 둔다. 머리줄이나 REFERENCES 묶음이 없으면 새로 만들지 않는다.
- 동작이 바뀌면 그 동작의 시간, 카메라, 맨 끝의 지킬 것이 서로 맞는지 보고 어긋나는 문장만 함께 고친다. 생성 길이가 글의 길이와 다르면 시간도 맞춘다.
- [뺀 레퍼런스: …]는 이제 첨부하지 않는 것이다. 그 말이 든 문장을 지우거나, 꼭 필요한 내용이면 첨부 없이 말로 쓴다. 이 표시는 하나도 남기지 않는다.
- '파일을 바꾼 레퍼런스'는 함께 준 화면을 본다. 예전 생김새를 적은 문장이 새것과 맞지 않으면 고친다.
- '새로 넣은 레퍼런스'는 설명 줄이 이미 들어 있다. 본문에서 그것이 쓰이는 곳에 번호를 붙인다.
- '성공한 내 프롬프트'와 '사전에서 찾은 항목'은 바꾸는 문장을 쓸 때만 참고한다.
- <<<…>>> 꼴의 번호는 저장해 둔 요소다. 글자 하나 바꾸지 않는다.
- ask는 답이 없으면 고칠 수 없을 때만 쓴다. about에는 무엇을 왜 고쳤는지 1~2문장으로 쓴다."""


def slots(prompt):
    """원래 프롬프트가 부르는 첨부들 [{kind, n, token, line(번호 뒤의 설명), frame}] — 종류마다 번호 순서."""
    t, got = web(prompt or ""), {}
    for m in TOKEN.finditer(t):
        got.setdefault((_KO[m[1]], int(m[2])), {"kind": _KO[m[1]], "n": int(m[2]), "token": f"@{m[1]} {m[2]}", "line": "", "frame": ""})
    for ln in t.splitlines():
        m = _LEAD.match(ln)
        s = m and got[(_KO[m[1]], int(m[2]))]
        if s and not s["line"]:
            s["line"] = re.sub(r"^\s*[—–:\-,]*\s*", "", ln[m.end():]).strip()
            s["frame"] = next((f for f, w in _FRAMES if s["line"].lower().startswith(w)), "")
    return [got[k] for k in sorted(got, key=lambda k: (("image", "video", "audio").index(k[0]), k[1]))]


def saved(prompt):
    """저장한 요소를 부르는 글인지. 이것은 파일이 아니라 번호로 불리므로 글자 그대로 두면 된다."""
    return bool(_SAVED.search(prompt or ""))


def near(a, b):
    """같은 레퍼런스의 설명을 고친 것인지 (다른 프롬프트를 붙여 넣은 것이 아니라)."""
    return difflib.SequenceMatcher(None, a.lower(), b.lower(), autojunk=False).ratio() >= .6


def label(s):
    """창에 보일 짧은 이름: 설명의 앞부분."""
    x = re.split(r"[:.;(]| only\b|, ", TOKEN.sub("", s["line"]), maxsplit=1)[0].strip()
    return x if len(x) <= 34 else x[:33].rsplit(" ", 1)[0] + "…"


def editing(o):
    """원래 프롬프트를 바탕으로 고쳐 쓰는 일인지 (원래 레퍼런스나 저장한 요소를 하나라도 쓰고 있음)."""
    return bool(o["kind"] == "redo" and o["model"] != "kling" and (o.get("prompt") or "").strip() and (saved(o["prompt"]) or any(a["type"] == "orig" and not a.get("off") for a in o["adds"])))


def tokens(o):
    """{첨부의 열쇠: (번호, 이름)} — 바꾸기 전의 것을 적어 두었다가 follow에 준다."""
    return {x["key"]: (x["token"], x["tag"]) for x in items(o)}


def _fit(t, swap, o):
    """번호를 옮기고, 뺀 것의 설명 줄은 지우고, 글에 없는 첨부의 설명 줄을 넣는다."""
    out = []
    for ln in t.splitlines():
        m = _LEAD.match(ln)
        if m and GONE_RE.fullmatch(swap.get(f"@{m[1]} {m[2]}", "")):
            continue
        out.append(TOKEN.sub(lambda g: swap.get(f"@{g[1]} {g[2]}", f"@{g[1]} {g[2]}"), ln))
    its, back = items(o), set()
    for x in its:                                                   # 다시 넣은 것
        mark = GONE.format(x["tag"])
        if any(mark in ln for ln in out):
            back.add(x["token"])
            out = [ln.replace(mark, x["token"]) for ln in out]
    have = {f"@{a} {b}" for a, b in TOKEN.findall("\n".join(out))}
    have -= back - {"@{} {}".format(*m.groups()) for m in map(_LEAD.match, out) if m}      # 본문에는 돌아왔지만 설명 줄이 없는 것도 넣는다
    add = [x["en"] for x in its if x["token"] not in have]
    if add:
        lead = lambda: [(i, "@{} {}".format(*_LEAD.match(ln).groups())) for i, ln in enumerate(out) if _LEAD.match(ln)]      # noqa: E731
        top = next((i for i, ln in enumerate(out) if _DROP.match(ln.strip())), -1)
        if lead() or top >= 0:
            order = [x["token"] for x in its]
            for x in its:                                           # 첨부 목록의 차례대로: 바로 앞 첨부의 설명 줄 뒤에
                if x["token"] in have:
                    continue
                at = lead()
                before = [i for i, t1 in at if t1 in order[:order.index(x["token"])]]
                out.insert(max(before) + 1 if before else at[0][0] if at else top + 1, x["en"])
        else:
            k = 1 if out and _HEAD.search(out[0]) and len(out[0]) < 220 else 0
            out[k:k] = ([""] if k else []) + ["REFERENCES", *add, ""]
    return "\n".join(out)


def _swap(o):
    """{원래 프롬프트의 번호: 이번 번호나 뺀 표시}."""
    now = {x["key"]: x["token"] for x in items(o)}
    mine, swap = {(a["orig"]["kind"], a["orig"]["n"]): a for a in o["adds"] if a["type"] == "orig"}, {}
    for s in slots(o["prompt"]):
        a = mine.get((s["kind"], s["n"]))
        key, tag = (a["uid"], a["tag"]) if a else (s["frame"], {"prev": "앞 컷 영상", "first": "시작 화면", "nextfirst": "끝 화면"}.get(s["frame"], s["token"][1:]))
        swap[s["token"]] = now.get(key) or GONE.format(tag)
    return swap


def renumber(x, o):
    """원래 프롬프트의 문장을 옮겨 적은 것(글·목록·사전)의 번호를 이번 번호로."""
    swap = _swap(o)
    go = lambda v: TOKEN.sub(lambda g: swap.get(f"@{g[1]} {g[2]}", g[0]), v) if isinstance(v, str) else [go(y) for y in v] if isinstance(v, list) else {k: go(y) for k, y in v.items()} if isinstance(v, dict) else v      # noqa: E731
    return go(x)


def settle(text, o):
    """기본 틀로 옮겨 온 본문의 [원래 첨부 …]를 이번 번호로. 설명 줄은 REFERENCES에 이미 있으므로 뺀다."""
    if o["model"] == "kling":
        return text
    text = re.sub(r"(?m)^[\s\-•*]*\[원래 첨부 [^\]]+\]\s*[—–-].*\n?", "", text)
    for tok, new in _swap(o).items():
        text = text.replace(OLD.format(tok[1:]), new)
    return text


def edit_base(o):
    """원래 프롬프트를 이번 첨부의 번호에 맞춘 글."""
    t = _fit(web(o["prompt"]).strip(), _swap(o), o)
    ls = t.splitlines()
    if ls and _HEAD.search(ls[0]) and len(ls[0]) < 220 and "·" in ls[0]:
        ls[0] = head(o)
    return "\n".join(ls)


def follow(text, was, o):
    """첨부를 바꾼 뒤: 쓰던 글의 번호를 이번 번호로. was: 바꾸기 전의 tokens(o)."""
    if not (text or "").strip():
        return text
    now = tokens(o)
    if {k: v[0] for k, v in was.items()} == {k: v[0] for k, v in now.items()}:
        return text
    return _fit(web(text), {tok: now[k][0] if k in now else GONE.format(tag) for k, (tok, tag) in was.items()}, o)


def gone(text):
    """뺀 레퍼런스를 말하는 문장들 [(이름, 문장)]."""
    out = []
    for s in re.split(r"(?<=[.!?;])\s+|\n", text or ""):
        for g in GONE_RE.findall(s):
            out.append((g, " ".join(s.split())))
    return out


def changes(o):
    """레퍼런스에서 달라진 것을 AI에게 (없으면 빈 글)."""
    its, ls = {x["key"]: x for x in items(o)}, []
    for a in o["adds"]:
        x = its.get(a.get("uid"))
        if a["type"] == "orig" and a.get("off"):
            ls.append(f"- 뺀 레퍼런스: {a['tag']}")
        elif a["type"] == "orig" and a.get("swapped") and x:
            ls.append(f"- 파일을 바꾼 레퍼런스: {x['token']} ({a['tag']})")
        elif a["type"] != "orig" and x:
            ls.append(f"- 새로 넣은 레퍼런스: {x['token']} ({x['title']}) — 가져올 것: {x['take']}")
    return ls


def ask(o, base, hint=""):
    """고쳐 쓰는 AI에게 줄 글들."""
    act = (o.get("action") or "").strip()
    p = part(o)
    cut = [f"- 자른 조각에 맞추기: 글을 원본의 {p[0]:.1f}~{p[1]:.1f}초 구간만 말하게 줄인다. 구간 밖의 동작을 말하는 문장은 지우고, 시간은 {p[0]:.1f}초를 빼서 옮긴다. 이 일에 걸리는 문장은 '그대로 둔다'에서 뺀다"] if p else []
    say = cut + ([f"- 사용자가 바꾸고 싶은 내용: {act}"] if act else []) + changes(o)
    return [EDIT, "바꿀 것\n" + ("\n".join(say) or "- (아래의 견준 결과만)") + (f"\n\n{hint}" if hint else ""), "원래 프롬프트 (번호는 이번 첨부 번호로 바꿔 두었음)\n" + base]

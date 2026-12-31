"""연결 컷을 만들기 전에 확인할 것 (중간본 56). 파일과 화면을 모르는 글·규칙만 둔다 (화면 꺼내기와 AI 부르기는 regendesk).

순서: 프로그램이 아는 것(대사가 잘림 · 이미 이어진 컷) → AI가 시작 화면과 끝 화면을 견줌(물건·옷·사람·장소·빛·각도·입) → 사용자가 문제마다 해결 방법을 고름
      → 고른 것을 넣어 프롬프트를 씀 → AI가 다 쓴 글을 화면과 함께 다시 읽고, 어긋난 곳만 고침.
- 계기: scene9 cut3→cut4에서 말하는 도중에 컷이 잘리고, 두 컷의 마이크가 다르게 생긴 것을 프로그램이 알려 주지 못했다 (2026-12-28).
- 물건을 먼저 적게 한 뒤 견주게 한다. 바로 '다른 것을 찾으라'고 하면 화면 가장자리의 작은 물건을 지나친다.
"""
from __future__ import annotations

import re

KIND = {"prop": "물건", "costume": "옷", "person": "사람", "place": "장소", "light": "빛", "angle": "카메라", "pose": "자세", "mouth": "입", "sheet": "시트", "other": "그 밖"}
MAX = 4
VER = 2                       # 답을 다시 받아야 할 만큼 규칙이 바뀌면 올린다 (중간본 60: 할 수 있는 방법만, 무리한 두 화면)
SIZE = (4500, 1500)           # 견주기 한 번 (넣는 글과 그림, 받는 글) 어림
SIZE_READ = (9000, 500)       # 다시 읽기 한 번
SHEETS = 2                    # 견줄 때 함께 보내는 시트 수

SYS = """당신은 AI 영화의 영상 생성을 앞두고, 크레딧을 쓰기 전에 문제를 찾아내는 검사원입니다. 시작 화면에서 끝 화면까지 한 번에 이어지는 짧은 영상을 만들려고 합니다. 두 화면을 견주어, 그대로 만들면 영상이 어색해질 문제를 찾습니다.

순서
1. start: 시작 화면에 보이는 것을 하나씩 모두 적는다. 물건마다 모양·재질·색과 화면 속 자리를 함께 적는다. 화면 가장자리에 일부만 걸친 작은 물건, 손에 든 것, 머리에 쓴 것, 옷의 여밈과 장식, 배경의 물건까지 빠뜨리지 않는다.
2. end: 끝 화면도 똑같이 적는다. 시작 화면의 목록을 옮겨 적지 말고 보이는 대로 새로 적는다.
3. issues: 두 목록을 하나씩 짝지어 보고 문제가 되는 것만 적는다.

4. apart: 두 화면이 주어진 길이 안에 한 컷으로 이어질 수 있는지 판단한다. 얼굴이 가득한 화면과 아주 멀리서 내려다본 화면처럼 카메라가 지나야 할 거리가 너무 멀거나, 장소가 아예 다르거나, '일어날 일'까지 하기에 시간이 모자라면 yes는 true.
   - why: 왜 무리인지 쉬운 한국어 존댓말 한 문장. 무리가 아니면 빈 글
   - sec: 같은 두 화면을 한 컷으로 이으려면 필요한 길이(초, 정수). 길이를 늘려도 안 되면(장소가 다름) 0
   apart에 적은 이유를 issues에 되풀이하지 않는다.

무엇이 문제인가
- 같은 종류의 물건이라도 모양, 재질, 크기가 다르면 같은 물건이 아니다. 영상 안에서 하나로 이으면 물건이 녹듯이 변한다. 보는 각도가 달라서 다르게 보이는 것인지, 정말 다른 물건인지 구별한다.
- 옷·모자·계급장·장비·머리 모양이 다르다. 사람 수가 다르다. 장소나 벽, 바닥이 다르다. 빛의 밝기나 색이 뚜렷이 다르다.
- 화면의 각도나 크기가 많이 달라 주어진 길이 안에 카메라 한 번으로 갈 수 없다.
- 대사가 없는 영상인데 시작이나 끝 화면의 입이 말하는 모양이다.
- 캐릭터 시트가 있으면, 시트의 얼굴·옷·장비가 두 화면의 인물과 다르다.
문제가 아닌 것: 카메라가 한 번 움직이거나 인물이 한 번 동작하면 자연스럽게 이어지는 차이, 사용자가 '일어날 일'에 이미 정해 둔 것, 보이지 않아 확인할 수 없는 것. 짐작으로 문제를 만들지 않는다. 없으면 빈 목록으로 답한다. 가장 중요한 것부터 최대 4가지.

문제마다
- kind: prop | costume | person | place | light | angle | pose | mouth | sheet | other
- say: 무엇이 어떻게 다른지 쉬운 한국어 존댓말 한 문장. 전문 용어 없이, 누구나 두 화면을 보면 바로 알 수 있게. (예: "앞 컷의 마이크는 길쭉하고 뒤 컷의 마이크는 둥급니다.")
- bad: 그대로 만들면 생기는 일을 쉬운 한국어 한 문장으로 (예: "움직이는 동안 마이크 모양이 변할 수 있습니다.")
- fixes: 해결 방법 1~3가지. 주어진 길이 안에 한 컷으로 할 수 있는 것만, 가장 나은 것을 맨 앞에.
  이 프로그램이 할 수 있는 일은 고른 방법을 프롬프트의 문장으로 넣는 것뿐이다. 시작 화면과 끝 화면은 보이는 그대로 첨부되므로, 영상은 시작 화면의 모습에서 시작해 끝 화면의 모습에서 끝난다. 그 사이에 무슨 일이 일어나는지로만 해결한다.
  쓰면 안 되는 방법: 시작이나 끝 화면을 고치거나 바꾸기, 끝 화면을 빼거나 쓰지 않기, 길이를 바꾸기, 영상을 나눠 만들기, 나중에 보정하기. 이런 방법밖에 없으면 fixes를 빈 목록으로 둔다.
  옷이나 빛의 색이 다르면 끝에서는 끝 화면의 색이 된다. 안개나 그늘을 지나는 것처럼 색이 달라 보이는 까닭을 만들거나, 바뀌는 순간이 눈에 띄지 않게 하는 방법을 쓴다.
  - label: 버튼에 쓸 글, 한국어 16자 이내 (예: "화면 밖으로 내보내기")
  - do: 영상에서 일어날 일을 한국어 한두 문장으로
  - en: do를 프롬프트에 넣을 영어 한두 문장으로. 되어야 할 상태로 쓰고, 좌우는 화면 기준(on the right side of the frame)으로 쓴다. 첨부 번호는 쓰지 않는다."""
_S = {"type": "string"}
_L = {"type": "array", "items": _S}


def _obj(**kw):
    return {"type": "object", "properties": kw, "required": list(kw), "additionalProperties": False}


SCHEMA = _obj(start=_L, end=_L, apart=_obj(yes={"type": "boolean"}, why=_S, sec={"type": "integer"}), issues={"type": "array", "items": _obj(kind=_S, say=_S, bad=_S, fixes={"type": "array", "items": _obj(label=_S, do=_S, en=_S)})})

READ = """당신은 영상 생성 프롬프트를 내보내기 전에 마지막으로 읽는 검사원입니다. 만들 내용과 시작·끝 화면, 완성된 프롬프트를 받습니다. 그대로 만들면 영상이 잘못 나올 곳만 찾습니다.
1. '만들기 전에 정한 것'과 '일어날 일'이 본문에 모두 들어갔는지. 빠졌거나 반대로 쓴 것.
2. 서로 어긋나는 문장. 예: 대사가 없다고 쓰고 말을 마친다고 쓴 것, 카메라를 멈추라고 쓰고 움직이라고 쓴 것, 같은 물건을 두 곳에 둔 것.
3. 시작 화면이나 끝 화면과 다르게 쓴 것. 물건의 모양과 자리, 화면의 왼쪽·오른쪽, 사람 수.
4. 길이 안에 할 수 없을 만큼 많은 동작.
5. '프로그램이 찾은 주의'가 있으면 하나씩 이 컷에 정말 해당하는지 판단한다. 낱말만 같고 상황이 다르면 해당하지 않는다 (예: 얼어붙은 호수를 가리키는 frozen에 '인물이 굳는다'는 주의, 입김이 없는 컷에 입김 주의). 해당하는 것의 번호만 keep에 적는다. 여기 적은 것은 problems에 되풀이하지 않는다.
표현을 더 좋게 다듬는 것은 하지 않는다. 확실한 것만 최대 4가지, 없으면 빈 목록.
답은 JSON 하나로만 합니다: {"problems": [{"hit": 프롬프트에서 문제가 되는 부분을 그대로 (빠진 것이면 빈 글), "why": 무엇이 잘못인지 쉬운 한국어 존댓말 한 문장, "fix": 어떻게 고칠지 한국어 한 문장}], "keep": 이 컷에 해당하는 주의의 번호들 (없으면 빈 목록)}"""
READ_SCHEMA = _obj(problems={"type": "array", "items": _obj(hit=_S, why=_S, fix=_S)}, keep={"type": "array", "items": {"type": "integer"}})
# 프로그램이 할 수 없는 해결 방법 (AI가 규칙을 어기고 적었을 때 버린다)
CANT = re.compile(r"(?:끝|시작|앞 컷|뒤 컷|첨부)[^.]{0,40}(?:고친 뒤|고쳐서? 영상|수정한|수정해|보정한|보정해|교체|바꾼 뒤 영상|다시 만든 뒤)|(?:끝|시작) ?화면(?:을|은)?\s*(?:없이|빼고|빼기|제외|쓰지 않|사용하지 않)|첨부(?:를|에서)?\s*(?:빼|제외)|(?:두|둘로|나눠|나누어)[^.]{0,8}(?:영상으로|만들어 붙|생성)|후보정|편집에서")


def _t(x, n):
    return " ".join(str(x or "").split())[:n]


def read(text):
    """견주기의 답 → [{"kind", "say", "bad", "fixes": [{"label", "do", "en"}], "pick"}]. 프로그램이 할 수 있는 방법이 없으면 fixes가 비고, 직접 적거나 그대로 둔다."""
    from .aiapi import parse_json
    out = []
    for x in (parse_json(text).get("issues") or []):
        if not isinstance(x, dict):
            continue
        fx = [{"label": _t(f.get("label"), 24), "do": _t(f.get("do"), 300), "en": _t(f.get("en"), 500)} for f in (x.get("fixes") or []) if isinstance(f, dict)]
        fx = [f for f in fx if f["label"] and f["do"] and not CANT.search(f["label"] + ". " + f["do"])][:3]
        if _t(x.get("say"), 200):
            out.append({"kind": x.get("kind") if x.get("kind") in KIND else "other", "say": _t(x["say"], 200), "bad": _t(x.get("bad"), 200), "fixes": fx, "pick": 0 if fx else -1, "own": ""})
    return out[:MAX]


def apart(text):
    """한 컷으로 잇기 무리인지 → {"why", "sec"(필요한 길이, 0이면 길이로는 안 됨)} | None."""
    from .aiapi import parse_json
    a = parse_json(text).get("apart")
    if not isinstance(a, dict) or a.get("yes") is not True or not _t(a.get("why"), 240):
        return None
    try:
        sec = max(0, min(60, int(a.get("sec") or 0)))
    except (TypeError, ValueError):
        sec = 0
    return {"why": _t(a["why"], 240), "sec": sec}


def keep(text, n):
    """이 컷에 해당한다고 본 주의의 번호(0부터)들. 답에 없으면 None (모두 남긴다)."""
    from .aiapi import parse_json
    k = parse_json(text).get("keep")
    return None if not isinstance(k, list) else {int(x) - 1 for x in k if isinstance(x, (int, float)) and 1 <= x <= n}


def problems(text):
    """다시 읽기의 답 → [{"hit", "why", "fix"}]."""
    from .aiapi import parse_json
    got = [{"hit": _t(x.get("hit"), 400), "why": _t(x.get("why"), 240), "fix": _t(x.get("fix"), 240)} for x in (parse_json(text).get("problems") or []) if isinstance(x, dict)]
    return [x for x in got if x["why"]][:MAX]


def chosen(row):
    """고른 해결 방법 {"do", "en"} 또는 None(그대로 두기). 직접 적은 것은 영어가 없다."""
    k = row.get("pick", 0)
    if k == "own":
        return {"do": row["own"], "en": ""} if row.get("own", "").strip() else None
    return row["fixes"][k] if isinstance(k, int) and 0 <= k < len(row["fixes"]) else None


def told(rows):
    """프롬프트를 쓰는 AI에게 줄 줄들."""
    out = []
    for r in rows or []:
        c = chosen(r)
        out.append(f"- {r['say']} → {c['do']}" + (f" / 영어: {c['en']}" if c["en"] else "") if c else f"- {r['say']} → 그대로 두기로 함 (다시 묻지 않는다)")
    return out


def lines(rows):
    """AI 없이 쓰는 기본 틀에 넣을 문장들."""
    return [c["en"] or c["do"] for c in (chosen(r) for r in rows or []) if c]


# ── 말하는 동작과 '대사 없음'이 함께 있는지 ──
_MUTE = re.compile(r"\b(no (?:spoken )?(?:words|dialogue|dialog|speech|lines?)\b|without (?:any )?(?:dialogue|speech|words)|does not speak|says nothing)", re.I)
_SAYS = re.compile(r"\b(finish(?:es|ing) (?:his|her|their|the) (?:phrase|sentence|line|words?|speech)|(?:keeps?|continues?|goes on|still) (?:speaking|talking)|continues? (?:his|her|their) speech|"
                   r"(?:is|are) (?:speaking|talking|shouting)|lips? (?:open|move|form)s? [^.;\n]{0,40}(?:mouth shape|words?|syllable)|mouth shape)", re.I)


def mute_talk(t):
    """대사가 없다고 쓴 글 속의 말하는 동작 (없으면 빈 글)."""
    if not _MUTE.search(t or ""):
        return ""
    for s in re.split(r"(?<=[.!?;])\s+|\n", t):
        g = _SAYS.search(s)
        if g and not re.search(r"\b(no|not|never|without|nobody|stops?|closed)\b", s, re.I):
            return g[0]
    return ""

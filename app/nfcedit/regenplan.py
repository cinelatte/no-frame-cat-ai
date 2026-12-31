"""프롬프트를 쓰기 전에 참고할 것을 고른다 (중간본 59). 파일과 화면을 모르는 글·규칙만 둔다.

순서: AI가 컷을 요소로 나누고 찾을 말을 정함 → 프로그램이 사전 전체에서 찾음(비용 없음) → AI가 제목을 훑어 읽을 항목을 고름 → 프로그램이 그 항목의 본문만 꺼내 프롬프트 쓰는 AI에게 함께 보냄.
- 찾기와 쓰기를 나눈다. 찾기는 빠짐없이 하고, 쓰는 것은 기본 설명만으로 잘 안 되는 요소로 한정한다. 입김·눈·바람·평범한 걷기는 사전 문장을 가져오면 오히려 과해졌다 (사용자 규칙 1의 1-2 ④).
- 사전 문장은 긴 프롬프트의 한두 줄이었다. 같은 비중으로만 쓰게 한다.
"""
from __future__ import annotations

import re

ELS, PICK = 5, 8                                # 찾아볼 요소 수, 본문을 읽을 항목 수
ROOM = 14000                                    # 사전 본문을 보내는 글자 수
SIZE_PLAN, SIZE_CHOOSE = (3500, 700), (11000, 500)      # 두 번 묻는 데 드는 어림
SIZE_MORE = 11000                                # 프롬프트를 쓸 때 더 들어가는 글 (사전 본문 + 워크숍 자료)
SIZE_KIT = 2600                                 # 사전 없이 워크숍 자료만
FORMS = ("실사", "2D", "3D", "스톱모션")
_S = {"type": "string"}
_L = {"type": "array", "items": _S}


def _obj(**kw):
    return {"type": "object", "properties": kw, "required": list(kw), "additionalProperties": False}


PLAN = """당신은 AI 영화의 영상 프롬프트를 쓰기 전에, 참고 자료에서 무엇을 찾을지 정하는 사람입니다. 만들 내용과 시작·끝 화면을 보고 답합니다. 화면과 글에 없는 일을 지어내지 않습니다.
1. els: 이 컷에서 성공한 예를 찾아볼 요소, 중요한 것부터 최대 5개. 설명을 짧게 쓰면 영상 모델이 자주 틀리는 것만 고른다: 여러 단계로 이어지는 동작, 사람이나 물건이 서로 닿는 동작, 싸움·넘어짐·다침, 특정한 카메라 움직임, 정해진 때에 맞춰야 하는 일, 드문 사물이나 현상, 여러 명의 움직임.
   - name: 요소 이름, 한국어 14자 이내
   - ko: 사전에서 찾을 한국어 낱말 1~4개. 문장이 아니라 낱말로 쓴다 (예: 절뚝임, 핸드헬드, 무릎 꿇기). 뜻이 갈리는 말은 괄호로 뜻을 적는다 (예: 눈(날씨), 눈(얼굴)).
   - en: 영어 프롬프트에 실제로 쓰일 낱말 2~5개 (예: limping, drags his leg)
2. leave: 기본 설명으로 영상 모델에 맡길 평범한 요소의 이름들 (예: 걷기, 입김, 내리는 눈, 바람, 표정). 찾아보지 않는다.
3. scene: 비슷한 장면을 찾을 한국어 낱말 2~3개 (장소, 사건, 인물의 처지)
4. topics: 아래 자료 가운데 이 컷을 쓰는 데 도움이 될 것의 이름표, 최대 3개. 없으면 빈 목록.
5. form: 시작 화면의 표현 방식. 실사 | 2D | 3D | 스톱모션
답은 JSON 하나로만 합니다."""
PLAN_SCHEMA = _obj(els={"type": "array", "items": _obj(name=_S, ko=_L, en=_L)}, leave=_L, scene=_L, topics=_L, form=_S)

CHOOSE = f"""당신은 성공한 영상 프롬프트를 모은 사전에서, 이번 컷에 참고할 항목을 고르는 사람입니다. 요소마다 찾은 항목의 번호와 제목, 맞은 구절을 모두 훑고, 본문을 읽어 볼 항목을 최대 {PICK}개 고릅니다.
- 이번 컷과 동작의 단계, 카메라의 거리와 움직임, 분위기가 비슷한 것을 고른다. 낱말만 같고 상황이 다른 것은 고르지 않는다.
- 방식이 같은 항목은 하나만 고른다. 서로 다른 방식이 있으면 이 컷에 맞는 쪽을 고른다.
- 중요한 요소부터. 맞는 것이 없는 요소는 비워 둔다. 하나도 없으면 빈 목록으로 답한다.
답은 JSON 하나로만 합니다: {{"pick": [{{"id": 항목 번호 그대로 (예: "01 바-3"), "el": 요소 이름}}]}}"""
CHOOSE_SCHEMA = _obj(pick={"type": "array", "items": _obj(id=_S, el=_S)})

NOTE = """프롬프트 사전에서 찾은 항목 (다른 영화에서 성공한 영상의 프롬프트를 모은 참고 자료)
- 베끼지 않는다. 무엇을 못박아 썼는지만 배워 이 컷에 맞게 새로 쓴다. 항목 속의 인물, 장소, 물건, 이름, <<<image_1>>> 같은 첨부 표시는 가져오지 않는다.
- 항목의 문장은 긴 프롬프트 가운데 한두 줄이었다. 이 컷에서도 한 항목은 한두 문장으로만 쓴다. 여러 항목을 한 줄씩 모아 붙이지 않는다.
- 거리, 샷의 크기, 감정이 이 컷과 다르면 쓰지 않는다. 그 문장이 다음 동작까지 이끄는지(숨을 멈춤 → 한숨) 따진다. '겪은 일'이 적힌 것은 그대로 지킨다.
- FAIL TEST, 금지 목록, 렌즈 mm, 노출 수치는 앞의 규칙에 있는 방식으로 바꿔 쓴다. 앞의 규칙과 부딪치면 앞의 규칙을 따른다.
- used에는 실제로 참고해 쓴 항목만 번호와 함께 무엇을 배웠는지 한국어로 짧게 적는다. fresh에는 찾아보았지만 맞는 것이 없어 새로 정한 요소를 한국어로 짧게 적는다."""


def ask_plan(brief, menu):
    return "만들 내용\n" + brief + "\n\n고를 수 있는 자료 (topics)\n" + "\n".join(f"- {k}: {v}" for k, v in menu.items())


def _t(x, n):
    return " ".join(str(x or "").split())[:n]


def read_plan(text):
    from .aiapi import parse_json
    d = parse_json(text)
    els = []
    for e in d.get("els") or []:
        if isinstance(e, dict):
            ko, en = ([w for w in (_t(x, 24) for x in e.get(k) or []) if w][:n] for k, n in (("ko", 4), ("en", 5)))
            en = [w for w in en if re.fullmatch(r"[A-Za-z][A-Za-z \-']*", w)]
            if _t(e.get("name"), 24) and (ko or en):
                els.append({"name": _t(e["name"], 24), "ko": ko, "en": en})
    return {"els": els[:ELS], "leave": [w for w in (_t(x, 20) for x in d.get("leave") or []) if w][:8], "scene": [w for w in (_t(x, 16) for x in d.get("scene") or []) if w][:3],
            "topics": [str(x) for x in d.get("topics") or []][:4], "form": d.get("form") if d.get("form") in FORMS else "실사"}


def table(c, got):
    """고르는 AI에게 보일 목록: 요소마다 번호 · 제목 · 맞은 구절."""
    out = []
    for g in got:
        out.append(f"■ {g['name']} — 찾은 말: {', '.join([*g['ko'], *g['en']][:10])} · {g['n']}개 걸림")
        for i in g["ids"]:
            t = c.title(i)
            out.append(f"{i} | {t if len(t) <= 95 else t[:93] + '…'}" + (f" | {g['snip'][i][:80]}" if g["snip"].get(i) and len(t) < 40 else ""))
        if not g["ids"]:
            out.append("(없음)")
    return "\n".join(out)


def read_pick(text, got):
    """고른 항목 (보여 준 목록에 있는 것만)."""
    from .aiapi import parse_json
    have, out = {i: g["name"] for g in reversed(got) for i in g["ids"]}, []
    names = {g["name"] for g in got}
    for x in parse_json(text).get("pick") or []:
        i = re.sub(r"^사전\s*", "", _t(x.get("id") if isinstance(x, dict) else x, 20))
        if i in have and i not in [p["id"] for p in out]:
            el = _t(x.get("el"), 24) if isinstance(x, dict) else ""
            out.append({"id": i, "el": el if el in names else have[i]})
    return out[:PICK]


def first(got, each=2, most=6):
    """AI 없이: 요소마다 맨 앞의 것."""
    out = []
    for k in range(each):
        for g in got:
            if k < len(g["ids"]) and g["ids"][k] not in [p["id"] for p in out] and len(out) < most:
                out.append({"id": g["ids"][k], "el": g["name"]})
    return out


def sheet(c, study):
    """프롬프트 쓰는 AI에게 줄 사전 묶음."""
    out, room = [NOTE], ROOM
    if study.get("leave"):
        out.append("기본 설명으로 짧게만 쓰고 모델에 맡길 것: " + ", ".join(study["leave"]))
    from .dictfind import excerpt
    lost = [e["name"] for e in study["els"] if not any(p["el"] == e["name"] for p in study["pick"])]
    if lost:
        out.append("찾아보았지만 이 컷에 맞는 항목이 없는 것: " + ", ".join(lost))
    for p in study["pick"]:
        if p["id"] not in c.items:
            continue
        t = f"\n({p['el']}) " + excerpt(c, p["id"])
        if len(t) > room:
            break
        room -= len(t)
        out.append(t)
    return "\n".join(out)

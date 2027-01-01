"""프롬프트를 쓰기 전에 참고할 것을 고른다 (중간본 59). 파일과 화면을 모르는 글·규칙만 둔다.

순서: AI가 컷을 요소로 나누고 찾을 말을 정함 → 프로그램이 사전 전체에서 찾음(비용 없음) → AI가 제목을 훑어 읽을 항목을 고름 → 프로그램이 그 항목의 본문만 꺼내 프롬프트 쓰는 AI에게 함께 보냄.
- 찾기와 쓰기를 나눈다. 찾기는 빠짐없이 하고, 쓰는 것은 기본 설명만으로 잘 안 되는 요소로 한정한다. 입김·눈·바람·평범한 걷기는 사전 문장을 가져오면 오히려 과해졌다 (사용자 규칙 1의 1-2 ④).
- 사전 문장은 긴 프롬프트의 한두 줄이었다. 같은 비중으로만 쓰게 한다.
"""
from __future__ import annotations

import re

ELS, PICK, MUST = 5, 8, 4                                # 찾아볼 요소 수, 본문을 읽을 항목 수
ROOM = 14000                                    # 사전 본문을 보내는 글자 수
SIZE_PLAN, SIZE_CHOOSE = (3900, 900), (11000, 500)      # 두 번 묻는 데 드는 어림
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
   - words: 사전에서 찾을 말 1~4쌍. 사전에는 한국어 글과 영어 글이 섞여 있어 두 언어로 모두 찾는다. 한 쌍은 한 가지 뜻이고, ko와 en을 빠짐없이 채운다.
     ko: 한국어 낱말 하나. 문장이 아니라 낱말로 쓴다 (예: 절뚝임, 핸드헬드, 무릎 꿇기). 뜻이 갈리는 말은 괄호로 뜻을 적는다 (예: 눈(날씨), 눈(얼굴)).
     en: 같은 뜻으로 영어 프롬프트에 실제로 쓰일 말 1~3개 (예: limping, drags his leg)
2. leave: 기본 설명으로 영상 모델에 맡길 평범한 요소의 이름들 (예: 걷기, 입김, 내리는 눈, 바람, 표정). 찾아보지 않는다.
3. scene: 비슷한 장면을 찾을 한국어 낱말 2~3개 (장소, 사건, 인물의 처지)
   '사용자가 꼭 찾으라고 한 말'이 있으면 그 말은 프로그램이 따로 찾으니 els에 그 말만으로 된 요소를 또 만들지 않는다. 그 말과 함께 볼 구체적인 요소는 넣어도 된다.
   must: 그 말마다 하나씩, name은 적힌 글 그대로. words에는 그 말을 뜻별로 나눈 한국어·영어 짝을 넣는다. 한국어로 적혀 있든 영어로 적혀 있든 두 언어를 모두 채운다 (예: 이마의 피 → 이마/forehead, 피/blood). 그런 말이 없으면 빈 목록.
4. topics: 아래 자료 가운데 이 컷을 쓰는 데 도움이 될 것의 이름표, 최대 3개. 없으면 빈 목록.
5. form: 시작 화면의 표현 방식. 실사 | 2D | 3D | 스톱모션
6. lessons: '사용자의 교훈'이 있으면 이 컷을 쓸 때 정말 지켜야 하는 것의 번호, 최대 6개. 이 컷에 나오지 않는 일(예: 대사가 없는 컷의 입 모양, 혼자 있는 컷의 대열)에 대한 것은 고르지 않는다. 없으면 빈 목록.
7. mine: '성공한 내 컷'이 있으면 그 가운데 이번 컷과 동작의 종류, 카메라 움직임, 화면에 나오는 사람 수가 비슷해 쓰는 방식을 배울 만한 것의 번호, 최대 2개. 장소나 인물만 같은 것은 고르지 않는다. 없으면 빈 목록.
답은 JSON 하나로만 합니다."""
_W = {"type": "array", "items": _obj(name=_S, words={"type": "array", "items": _obj(ko=_S, en=_L)})}
PLAN_SCHEMA = _obj(els=_W, must=_W, leave=_L, scene=_L, topics=_L, form=_S, lessons={"type": "array", "items": {"type": "integer"}}, mine={"type": "array", "items": {"type": "integer"}})

CHOOSE = f"""당신은 성공한 영상 프롬프트를 모은 사전에서, 이번 컷에 참고할 항목을 고르는 사람입니다. 요소마다 찾은 항목의 번호와 제목, 맞은 구절을 모두 훑고, 본문을 읽어 볼 항목을 최대 {PICK}개 고릅니다.
- 이번 컷의 요소를 실제로 보여 주는 것만 고른다. 두 말이 한 항목 안에 따로 흩어져 있을 뿐이면 고르지 않는다 (뺨의 피를 찾는데 뺨에 입맞추는 장면).
- 이번 컷과 동작의 단계, 카메라의 거리와 움직임, 분위기가 비슷한 것을 고른다. 낱말만 같고 상황이 다른 것은 고르지 않는다.
- 이름 앞에 ★이 있는 요소는 사용자가 꼭 찾으라고 한 것이다. 이 컷에 쓸 수 있는 항목이 있으면 반드시 하나 이상 고른다.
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


LINK = set("a an the of on in at to with and his her their its from by into over".split())


def must(text, c=None):
    """'꼭 찾을 말' 칸의 글 → 요소들. 쉼표로 나누고, 띄어 쓴 말은 전체와 낱말을 함께 찾는다."""
    from .dictfind import JOSA
    out = []
    for w in re.split(r"[,，、/\n]+", str(text or "")):
        w = _t(w, 30)
        if not w or w in [e["name"] for e in out]:
            continue
        ws = [w]
        known = c is not None and bool(c.expand(w)[1]) and bool(re.search("[가-힣]", w))          # 사전의 한영 표에 있는 말은 나누지 않는다 (무릎 꿇기)
        for x in w.split(" ") if " " in w and not known else []:
            if x.lower() in LINK:
                continue
            j = next((j for j in sorted(JOSA, key=len, reverse=True) if re.search("[가-힣]", x) and x.endswith(j) and (len(x) - len(j) >= 2 or j == "에")), "")
            ws.append(x[:len(x) - len(j)] if j else x)
        en = [x for x in dict.fromkeys(ws) if re.fullmatch(r"[A-Za-z][A-Za-z \-']*", x)]
        out.append({"name": w, "ko": [x for x in dict.fromkeys(ws) if x not in en], "en": en, "must": True})
    return out[:MUST]


def ask_plan(brief, menu, want=(), lessons=(), mine=""):
    return "만들 내용\n" + brief + ("\n\n사용자가 꼭 찾으라고 한 말\n" + ", ".join(e["name"] for e in want) if want else "") + ("\n\n사용자의 교훈\n" + "\n".join(f"{i}. {r['word'][:70]}: {r['what'][:50]}" for i, r in enumerate(lessons, 1)) if lessons else "") + ("\n\n성공한 내 컷\n" + mine if mine else "") + "\n\n고를 수 있는 자료 (topics)\n" + "\n".join(f"- {k}: {v}" for k, v in menu.items())


def _t(x, n):
    return " ".join(str(x or "").split())[:n]


EN = r"[A-Za-z][A-Za-z \-']*"


def _flat(pairs):
    """뜻마다 묶은 말들 [[피, blood], …] → {ko, en, pairs}."""
    ws = [w for p in pairs for w in p]
    en = [w for w in dict.fromkeys(ws) if re.fullmatch(EN, w)]
    return {"ko": [w for w in dict.fromkeys(ws) if w not in en], "en": en, "pairs": pairs}


def join(want, told):
    """꼭 찾을 말에 AI가 붙인 한국어·영어 짝을 더한다. AI가 빠뜨린 말은 적은 그대로 찾는다 (한영 표로는 넓힌다)."""
    have = {e["name"].lower(): e for e in told}
    out = []
    for e in want:
        t = have.get(e["name"].lower())
        out.append(dict(e, **_flat([*t["pairs"], *([w] for w in (*e["ko"], *e["en"]))])) if t else e)
    return out


def read_plan(text):
    from .aiapi import parse_json
    d = parse_json(text)

    def many(k, long):
        out = []
        for e in d.get(k) or []:
            ps = []
            for p in (e.get("words") or [])[:4] if isinstance(e, dict) else []:
                if isinstance(p, dict):
                    en = [w for w in (_t(x, 40) for x in p.get("en") or []) if re.fullmatch(EN, w)][:3]
                    p = [*([_t(p["ko"], 24)] if _t(p.get("ko"), 24) else []), *en]
                    if p:
                        ps.append(p)
            if ps and _t(e.get("name"), long):
                out.append({"name": _t(e["name"], long), **_flat(ps)})
        return out
    return {"mine": list(dict.fromkeys(int(x) - 1 for x in d.get("mine") or [] if isinstance(x, (int, float)) and x >= 1))[:2], "lessons": [int(x) - 1 for x in d.get("lessons") or [] if isinstance(x, (int, float)) and x >= 1][:6], "els": many("els", 24)[:ELS], "must": many("must", 30)[:MUST], "leave": [w for w in (_t(x, 20) for x in d.get("leave") or []) if w][:8], "scene": [w for w in (_t(x, 16) for x in d.get("scene") or []) if w][:3],
            "topics": [str(x) for x in d.get("topics") or []][:4], "form": d.get("form") if d.get("form") in FORMS else "실사"}


def table(c, got):
    """고르는 AI에게 보일 목록: 요소마다 번호 · 제목 · 맞은 구절."""
    out = []
    for g in got:
        out.append(f"■ {'★ ' if g.get('must') else ''}{g['name']} — 찾은 말: {', '.join([*g['ko'], *g['en']][:10])} · {g['n']}개 걸림")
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
            el = _t(x.get("el"), 32).lstrip("★ ") if isinstance(x, dict) else ""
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

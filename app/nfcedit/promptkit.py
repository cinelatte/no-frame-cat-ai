"""프롬프트 스킬(워크숍 자료)에서 이번 컷에 필요한 장만 골라 AI에게 보내고, 스킬의 검사를 한다 (중간본 59). 파일과 화면은 모른다.

- 자료는 kit/*.md 원문 그대로. 모두 보내면 비용과 시간이 늘어, 컷에 맞는 주제 몇 개만 고른다 (TOPICS).
- 연결 컷은 끝에서 뒤 컷의 첫 화면에 닿아야 한다. 자료의 '컷 순간까지 카메라가 움직이게'와 부딪치므로 끝 화면이 있을 때는 따르지 말라고 함께 적는다.
- 표정을 근육으로 쓰는 장(acting 2장)은 넣지 않는다: 사용자의 시험에서 과하게 찡그렸다 (교훈 가-3).
- 자료는 Seedance 2.5에서 시험한 것이다. Kling에는 모델과 상관없는 주제(any)만 보낸다.
"""
from __future__ import annotations

import functools
import os
import re

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit")
A, C, D, M = "action", "camera", "acting-and-dialogue", "multi-shot-and-continuity"
# 주제: (보이는 이름, 고르는 AI에게 줄 설명, [(파일, 장, 소제목)], Kling에도, 글에서 스스로 알아보는 말)
TOPICS = {
    "camera_quiet": ("차분한 카메라", "대화나 조용한 장면의 카메라", [(C, 6, ""), (C, 7, "Quiet")], True, r"대화|조용|멈춘 카메라|고정|locked frame|static|talk|dialogue"),
    "camera_smooth": ("매끄럽게 움직이는 카메라", "따라가기·돌기·날아가기처럼 매끄럽게 멀리 움직이는 카메라", [(C, 6, ""), (C, 7, "Smooth")], True, r"돌아|돌면서|오르|내려오|드론|날아|트래킹|orbit|tracking|crane|drone|fly"),
    "camera_hand": ("손에 든 카메라", "핸드헬드, 달리는 카메라, 군중 속 카메라", [(C, 6, ""), (C, 7, "Handheld")], True, r"핸드헬드|들고 찍|흔들리는 카메라|handheld|shoulder[- ]mounted"),
    "view": ("화각과 크기", "렌즈 느낌, 샷 크기, 높이를 새로 정해야 할 때", [(C, 3, ""), (C, 4, "")], True, r"클로즈업|광각|망원|올려다|내려다|close[- ]?up|wide shot|low angle|high angle"),
    "device": ("이름 있는 카메라 기법", "돌리 줌, 크래시 줌, 휘프 팬 같은 특수한 움직임", [(C, 10, "")], True, r"돌리 ?줌|크래시|휘프|줌|dolly zoom|crash zoom|whip"),
    "light": ("얼굴의 그늘 쪽에서 찍기", "빛의 방향이 중요하거나 얼굴이 밋밋할 때", [(C, 8, "")], True, r"역광|그늘|촛불|달빛|backlit|rim light|shadow side"),
    "eyes": ("시선", "눈과 시선이 중요한 연기", [(D, 3, "")], True, r"눈빛|시선|바라보|쳐다|gaze|looks? (?:at|up|down)|eyes"),
    "line": ("대사", "말하는 장면", [(D, 4, ""), (D, 5, "")], False, r"대사|말한다|말하|외친|소리친|says|shouts|speaks|\"[^\"\n]{3,}\""),
    "listen": ("듣는 사람과 배경 인물", "듣는 사람이나 뒤의 사람이 함께 보일 때", [(D, 6, "")], True, r"듣는|듣고|뒤에 선|listens|listener|in the background"),
    "strain": ("숨참·지침·아픔·두려움", "숨이 차거나 다치거나 지치거나 겁먹은 몸", [(D, 7, "")], True, r"숨이 차|헐떡|지친|지쳐|다친|부상|절뚝|두려|겁|exhausted|out of breath|limp|injured|afraid|panting"),
    "body": ("몸 동작", "앉기, 일어서기, 돌아서기, 집기 같은 몸 동작", [(D, 8, "")], True, r"앉|일어서|일어나|치켜|손을|팔을|내린다|무릎|돌아서|돌아본|집어|내려놓|sits?|stands? up|kneels?|turns?|picks? up"),
    "strike": ("치고받는 동작과 무게", "때리기, 밀치기, 부딪침, 무기 다루기", [(A, 2, ""), (A, 3, "")], True, r"때리|주먹(?:질|으로|을 날)|밀치|부딪|싸우|격투|칼(?!라)|막아|strike|punch|shove|hits?\b|fight|block"),
    "hold": ("물건을 쥐거나 옮기기", "물건을 건네거나 던지거나 옮기거나 여러 명이 물건을 들 때", [(A, 4, ""), (M, 4, "")], True, r"건네|던지|들고|쥐|문을 열|밀어|hands? (?:over|him|her)|throws?|carr(?:y|ies)|opens? the"),
    "fall": ("떨어지기·구르기", "넘어짐, 추락, 구르기, 공중 동작", [(A, 5, ""), (A, 3, "")], True, r"넘어|쓰러|추락|떨어|구르|뛰어내|falls?|tumbl|rolls?|collapse"),
    "move": ("움직이면서 다른 일 하기", "달리거나 걸으면서 말하거나 무언가를 할 때, 추격", [(A, 1, ""), (A, 6, "")], True, r"달리면서|걸으면서|추격|쫓|도망|달려|뛰어|chase|runs?\b|running|while walking"),
    "slow": ("느린 화면", "슬로모션", [(A, 7, "")], True, r"슬로|느린 화면|느리게|slow motion"),
    "crowd": ("여러 명·군중", "여러 명이 함께 걷거나 뛰거나 모여 있을 때", [(A, 8, "")], True, r"군중|대열|행군|부대|대원들|여러 명|사람들|crowd|column of|soldiers|the men|troop"),
    "creature": ("동물·생물", "동물이나 상상의 생물", [(A, 9, "")], True, r"고양이|개가|말이|늑대|괴물|동물|cat\b|dog\b|horse|wolf|creature|animal"),
    "big": ("아주 넓은 장소", "아주 크고 넓은 장소의 크기를 보여 줄 때", [(A, 11, "")], True, r"광활|거대한|넓은 (?:벌판|평원|바다)|vast|enormous|huge"),
    "cuts": ("한 영상 안의 여러 숏", "한 영상 안에서 화면이 바뀔 때", [(M, 3, ""), (M, 5, ""), (M, 6, "")], False, r"$^"),
}
MOST, ROOM = 3, 11000             # 한 번에 보내는 주제 수와 글자 수

NOTE = """워크숍 자료 (영어 원문에서 이번 컷에 맞는 장만). 쓰는 법을 참고하는 자료이고, 앞의 규칙과 부딪치면 앞의 규칙을 따른다.
- 예시 속 사람·장소·물건(식당, Mara, 보온병)은 가져오지 않는다. 말투와 짜임만 참고한다.
- 자료에서 'operator'라고 쓴 곳은 'the camera'로 쓴다(사람이 그려질 수 있다)."""
END = "- 이 컷은 끝 화면에 닿아야 한다. 자료의 '컷 순간까지 움직인다(still moving at the cut)'는 따르지 말고, 마지막 초에 끝 화면에 도착하게 쓴다."


@functools.lru_cache(maxsize=None)
def chapter(name, n, sub=""):
    """자료 파일의 한 장(또는 그 안의 소제목 하나)."""
    with open(os.path.join(HERE, name + ".md"), encoding="utf-8") as f:
        t = f.read()
    m = re.search(rf"^## {n}\. .*?(?=^## \d|\Z)", t, re.M | re.S)
    if not m:
        raise KeyError(f"{name} {n}")
    s = m[0].strip()
    if sub:
        g = re.search(rf"^### [^\n]*{re.escape(sub)}.*?(?=^### |\Z)", s, re.M | re.S)
        if not g:
            raise KeyError(f"{name} {n} {sub}")
        return s.split("\n", 1)[0] + "\n" + g[0].strip()
    return s


def menu(model, cuts=0):
    """고르는 AI에게 보일 주제들."""
    return {k: v[1] for k, v in TOPICS.items() if (v[3] or model != "kling") and (k != "cuts" or cuts)}


def guess(text, model, cuts=0):
    """AI 없이 글에서 주제 고르기 (많이 걸리는 것부터)."""
    ok = menu(model, cuts)
    n = {k: len(re.findall(TOPICS[k][4], text, re.I)) for k in ok}
    got = sorted((k for k in n if n[k]), key=lambda k: -n[k])
    cam = [k for k in got if k.startswith("camera_")][1:]                                      # 카메라는 한 가지 방식만
    return tidy((["cuts"] if cuts else []) + [k for k in got if k not in cam], model, cuts)


def tidy(keys, model, cuts=0):
    ok, out, cam = menu(model, cuts), [], False
    for k in keys:
        if k in ok and k not in out and not (cam and k.startswith("camera_")):
            cam |= k.startswith("camera_")
            out.append(k)
    return out[:MOST]


def text(keys, end=False):
    """고른 주제의 원문 묶음 (같은 장은 한 번만, 너무 길면 뒤의 주제를 뺀다) → (글, 실제로 넣은 주제들)."""
    out, seen, used, room = [], set(), [], ROOM
    for k in keys:
        new = [p for p in TOPICS[k][2] if p not in seen]
        ps = [chapter(*p) for p in new]
        n = sum(map(len, ps))
        if used and n > room:
            continue
        seen |= set(new)
        room -= n
        used.append(k)
        out += ps
    return ("\n".join([NOTE, *([END] if end else [])]) + "\n\n" + "\n\n".join(out) if out else ""), used


# ── 스킬의 검사 (scripts/check_prompt.py에서 연결 컷에도 맞는 것) ─────────────────
_CAM = re.compile(r"\b(?:the )?(?:camera|frame)\b[^.;\n]{0,50}?\b(holds?|settles?|stands? still|eases?|creeps?|crawls?|glides?|barely)\b", re.I)
_WORDS = [
    (re.compile(r"\b(tripod|gimbal|steadicam|dolly track|dolly|slider|crane|rails|camera rig|on a rig)\b", re.I), "촬영 장비 이름이 화면에 그려질 수 있습니다", "장비 대신 화면이 어떻게 움직이는지로 쓰기"),
    (re.compile(r"\b(shaky|jittery|documentary[- ]style)\b", re.I), "흔들림 효과가 억지로 걸릴 수 있습니다", "화면을 흔드는 몸의 움직임(걸음, 숨)으로 쓰기"),
    (re.compile(r"\b(freezes|frozen|holds? the pose|holds? still|stands? motionless)\b", re.I), "사진처럼 굳을 수 있습니다", "멈춤을 살아 있는 동작(본다, 숨 쉰다)으로 쓰기"),
    (re.compile(r"\b(centered|centred|symmetrical|one-point perspective|square to the lens|almost into the lens)\b", re.I), "정면을 보고 가운데 선 밋밋한 화면이 될 수 있습니다", "머리가 화면 가운데에서 어느 쪽인지로 쓰기"),
    (re.compile(r"\bas if\b", re.I), "견준 것이 화면에 그려질 수 있습니다", "보이는 모습만 쓰기"),
    (re.compile(r"\b(?:in the style of|inspired by|homage to|as in the (?:film|movie|series|game))\b", re.I), "다른 작품을 가리키는 말은 모델이 알아듣지 못하거나 엉뚱한 것을 그릴 수 있습니다", "그 기법을 쉬운 말로 풀어 쓰기"),
    (re.compile(r"\b\d+\s?mm\b"), "렌즈 mm 숫자는 화면에 잘 반영되지 않습니다", "화면에 보이는 모습이나 화각(about 47° view)으로 쓰기"),
    (re.compile(r"\bf/\d(?:\.\d)?|\bISO\s?\d+|\b\d+(?:\.\d+)?\s?IRE\b|\b(?:\d+|one|two|three|half a) (?:full )?stops?\b(?= (?:under|over|below|above|down|up|dark|bright))", re.I), "노출 수치로는 밝기가 잘 맞지 않습니다", "빛이 오는 쪽과 어두운 넓이로 쓰기"),
]
_QUOTE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|\{([^}\n]+)\}')
EN_MAX, KO_MAX = 3.5, 8.0        # 1초에 말할 수 있는 양: 영어 낱말(스킬의 기준) · 한국어 글자(소리마디, 빠른 말의 어림값)


def check(t, sec):
    """→ [(lv, 글, 걸린 말)]."""
    out, body = [], _QUOTE.sub(lambda m: '"' + " " * (len(m[0]) - 2) + '"', t)
    m = _CAM.search(body)
    if m and "locked frame" not in body.lower():
        out.append(("warn", "카메라가 멈춘 듯 굳을 수 있습니다 → 멈춘 화면이 맞으면 locked frame, 아니면 언제 얼마나 움직이는지로 쓰기", m[1]))
    for p, why, how in _WORDS:
        m = p.search(body)
        if m:
            out.append(("warn", f"{why} → {how}", m[0]))
    for s in re.split(r"(?<=[.!?])\s+|\n", body):
        g = re.search(r"towards? the (left|right)(?: edge)? of the frame[^.;]*?\b(left|right) shoulder (?:is )?(?:nearest|closest)", s, re.I)
        if g and g[1].lower() != g[2].lower():
            out.append(("bad", f"몸의 방향이 서로 어긋납니다. 화면 {'오른쪽' if g[1].lower() == 'right' else '왼쪽'}으로 돌아서면 {'오른쪽' if g[1].lower() == 'right' else '왼쪽'} 어깨가 카메라에 가깝습니다", g[0][:60]))
            break
    said = list(dict.fromkeys(x for g in _QUOTE.findall(t) for x in g if x))
    en = sum(len(re.findall(r"[A-Za-z']+", x)) for x in said if len(re.findall(r"[A-Za-z']+", x)) > 2 and not re.search("[가-힣]", x))
    ko = sum(len(re.findall("[가-힣]", x)) for x in said)
    if sec and (en / sec > EN_MAX or ko / sec > KO_MAX):
        out.append(("warn", f"대사가 {sec}초 안에 말하기에는 깁니다 ({f'영어 {en}단어' if en / sec > EN_MAX else f'한국어 {ko}글자'}) → 길이를 늘리거나 대사를 줄이기", ""))
    return out

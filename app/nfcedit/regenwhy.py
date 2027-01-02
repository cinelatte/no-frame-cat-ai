"""마음에 안 드는 이유와, 영상·프롬프트 견주기 (중간본 60). 파일과 화면을 모르는 글·규칙만 둔다.

이유를 고른다 → AI가 만든 영상의 화면들과 그때 쓴 프롬프트를 한 문장씩 견준다 → 지켜지지 않은 문장과 까닭을 찾는다 →
글이 문제면 그 문장만 고치고, 글은 맞는데 그번 결과가 나빴던 것이면 고치지 않고 그렇게 알린다.
같은 일을 두고 교훈 초안을 한 줄 쓴다. 초안은 되풀이될 때만 사용자에게 후보로 보인다.
"""
from __future__ import annotations

from .regenscan import _S, _obj, _t

REASON = {"act": "동작이 다름", "cam": "카메라가 다름", "face": "얼굴이 변함", "color": "색·빛이 다름", "extra": "없던 것이 나오거나 빠짐", "join": "앞뒤와 튐", "stiff": "굳거나 어색함"}
SIZE_JUDGE = (11000, 1500)                              # 견주기 한 번 어림
SHOTS = 10                                              # 만든 영상에서 보내는 화면 수
MARK = ("ok", "part", "no", "unseen")

JUDGE = """당신은 AI가 만든 영상을 프롬프트와 견주는 검사원입니다. 영상에서 시간 순으로 뽑은 정지 화면들, 그 영상을 만든 프롬프트, 사용자가 고른 '마음에 안 드는 이유'를 받습니다. 화면에 보이는 것만 근거로 답합니다.
1. marks: 프롬프트에서 화면으로 확인할 수 있는 문장을 순서대로 최대 12개 고른다. 머리줄, REFERENCES, 소리, 음악 문장은 뺀다. text는 프롬프트의 문장을 글자 그대로 옮긴다.
   got: ok 그대로 나옴 | part 일부만 | no 나오지 않았거나 다르게 나옴 | unseen 화면만으로는 알 수 없음
   why: 무엇이 어떻게 보이는지 한국어 존댓말 한 문장 (ok면 빈 글)
2. cause: 사용자가 고른 이유가 어디에서 왔는지.
   prompt: 문장이 모호하거나, 서로 부딪치거나, 빠졌거나, 모델이 다르게 읽을 만하다. 고칠 문장이 있다.
   luck: 필요한 것이 분명하게 적혀 있고 부딪치는 문장도 없다. 같은 글로 다시 만들면 나아질 수 있다.
   setup: 글로는 풀 수 없다. 길이가 모자라거나 시작·끝 화면, 첨부가 맞지 않는다.
   확실하지 않으면 prompt로 하지 말고 luck으로 한다. 억지로 고칠 곳을 만들지 않는다.
3. say: 무엇이 왜 잘못됐는지 쉬운 한국어 존댓말 한두 문장
4. fixes: cause가 prompt일 때만. 고칠 문장(text, 글자 그대로. 빠진 것이면 빈 글)과 어떻게 고칠지(how, 한국어 한 문장). 이유와 상관없는 문장은 넣지 않는다. 최대 4개
5. lesson: 이 일에서 다음 컷에도 쓸 수 있는 것 한 줄. cause가 prompt일 때만 채우고, 아니면 모두 빈 글로 둔다. 이 컷의 인물 이름과 장소 이름은 쓰지 않는다.
   word: 문제가 된 말이나 상황 (영어 프롬프트의 짧은 구절이면 그 구절, 최대 6낱말) / what: 그렇게 쓰면 생긴 일, 한국어로 짧게 / how: 대신 쓰는 방식, 한국어로 짧게
6. same: '이미 적어 둔 것'에 같은 까닭의 같은 일이 있으면 그 번호, 없으면 0. 낱말이 달라도 같은 일이면 같은 것으로 본다.
답은 JSON 하나로만 합니다."""
JUDGE_SCHEMA = _obj(marks={"type": "array", "items": _obj(text=_S, got={"type": "string", "enum": list(MARK)}, why=_S)}, cause={"type": "string", "enum": ["prompt", "luck", "setup"]}, say=_S,
                    fixes={"type": "array", "items": _obj(text=_S, how=_S)}, lesson=_obj(word=_S, what=_S, how=_S), same={"type": "integer"})

FIX = """지금 할 일은 새로 쓰는 것이 아니라, 만든 영상에서 지켜지지 않은 문장만 고치는 것이다.
- '고칠 곳'에 적힌 문장만 고치거나, 빠진 것이면 한 문장을 더한다. 나머지 문장은 글자 하나 바꾸지 않고 순서도 그대로 둔다.
- '잘 나온 문장'은 절대로 바꾸지 않는다.
- 같은 말을 더 세게 되풀이하지 않는다. 모델이 다르게 읽지 않게, 몇 초에 화면 어디에 무엇이 보이는지로 바꿔 쓴다.
- 새로 묻지 않는다 (ask는 빈 목록). about에는 무엇을 왜 고쳤는지만 1~2문장으로 쓴다."""


def codes(xs):
    return [c for c in REASON if c in set(xs or [])]


def names(xs):
    return ", ".join(REASON[c] for c in codes(xs))


def ask(prompt, why, note, sec, known=(), part=None):
    """견주는 AI에게 줄 글 (화면은 따로)."""
    out = [f"만든 영상: {sec}초", "사용자가 고른 마음에 안 드는 이유: " + (names(why) or "(고르지 않음)") + (f"\n사용자가 적은 말: {note}" if note else ""), "이 영상을 만든 프롬프트\n" + prompt]
    if part:
        out.insert(1, f"이 영상은 {part[2]:.1f}초짜리 원본에서 {part[0]:.1f}~{part[1]:.1f}초만 잘라 낸 조각이고, 프롬프트는 {part[2]:.1f}초 전체의 글이다. 이 구간 밖에서 일어나는 일을 말하는 문장은 지켜지지 않은 것이 아니므로 marks에 넣지 않고, 까닭이나 교훈으로도 삼지 않는다.")
    if known:
        out.append("이미 적어 둔 것\n" + "\n".join(f"{i}. {k['word']}: {k['what']}" + (f" → {k['how']}" if k.get("how") else "") for i, k in enumerate(known, 1)))
    return "\n\n".join(out)


def read(text, prompt, n=0):
    """견주기의 답 → {"marks", "cause", "say", "fixes", "lesson" | None, "same"(0이면 새것)}."""
    from .aiapi import parse_json
    d = parse_json(text)
    flat = " ".join(prompt.split())
    marks = [{"text": _t(x.get("text"), 400), "got": x.get("got") if x.get("got") in MARK else "unseen", "why": _t(x.get("why"), 200)} for x in d.get("marks") or [] if isinstance(x, dict)]
    marks = [m for m in marks if m["text"] and " ".join(m["text"].split()) in flat][:12]           # 프롬프트에 없는 문장은 지어낸 것이다
    fixes = [{"text": _t(x.get("text"), 400), "how": _t(x.get("how"), 240)} for x in d.get("fixes") or [] if isinstance(x, dict)]
    fixes = [f for f in fixes if f["how"] and (not f["text"] or " ".join(f["text"].split()) in flat)][:4]
    cause = d.get("cause") if d.get("cause") in ("prompt", "luck", "setup") else "luck"
    if cause == "prompt" and not fixes:
        cause = "luck"
    le = d.get("lesson") if isinstance(d.get("lesson"), dict) else {}
    le = {"word": _t(le.get("word"), 80), "what": _t(le.get("what"), 160), "how": _t(le.get("how"), 200)}
    same = d.get("same") if isinstance(d.get("same"), int) and 0 < d["same"] <= n else 0
    return {"marks": marks, "cause": cause, "say": _t(d.get("say"), 300), "fixes": fixes if cause == "prompt" else [], "lesson": le if cause == "prompt" and le["word"] and le["what"] else None, "same": same}


def fix_text(j):
    """고쳐 쓰는 AI에게 줄 글."""
    ok = [m["text"] for m in j["marks"] if m["got"] == "ok"]
    return ("고칠 곳\n" + "\n".join(f"- {f['text'] or '(빠져 있음)'} → {f['how']}" for f in j["fixes"]) +
            "\n\n영상에서 확인한 것\n" + "\n".join(f"- {m['text']}: {m['why']}" for m in j["marks"] if m["got"] in ("no", "part")) + ("\n\n잘 나온 문장 (바꾸지 않는다)\n" + "\n".join("- " + x for x in ok) if ok else ""))


def told(why, note):
    """지금 컷이 마음에 안 드는 이유를 프롬프트 쓰는 AI에게 (다시 만들기)."""
    if not codes(why) and not (note or "").strip():
        return ""
    return "지금 컷이 마음에 들지 않는 이유 (새 영상에서는 이렇게 되면 안 된다)\n- " + (names(why) or "(고르지 않음)") + (f"\n- 사용자의 말: {note.strip()}" if (note or "").strip() else "") + \
        "\n- 원래 프롬프트가 있으면 이 이유와 관련된 문장을 찾아 고치고, 상관없는 문장은 살린다. 이유를 프롬프트에 옮겨 적지 말고, 되어야 할 상태로 쓴다."

"""연결 컷 생성 (중간본 53, 54): 첨부 구성 · 기본 프롬프트 · AI에게 묻는 글 · 내기 전 검사. 파일이나 화면을 다루지 않는다 (regendesk.py가 한다).

만들 내용 o (dict):
  kind    redo(컷 다시 만들기) | link(두 컷 사이 연결 컷)
  model   seedance | kling        sec 생성 길이(초, 정수)      res 해상도      sound 소리 켬
  before  앞 컷과 cont(이어짐) | shot(다른 장면) | none(앞 컷 없음)      after 뒤 컷과 (같음)
  ratio   16:9 등     cuts 컷 안에서 장면이 바뀌는 횟수
  adds    더 넣은 첨부 [{"type"(ADD), "name", "who", "take", "leave", "line"}]       defects [{"code", "box", "what", "on"}]
  qa      AI의 질문과 사용자의 답 [{"q", "a"}]
  prompt  원래(또는 앞 컷) 프롬프트     action 이 컷에서 일어날 일
  fixes   만들기 전에 확인한 것과 고른 해결 방법 (regenscan.read의 줄들)

모델마다 첨부가 다르다 (2026-12-28 Higgsfield 모델 정보로 확인):
- Seedance 2.5: 4~30초, 480p는 초안. 이어 만들기(Extend)는 영상을 원본으로 받고 새로 만든 부분만 돌려준다. 이미지는 참고로만.
- Kling 4.0: 3~30초, 이어 만들기 없음. 시작·끝 화면으로 만들며, 그 방식에서 더 넣은 이미지는 시트가 아니라 '중간 장면'이 된다 → 인물은 Element로.
"""
from __future__ import annotations

import math
import re

from . import promptkit, regenscan

MODELS = {
    "seedance": {"name": "Seedance 2.5", "head": "SEEDANCE 2.5", "min": 4, "max": 30, "res": ["480p", "720p", "1080p", "4k"], "res0": "480p", "sound": True},
    "kling": {"name": "Kling 4.0", "head": "KLING 4.0", "min": 3, "max": 30, "res": ["720p", "1080p", "4k"], "res0": "1080p", "sound": False},
}
METHODS = {
    "extend": ("영상 이어 만들기 (Extend) · 앞으로", "앞 컷 영상의 마지막 화면에서 그대로 이어 만듭니다. 결과에는 새로 만든 부분만 들어옵니다."),
    "ref": ("참고(레퍼런스)로 만들기", "이 컷의 첫 화면에서 시작하도록 이미지로 알려 줍니다."),
    "frames": ("시작·끝 화면으로 만들기", "Kling 4.0에는 이어 만들기가 없어, 앞 컷의 마지막 화면을 시작 화면으로 넣습니다."),
}
# 더 넣을 수 있는 첨부. 종류마다 가져올 것 / 가져오지 않을 것이 정해져 있고, 사용자가 고쳐 쓰면 그 글이 들어간다.
# (이름, 파일 종류, 가져올 것, 가져오지 않을 것, 프롬프트에 쓰는 줄, 이름 칸에 보이는 예)
ADD = {
    "sheet": ("캐릭터 시트", "image", "얼굴과 고유한 특징, 머리, 옷, 장비의 모양", "배경, 밝기, 선 자세, 여러 모습을 늘어놓은 배치",
              "{who} face, hair, clothing and equipment only. Do not take its background, its brightness, its standing poses or its layout of several views.", "누구인지 (예: 장군)"),
    "place": ("장소", "image", "장소의 모양, 벽과 바닥, 놓인 물건, 조명", "사람, 구도, 카메라 위치",
              "the place only: its walls, ground, fixed objects and light. Do not take any person, the framing or the camera position from it.", "어디인지 (예: 회의장)"),
    "prop": ("소품", "image", "물건의 모양, 재질, 색, 크기", "배경, 물건을 든 손과 사람",
             "the object only: its shape, material, colour and size. Do not take its background, or any hand or person holding it.", "무엇인지 (예: 마이크)"),
    "motion": ("동작 영상", "video", "동작의 순서, 빠르기, 무게감", "인물, 옷, 장소, 카메라, 빛",
               "the movement only: the order, the pace and the weight of the action. Do not take any person, clothing, place, camera or light from it.", "어떤 동작인지 (예: 주먹 내리기)"),
    "voice": ("목소리", "audio", "목소리의 음색, 나이, 말투", "말의 내용, 주변 소리",
              "the voice only: its tone, age and way of speaking. Do not repeat its words or take its background sound.", "누구 목소리인지 (예: 장군)"),
    "sound": ("소리", "audio", "소리의 종류와 느낌", "음악, 말소리",
              "the sound only: what kind of sound it is and how it feels. Do not take any music or speech from it.", "어떤 소리인지 (예: 바람)"),
    "free": ("직접 적기", "any", "", "", "", "무엇인지"),
    "orig": ("원래 레퍼런스", "any", "", "", "", ""),                       # 이 컷을 만들 때 쓴 것 (중간본 60-2). 설명은 원래 프롬프트의 줄
}
ADD_MAX = {"image": 30, "video": 10, "audio": 10}      # Seedance 2.5가 한 번에 받는 수 (2026-12-28 모델 정보)
KIND_KO = {"image": "이미지", "video": "동영상", "audio": "오디오"}
MUSIC, SUBS = "No music, no music effects, only SFX.", "No subtitles."      # STYLE 묶음의 한 줄 (중간본 59: 워크숍 방식. 음악을 막는 다른 문장은 함께 쓰지 않는다)
HOLD = "POSITIVE CONSTRAINTS"                                             # 맨 끝의 '지킬 것' 2~3줄 (FAIL TEST와 AVOID 목록 대신)
HOLD_MAX = 3

# 결함마다 '되어야 할 상태'로 쓰는 문장 (하지 말라는 말을 쓰면 그 모양을 오히려 부를 수 있다)
FIX = {
    "hand": "Every hand keeps the shape of one natural human hand with five fingers, in every frame.",
    "face": "Every face keeps the same natural features and proportions in every frame; the eyes and the mouth stay in their places.",
    "body": "Every person has one head, two arms and two legs, joined naturally, in every frame.",
    "text": "Signs, papers and uniforms carry only the marks they already have.",
    "pop": "Everyone and everything in the shot is there from the first frame; people leave only by walking out past the edge of the frame.",
    "ghost": "Every person and every object is solid in every frame.",
    "collapse": "Every object keeps its own shape and size in every frame.",
}


SLACK = .1               # 4초로 만든 영상은 실제로 4.04초일 때가 있다 — 한두 장 차이로 한 단계 길게 만들지 않는다


def ask_sec(model, need):
    """필요한 길이(초) → 생성 길이."""
    return limit(model, math.ceil(need - SLACK))


def limit(model, sec):
    m = MODELS[model]
    return int(min(m["max"], max(m["min"], sec)))


def method(o):
    if o["model"] == "kling":
        return "frames"
    return "extend" if o["kind"] == "link" or (o["before"] == "cont" and "prev" not in (o.get("noframe") or [])) else "ref"


def cont(o, side):
    return o["kind"] == "link" or o[side] == "cont"


def items(o, ghost=False):
    """첨부 목록 [{id, key, tag, kind, token, title, take, leave, en}] — 넣는 순서대로, 번호는 종류마다 1부터. ghost: 뺀 것도 그 자리에 (off, 번호 없음)."""
    m, out, no = method(o), [], set(o.get("noframe") or []) if o["kind"] == "redo" and o["model"] != "kling" else set()

    def add(iid, kind, title, take, leave, en, off=False, key="", tag="", **kw):
        off = off or iid in no
        if off and not ghost:
            return
        n = 1 + sum(x["kind"] == kind and not x["off"] for x in out)
        out.append({"id": iid, "key": key or iid, "tag": tag or title, "kind": kind, "token": "" if off else f"@{KIND_KO[kind]} {n}", "title": title, "take": take, "leave": leave, "en": en, "off": off, **kw})

    def adds(orig):
        many, k = sum(a["type"] == "sheet" and not a.get("off") for a in o["adds"]) > 1, 0
        for i, a in enumerate(o["adds"]):
            if (a["type"] == "orig") != orig:
                continue
            name, _kind, take, leave, en, _ex = ADD[a["type"]]
            k += a["type"] == "sheet" and not a.get("off")
            en = en.replace("{who}", f"person {k}'s" if many else "the main person's")
            if orig:
                take, en = "원래 프롬프트에 적힌 대로", a["orig"]["line"] or "used exactly as the text says."
            elif own(a):                                            # 사용자가 고쳐 쓴 글 (비운 칸은 정해진 글)
                take, leave = a.get("take") or take, a.get("leave") or leave
                en = f"only this: {take or a.get('who') or 'what it shows'}." + (f" Do not take: {leave}." if leave else "")
            if a.get("line") and a.get("line_of") == mark(a):       # AI가 그 글을 영어로 옮긴 줄 (글을 고치면 버린다)
                en = a["line"]
            title = (a["who"] or name) if a["type"] in ("free", "orig") and a.get("who") else name + (" · " + a["who"] if a.get("who") else "")
            add(f"add{i}", a["kind"], title, take or "(적어 주세요)", leave or "—", en, off=bool(a.get("off")), key=a.get("uid", ""), tag=a.get("tag", ""), add=i, type=a["type"], empty=not (a["path"] or a.get("media")))
    if m == "extend" or (ghost and "prev" in no and o["before"] == "cont"):
        add("prev", "video", "앞 컷 영상", "마지막 화면, 인물과 자세, 장소, 렌즈, 빛과 색", "앞부분의 동작과 대사",
            "the shot to extend. This take extends {t} forward from its last frame and does not repeat it. It sets the people, their poses, the place, the lens, the light and the colour. "
            "Do not repeat its dialogue or its earlier action.")
    if m != "frames":
        adds(True)
    if m == "extend":
        pass
    elif m == "frames" and cont(o, "before"):
        add("prevlast", "image", "시작 화면 (앞 컷의 마지막 화면)", "첫 화면 그대로: 구도, 인물, 장소, 빛과 색", "—",
            "the first frame. The shot begins exactly on this picture: the same framing, the same people and poses, the same place, light and colour.")
    elif not ("prev" in no and o["before"] == "cont"):            # 앞 컷 영상을 뺐다고 지금 컷의 첫 화면이 대신 들어오지는 않는다
        add("first", "image", "시작 화면 (지금 컷의 첫 화면)", "첫 화면 그대로: 구도, 인물, 장소, 빛과 색", "—",
            "the first frame. The shot begins exactly on this picture: the same framing, the same people and poses, the same place, light and colour.")
    if cont(o, "after"):
        add("nextfirst", "image", "끝 화면 (뒤 컷의 첫 화면)", "마지막 순간의 구도와 자세", "처음과 중간 장면에는 쓰지 않음",
            "the last frame. At {sec} seconds the picture arrives at this framing, with everyone in the same place, pose and size. It is not used before the end.")
    if m != "frames":
        adds(False)
    was = {f"@{KIND_KO[a['orig']['kind']]} {a['orig']['n']}": a for a in o["adds"] if a["type"] == "orig"}
    now = {x["key"]: x["token"] for x in out}
    for x in out:
        if x.get("type") == "orig":                                # 설명 줄 안에서 부르는 다른 첨부의 번호도 이번 것으로
            x["en"] = TOKEN.sub(lambda g: (lambda a: now.get(a["uid"]) or a["tag"] if a else g[0])(was.get(f"@{g[1]} {g[2]}")), x["en"])
    for x in out:
        x["en"] = f"{x['token']} — " + x["en"].replace("{t}", x["token"]).replace("{sec}", str(o["sec"]))
    return out


def own(a):
    """가져올 것·가져오지 않을 것을 사용자가 고쳐 썼는지. 빈칸은 고친 것이 아니라 정해진 글을 쓴다는 뜻이다."""
    d = ADD[a["type"]]
    return a["type"] == "free" or (a.get("take") or d[2], a.get("leave") or d[3]) != (d[2], d[3])


def mark(a):
    return "|".join([a["type"], a.get("who", ""), a.get("take", ""), a.get("leave", "")])


def to_line(o):
    """AI가 영어 한 줄로 옮겨 줄 첨부들: 사용자가 이름이나 글을 적은 것 (시트가 한 장이면 정해진 줄로 충분하다)."""
    one = sum(a["type"] == "sheet" and not a.get("off") for a in o["adds"]) == 1
    return [x for x in items(o) if "add" in x and x["type"] != "orig" and (own(o["adds"][x["add"]]) or (o["adds"][x["add"]].get("who") and not (x["type"] == "sheet" and one)))]


def head(o):
    m = MODELS[o["model"]]
    one = "" if o.get("cuts") else " · ONE CONTINUOUS SHOT, no cuts."
    return f"{m['head']} · {o['res']}{' (Draft)' if o['model'] == 'seedance' and o['res'] == '480p' else ''} · {o['sec']} seconds · {o['ratio']} · 24 fps{one}"


def refs(o):
    return "REFERENCES\n" + "\n".join(x["en"] for x in items(o))


# ── 이름표: 웹은 @이미지 1, Higgsfield MCP는 <<<image_1>>> ───────────
_MCP = {"image": "이미지", "video": "동영상", "audio": "오디오"}
_KO = {v: k for k, v in _MCP.items()}
TOKEN = re.compile(r"@(이미지|동영상|오디오)\s*(\d+)")
_LINK = re.compile(r"@\[\s*(이미지|동영상|비디오|오디오|image|video|audio)[\s_]*(\d+)\s*\](?:\([^)\n]{0,80}\))?", re.I)


def web(text):
    """어떤 표기로 붙여 넣어도 @이미지 1 꼴로."""
    text = _LINK.sub(lambda m: f"@{_MCP.get(m[1].lower()) or m[1].replace('비디오', '동영상')} {m[2]}", text or "")      # Higgsfield에서 복사한 @[이미지 1](image_1)
    text = re.sub(r"<<<(image|video|audio)_(\d+)>>>", lambda m: f"@{_MCP[m[1]]} {m[2]}", text)
    text = re.sub(r"@(?:비디오|video)\s*(\d+)", r"@동영상 \1", text, flags=re.I)
    text = re.sub(r"@image\s*(\d+)", r"@이미지 \1", text, flags=re.I)
    return TOKEN.sub(lambda m: f"@{m[1]} {m[2]}", text)


def mcp(text):
    return TOKEN.sub(lambda m: f"<<<{_KO[m[1]]}_{m[2]}>>>", web(text))


CLI_MODEL = {"seedance": "seedance_2_5", "kling": "kling4_0"}
_FRAME = {"prevlast": "the start frame", "first": "the start frame", "nextfirst": "the end frame"}


def sent(o):
    """Higgsfield에 실제로 보내는 프롬프트 글."""
    from collections import defaultdict
    a = cli_args(o, defaultdict(str))
    return a[a.index("--prompt") + 1].strip()


def cli_args(o, up):
    """Higgsfield CLI에 줄 것 [모델, --이름, 값, …]. up: 첨부 번호 → 올린 번호. 프롬프트의 첨부는 <<<image_1>>>로 부른다."""
    m, its = method(o), items(o)
    out = [CLI_MODEL[o["model"]]]
    text = web(o["text"])
    if m == "frames":                                       # Kling의 시작·끝 화면은 번호가 아니라 칸으로 들어가므로 말로 부른다
        out += ["--mode", "image-to-video"]
        for x in its:
            text = re.sub(re.escape(x["token"]) + r"(?!\d)", _FRAME[x["id"]], text)
            out += ["--end-image" if x["id"] == "nextfirst" else "--start-image", up[x["token"]]]
    else:
        out += ["--mode", "video_extension", "--extension_mode", "forward"] if m == "extend" else ["--mode", "omni_reference" if its or "<<<" in text else "t2v", "--aspect_ratio", o["ratio"]]
        out += ["--generate_audio", "true" if o["sound"] else "false"]
        for x in its:
            out += [f"--{x['kind']}-references", up[x["token"]]]
    return out + ["--duration", str(o["sec"]), "--resolution", o["res"], "--prompt", mcp(text)]


# ── 기본 틀 ───────────────────────────────────────────────
OLD = "[원래 첨부 {}]"
_DROP = re.compile(r"^(references?|inputs?|attachments?)\b.{0,24}$", re.I)
_TITLE = re.compile(r"[A-Z][A-Z '/&-]{2,40}\s*(\n|:|$)")
_TAILS = re.compile(r"^(pure video\b|no new patterns|no music, no text)", re.I)
_HEAD = re.compile(r"(seedance|kling|\bfps\b|\d+\s*seconds?\b.*·|·.*\d+\s*seconds?\b)", re.I)


def carry(prompt):
    """원래 프롬프트에서 이번 프롬프트에 옮길 본문: 머리줄·첨부 설명·맨 끝 줄은 새로 쓰므로 뺀다.
    남은 @이미지 번호는 이번 첨부 번호와 다르므로 [원래 첨부 …]로 바꿔 두고 검사에서 알린다."""
    out, block = [], False
    for i, ln in enumerate(web(prompt).strip().splitlines()):
        s = ln.strip()
        if i == 0 and _HEAD.search(s) and len(s) < 220:
            continue
        if _DROP.match(s):
            block = True
            continue
        if block and (not s or re.match(r"^[@\-•*]*\s*@(이미지|동영상|오디오)\s*\d+", s)):
            if not s and out:
                block = False
            continue
        block = False
        if _TAILS.match(s):
            continue
        out.append(ln.rstrip())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return TOKEN.sub(lambda m: OLD.format(f"{m[1]} {m[2]}"), text)


def leftovers(text):
    """아직 이번 번호로 바꾸지 않은 원래 첨부들."""
    return list(dict.fromkeys(re.findall(r"\[원래 첨부 ([^\]]+)\]", text or "")))


def swap(text, old, new):
    text, q = (text or "").replace(OLD.format(old), new), re.escape(new)
    return re.sub(rf"({q})(?:\s*(?:,|and|or)\s+{q}(?!\d))+", r"\1", text)                # "@이미지 1 and @이미지 1"은 하나로


def place(box):
    """결함 자리(0~1) → 화면에서의 자리 말."""
    if not box:
        return ""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    h = "left" if x < .36 else "right" if x > .64 else ""
    v = "upper" if y < .34 else "lower" if y > .66 else ""
    if not h and not v:
        return "in the middle of the frame"
    return f"in the {v + ' ' if v else ''}{h + ' part' if h else 'middle part'} of the frame"


def fixes(o):
    """고칠 결함 → 되어야 할 상태로 쓴 문장들. 같은 종류는 한 번만."""
    say, seen = [], {}
    for d in o["defects"]:
        if d.get("on", True) and d["code"] in FIX:
            seen.setdefault(d["code"], []).append(place(d.get("box")))
    for code, where in seen.items():
        w = next((x for x in where if x), "") if len(where) == 1 else ""
        say.append(FIX[code] + (f" This matters most {w}." if w else ""))
    return say


def style(o, look):
    """STYLE 묶음의 줄: 화면의 느낌은 이어지는 화면대로, 배경음악과 자막은 이 한 줄로만 막는다."""
    return f"The look, the lens and the grain stay those of {look}. " + (MUSIC + " " if loud(o) else "") + SUBS


def loud(o):
    """소리도 함께 만드는지."""
    return bool(o.get("sound")) and MODELS[o["model"]]["sound"]


def hold(o):
    """맨 끝의 '지킬 것' (2~3줄): 새로운 내용 없이, 가장 틀리기 쉬운 것을 되어야 할 상태로."""
    it, m = {x["id"]: x["token"] for x in items(o)}, method(o)
    end, sh = it.get("nextfirst"), [x["token"] for x in items(o) if x.get("type") == "sheet"]
    first = it.get("prevlast") or it.get("first")
    out = [f"The first frame has the same size and position as the last frame of {it['prev']}."] if m == "extend" else [f"The first frame is exactly {first}."] if first else []
    if end:
        out.append(f"At {o['sec']} seconds the picture arrives at the framing of {end}.")
    if sh:
        out.append(f"Every face stays the face in {' and '.join(sh)}, with every mark on it, from the first frame to the last.")
    return out


def base(o):
    """AI 없이 만드는 기본 프롬프트: 정해진 것(머리줄·첨부·이음·결함·STYLE·지킬 것)은 모두 채우고, 내용은 사용자가 붙여 넣은 글에서."""
    it = {x["id"]: x["token"] for x in items(o)}
    m, end = method(o), it.get("nextfirst")
    start = it.get("prev") or it.get("prevlast") or it.get("first") or "the first moment"
    shot = []
    if o.get("action", "").strip():
        shot.append(o["action"].strip())
    old = carry(o.get("prompt", ""))
    if o["kind"] == "link":
        shot.insert(0, f"The same moment goes on without a break from the {'last frame of ' if m == 'extend' else 'framing of '}{start} to the framing of {end}. "
                       "Everyone keeps the movement they already have, at the same pace. The camera goes on in one single move from the first framing to the last.")
    elif not shot and not old:
        shot.append(f"The action of this shot, starting from {'the last frame of ' if m == 'extend' else ''}{start}, happens once, naturally, in one unbroken movement.")
    shot += regenscan.lines(o.get("fixes"))
    p = [head(o), "", refs(o), ""]
    if o["kind"] == "link":
        old = ""
    keep = re.search(rf"^{HOLD}[ \t]*:?[ \t]*\n((?:(?!\n)[^\n]+\n?)*)", old, re.M)      # 원래 글의 '지킬 것'은 맨 끝의 것과 합친다
    if keep:
        old = re.sub(r"\n{3,}", "\n\n", old[:keep.start()] + old[keep.end():]).strip()
    if shot:
        old = re.sub(r"^THE SHOT[ \t]*\n", "", old)            # 제목이 두 번 나오지 않게
    if shot or not _TITLE.match(old):                         # 옮긴 글이 제목으로 시작하면 제목을 겹쳐 붙이지 않는다
        p += ["THE SHOT", *shot] + ([""] if shot and old else [])
    if old:
        p.append(old)
    say = fixes(o)
    if say:
        p += ["", "WHAT MUST HOLD", *say]
    look = "the last frame of " + start if m == "extend" else start
    if not re.search(r"^STYLE\b", old, re.M):
        p += ["", "STYLE", style(o, look)]
    elif loud(o) and not re.search(r"\bno music\b", old, re.I):
        p[p.index(old)] = re.sub(r"^STYLE\b[^\n]*(?:\n(?!\n)[^\n]+)?", lambda g: g[0].rstrip() + " " + MUSIC, old, count=1, flags=re.M)
    if not re.search(r"^LIGHT\b", old, re.M):
        p += ["", "LIGHT AND COLOUR", f"The brightness and the colour stay exactly as in {look} for the whole clip."]
    of = lambda *t: [x["token"] for x in items(o) if x.get("type") in t]                         # noqa: E731
    if of("place"):
        p += ["", "THE PLACE", "The place is the one in " + " and ".join(of("place")) + ", seen from this shot's own camera."]
    if of("prop"):
        p += ["", "OBJECTS", *(f"The object keeps exactly the shape, colour and size it has in {t}." for t in of("prop"))]
    if of("motion"):
        p += ["", "MOVEMENT", *(f"The action follows the order and the pace of {t}." for t in of("motion"))]
    if of("voice", "sound"):
        p += ["", *([] if re.search(r"^SOUND\b", old, re.M) else ["SOUND"]), *(f"The voice is the one in {t}." for t in of("voice")), *(f"The sound of the shot is like {t}." for t in of("sound"))]
    sh = [x for x in items(o) if x.get("type") == "sheet"]
    if sh:
        p += ["", "FACES", "Use the face, with every mark on it, exactly as it is in " + " and ".join(x["token"] for x in sh) + ", without any change or alteration."]
    return "\n".join(p + ["", HOLD, *(hold(o) + ([x for x in keep[1].splitlines() if x.strip()] if keep else []))[:HOLD_MAX]])


def refit(text, o):
    """설정이나 첨부를 바꾼 뒤: 머리줄과 REFERENCES 묶음만 지금 것으로 갈아 끼운다. 나머지 글은 그대로."""
    ls = web(text).strip().splitlines()
    if ls and _HEAD.search(ls[0]):
        ls = ls[1:]
    while ls and not ls[0].strip():
        ls.pop(0)
    if ls and _DROP.match(ls[0].strip()):
        ls.pop(0)
        while ls and ls[0].strip():
            ls.pop(0)
    while ls and not ls[0].strip():
        ls.pop(0)
    return "\n".join([head(o), "", refs(o), "", *ls])


# ── 알릴 것 (창 위쪽) ──────────────────────────────────
def notes(o, need=None, bad_start=False):
    """need: 지금 컷의 길이(초). → [글]"""
    out, m = [], MODELS[o["model"]]
    if o["model"] == "kling" and o["adds"]:
        out.append("Kling 4.0의 시작·끝 화면 방식에서는 더 넣은 이미지가 '중간 장면'으로 쓰이고, 동작 영상과 소리는 넣는 칸이 없습니다. 그래서 더 넣은 첨부는 뺐습니다. 인물과 소품은 Higgsfield의 Element로 넣으시면 됩니다.")
    if method(o) == "extend" and any(a["kind"] == "video" and not a.get("off") for a in o["adds"]):
        out.append("동영상이 둘 이상이면 이어 만들 원본(@동영상 1)을 Higgsfield에 맨 먼저 올리셔야 합니다.")
    if not o.get("sound") and any(a["kind"] == "audio" and not a.get("off") for a in o["adds"]):
        out.append("소리를 '끔'으로 두셨습니다. 목소리나 소리 첨부를 쓰려면 '켬'으로 바꾸셔야 합니다.")
    if method(o) != "frames" and any(a["type"] == "free" and not a.get("off") and not a.get("take") for a in o["adds"]):
        out.append("'직접 적기'로 넣은 첨부에 무엇을 가져올지 아직 적지 않으셨습니다.")
    if method(o) == "extend" and cont(o, "after"):
        out.append("Seedance 2.5의 이어 만들기에는 끝 화면을 넣는 칸이 없어, 뒤 컷의 첫 화면은 참고 이미지로만 들어갑니다. 끝을 정확히 맞춰야 하면 Kling 4.0(시작·끝 화면)도 있습니다.")
    if o["kind"] == "redo" and need:
        if need > o["sec"] + SLACK:
            out.append(f"지금 컷은 {need:.1f}초인데 생성 길이가 {o['sec']}초라 모자랍니다.")
        elif cont(o, "after") and o["sec"] - need > SLACK:
            out.append(f"뒤 컷과 이어지려면 새 영상을 끝까지 써야 합니다. 지금 컷({need:.1f}초)보다 {o['sec'] - need:.1f}초 길어집니다.")
        elif need < m["min"] - .01:
            out.append(f"{m['name']}은 {m['min']}초부터 만들 수 있습니다. {o['sec']}초로 만들고 필요한 {need:.1f}초만 쓰시면 됩니다.")
    if bad_start:
        out.append("고칠 결함이 컷의 첫 화면부터 보입니다. 이 화면을 시작 화면으로 넣으면 결함이 따라올 수 있어, 앞 컷과 '이어짐'으로 만들거나 고친 이미지로 바꾸시는 편이 낫습니다.")
    if o.get("cuts"):
        out.append(f"이 컷 안에서 장면이 {o['cuts']}번 바뀝니다. 한 번에 만들기 어려우면 장면마다 나눠 만드는 방법이 있습니다.")
    return out


# ── 내기 전 검사 ───────────────────────────────────────────
WORDS = [   # (찾을 말, 부를 수 있는 결과, 바꾸는 방법) — 사용자가 모은 교훈 가운데 어느 영화에나 통하는 것만
    (r"\btowards?\b", "목적지로 읽혀 인물이 그쪽으로 끌려갈 수 있습니다", "무엇이 화면 어디까지 오는지로 쓰기"),
    (r"\b(slowly|gently|gradually)\b", "일어나야 할 변화가 약해질 수 있습니다", "몇 초에 어떤 상태인지로 쓰기"),
    (r"\b(almost imperceptible|extremely subtl[ey])\b", "움직임이 보이지 않을 수 있습니다", "처음과 끝의 차이로 쓰기"),
    (r"\b(when|if)\s+(visible|close|seen)\b", "조건이 붙으면 일부 인물에게만 적용될 수 있습니다", "조건 없이 보여야 할 상태로 쓰기"),
    (r"\b(urgent(ly)?|hurried(ly)?|in a hurry|rushing)\b", "걷기가 뛰기로 바뀔 수 있습니다", "보폭과 걸음 같은 동작 자체로 쓰기"),
    (r"\b(perfectly still|completely frozen|does not react at all)\b", "인물이 마네킹처럼 굳을 수 있습니다", "고정할 것만 쓰고 숨과 깜빡임은 남기기"),
    (r"\bper second\b", "모두가 같은 박자로 움직일 수 있습니다", "박자는 숫자로 쓰지 않기"),
    (r"\bas (wide|large|big|tight) as (in )?the (opening|first) frame\b", "이어 만들 때 첫 화면부터 튈 수 있습니다", "끝 크기는 화면 안에 무엇이 들어오는지로 쓰기"),
    (r"\bover (his|her|their) shoulders?\b", "어깨 너머 숏으로 읽혀 카메라가 뒤로 갈 수 있습니다", "in the background, beyond him 처럼 쓰기"),
    (r"\breference images?\b", "어느 첨부인지 알 수 없습니다", "@이미지 1처럼 번호로 부르기"),
    (r"\bunretouched photograph\b", "이미지 생성용 문구입니다", "영상 프롬프트에서는 빼기"),
]
BLOCK = [   # 직접적인 말 → 거부되었을 때 바꿀 중립 표현 (중간본 59-1: 처음부터 막지 않고, 거부된 뒤에만 바꾼다)
    (r"\b(kill(s|ed|ing)?|murder(s|ed|ing)?|slaughter(ed)?|massacred?|execut(e|ed|ion))\b", "쓰러짐, 제압함 같은 결과로 쓰기 (falls, is overpowered)"),
    (r"\b(blood(y|ied|stained)?|gore|gory|bleed(s|ing)?)\b", "어두운 얼룩, 젖은 자국으로 쓰기 (a dark stain)"),
    (r"\b(corpses?|dead bod(y|ies))\b", "움직이지 않는 사람으로 쓰기 (a motionless figure)"),
    (r"\b(stab(s|bed|bing)?|behead(s|ed|ing)?|decapitat\w*|dismember\w*|tortur\w*)\b", "닿는 순간은 화면 밖으로, 앞뒤 동작만 쓰기"),
    (r"(살해|살인|시체|시신|피투성이|유혈|참수|고문)", "중립적인 말로 바꾸기"),
]
NEVER = [(r"\b(suicide|nude|naked)\b", "이 말은 빼기")]                    # 거부되기 전에도 알리는 말
_SIDE = re.compile(r"\b(?:his|her|their|the)\s+(?:[\w-]+\s+){0,2}?(left|right)\s+(?:[\w-]+\s+)?(hand|arm|eye|shoulder|leg|foot|hip|cheek|eyebrow|fist|ear|knee)s?\b", re.I)
_TURN = re.compile(r"\b(arcs?|orbits?|circles?|pans?|trucks?|tracks?)\s+(?:to\s+(?:the|its)\s+)?(left|right)\b", re.I)
_SCAR = re.compile(r"\b(red|pink|white|pale|dark|brown|purple)\s+(?:[\w-]+\s+)?scars?\b", re.I)


def _cut(s, n=46):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n - 1] + "…"


def old_ways(t, o):
    """예전 방식이 남아 있는지 (2026-12-29에 워크숍 방식으로 바꾼 것) → [(글, 걸린 말)]."""
    out = []
    g = re.search(r"^\W*(FAIL TEST|AVOID)\b.*", t, re.M)
    if g:
        out.append((f"예전 방식의 금지 문장이 있습니다 → 맨 끝의 {HOLD}에 되어야 할 상태로 2~3줄만 쓰기", _cut(g[0])))
    ban = [x for x in re.findall(r"[^.\n]*\bno (?:background |generated |added )?(?:music|score|soundtrack)\b[^.\n]*", t, re.I) if "only sfx" not in x.lower()]
    has = re.search(r"\bno music, no music effects, only sfx\b", t, re.I)
    if loud(o) and not has:
        out.append((f"배경음악을 막는 한 줄이 없습니다 → STYLE 묶음에 {MUSIC}", ""))
    elif ban:
        out.append(("배경음악을 막는 문장이 여러 개입니다 → 한 줄만 남기기", _cut(ban[0])))
    g = re.search(rf"^{HOLD}[^\n]*\n((?:[^\n]+\n?)*)", t, re.M)
    n = len([x for x in g[1].splitlines() if x.strip()]) if g else 0
    if n > HOLD_MAX + 1:
        out.append((f"맨 끝의 {HOLD}가 {n}줄입니다 → 2~3줄로 줄이기", ""))
    return out


def check(text, o, words=()):
    """words: 사전의 주의 단어 표에 걸린 것 [(말, 결과, 바꾸는 방법)]. 프롬프트 검사 → [{"lv": bad(고쳐야 함) | warn(한 번 보기) | ok, "t": 글, "hit": 걸린 말}]. 맞은 것도 ok로 돌려준다."""
    t, m, out = web(text), MODELS[o["model"]], []
    if not t.strip():
        return []
    row = lambda lv, s, hit="", **kw: out.append({"lv": lv, "t": s, "hit": hit, **kw})            # noqa: E731
    top = next(ln for ln in t.splitlines() if ln.strip())
    miss = [n for n, ok in ((m["name"], m["head"].lower() in top.lower()), (o["res"], o["res"].lower() in top.lower()),
                            (f"{o['sec']}초", re.search(rf"\b{o['sec']}\s*(seconds?|s|초)\b", top, re.I)), (o["ratio"], o["ratio"] in top)) if not ok]
    orig = o.get("form") == "orig" and not _HEAD.search(top)        # 원래 프롬프트의 형식을 그대로 쓴 글에는 머리줄이 없다 (설정은 따로 보낸다)
    row("ok", "원래 프롬프트의 형식을 그대로 씁니다") if orig else row("bad" if miss else "ok", f"머리줄에 {', '.join(miss)}가 없거나 지금 설정과 다릅니다" if miss else "머리줄이 설정과 맞습니다", _cut(top) if miss else "", **({"refit": True} if miss else {}))
    have = {x["token"] for x in items(o)}
    used = {f"@{a} {b}" for a, b in TOKEN.findall(t)}
    if used - have:
        row("bad", "첨부 목록에 없는 번호가 있습니다", ", ".join(sorted(used - have)), refit=True)
    if have - used:
        row("bad", "첨부했지만 프롬프트에 나오지 않습니다", ", ".join(sorted(have - used)), refit=True)
    flat = " ".join(t.split())
    stale = [x["token"] for x in items(o) if "add" in x and not orig and x["type"] != "orig" and x["token"] in used and " ".join(x["en"].split()) not in flat]
    if stale and not have - used:
        row("warn", "첨부 설명이 ①에 적으신 내용과 다릅니다", ", ".join(stale), refit=True)
    void = [f"{x['token']} {x['title']}" for x in items(o) if x.get("empty")]
    if void:
        row("bad", "파일이 비어 있는 레퍼런스가 있습니다. ①에서 파일을 넣거나 빼야 만들 수 있습니다", ", ".join(void))
    for tag, s in dict.fromkeys((g, " ".join(s.split())) for s in re.split(r"(?<=[.!?;])\s+|\n", t) for g in re.findall(r"\[뺀 레퍼런스: ([^\]\n]+)\]", s)):
        row("bad", f"뺀 레퍼런스를 말하는 문장이 남아 있습니다 ({tag}) → 이 문장을 지우거나 고치기", _cut(s, 120), gone=True)
    if used == have:
        row("ok", f"첨부 번호가 목록과 맞습니다 ({len(have)}개)")
    for x in dict.fromkeys(re.findall(r"@\[[^\]\n]{1,60}\]", t)):
        row("bad", "알아볼 수 없는 첨부 표기가 있습니다. 첨부 목록의 번호로 바꾸거나 빼야 합니다", x)
    say = regenscan.mute_talk(t)
    if say:
        row("bad", "대사가 없다고 쓰고 말하는 동작도 썼습니다. 소리 없이 입만 움직일 수 있습니다 → 입을 다물고 있다고 쓰기", say)
    old = re.findall(r"\[원래 첨부 [^\]]+\]", t)
    if old:
        row("bad", "원래 프롬프트의 첨부를 가리키는 말이 남아 있습니다. 이번 첨부 번호로 바꾸거나 빼야 합니다", ", ".join(sorted(set(old))))
    late = [x for x in ([f"{a}:{b}" for a, b in re.findall(r"\b(\d):(\d\d(?:\.\d+)?)\b", re.sub(re.escape(o["ratio"]), "", t))] +
                        re.findall(r"\b(?:at|by|until|to)\s+(?:about\s+)?(\d+(?:\.\d+)?)\s*(?:seconds?|s)\b", t, re.I))
            if (int(x.split(":")[0]) * 60 + float(x.split(":")[1]) if ":" in x else float(x)) > o["sec"] + .05]
    row("bad" if late else "ok", f"{o['sec']}초보다 뒤의 시간이 적혀 있습니다" if late else "시간이 생성 길이 안에 있습니다", ", ".join(dict.fromkeys(late)))
    if o["model"] == "kling" and re.search(r"\bextend(s|ed|ing)?\b", t, re.I):
        row("bad", "Kling 4.0에는 이어 만들기(extend)가 없습니다", "extend")
    if not (o.get("action", "").strip() or o.get("prompt", "").strip()) and o["kind"] == "redo":
        row("warn", "이 컷에서 무슨 일이 일어나는지 적혀 있지 않습니다. '이 컷에서 일어날 일'이나 원래 프롬프트를 넣으면 나아집니다")
    hit = [(g[0], w) for p, w in BLOCK if (g := re.search(p, t, re.I))]
    never = [(g[0], w) for p, w in NEVER if (g := re.search(p, t, re.I))]
    for x, w in never:
        row("bad", f"거부될 수 있는 표현입니다 → {w}", x)
    if hit and o.get("softer"):
        for x, w in hit:
            row("bad", f"거부된 적이 있는 컷입니다 → {w}", x)
    elif hit:
        row("ok", "직접적인 표현을 그대로 씁니다. 거부되면 그때 중립적인 말로 바꿀 수 있습니다", ", ".join(dict.fromkeys(x for x, _w in hit)))
    elif not never:
        row("ok", "거부될 만한 표현이 없습니다")
    n = len(out)
    for s in re.split(r"(?<=[.!?;])\s+|\n", t):
        g = _SIDE.search(s)
        if g and not re.search(r"\b(frame|screen|picture)\b", s, re.I):
            row("warn", "좌우가 몸 기준뿐입니다. 화면의 어느 쪽인지도 함께 쓰면 뒤바뀌는 일이 줄어듭니다", _cut(g[0]))
            break
    if len({b.lower() for _a, b in _TURN.findall(t)}) > 1:
        row("warn", "카메라가 도는 방향이 왼쪽과 오른쪽 둘 다 적혀 있습니다", ", ".join(dict.fromkeys(f"{a} {b}" for a, b in _TURN.findall(t))))
    g = _SCAR.search(t)
    if g:
        row("warn", "흉터의 색을 묘사했습니다. 첨부한 얼굴을 그대로 쓰라고만 하는 편이 낫습니다", g[0])
    for p, why, how in WORDS:
        g = re.search(p, t, re.I)
        if g:
            row("warn", f"{why} → {how}", g[0])
    for t1, hit in old_ways(t, o):
        row("warn", t1, hit)
    for lv, t1, hit in promptkit.check(t, o["sec"]):
        row(lv, t1, hit)
    known = " ".join(r["hit"].lower() for r in out)
    for w, why, how in words:
        if w.lower() not in known:
            row("warn", f"{why} → {how.replace('FAIL TEST', HOLD)}", w)
    if len(out) == n:
        row("ok", "주의할 말이 없습니다")
    return sorted(out, key=lambda r: ("bad", "warn", "ok").index(r["lv"]))


# ── AI에게 쓰게 하기 / 넘기기 (같은 규칙) ──────────────────────────
RULES = f"""1. 맨 위의 머리줄과 REFERENCES 묶음은 아래에 준 그대로, 글자 하나 바꾸지 말고 옮긴다. 첨부는 그 번호(@이미지 1, @동영상 1)로만 부르고 'reference image'라고 쓰지 않는다. 인물이나 물건을 부를 때는 이름 뒤에 번호를 붙여 묶음마다 다시 적는다. 원래 프롬프트에 있던 첨부 번호는 이번 번호와 다르니 그대로 옮기지 말고, 가리키는 것이 이번 첨부에 있으면 이번 번호로 바꾸고 없으면 뺀다.
2. 원래 프롬프트에서 잘 된 문장(인물, 동작, 카메라, 소리)은 살리고, 이번 컷에 맞지 않는 것만 바꾼다. 다만 옛 방식(FAIL TEST, AVOID 목록, 렌즈 mm, 노출 스톱·IRE 수치, 음악을 막는 여러 문장)은 아래 규칙의 방식으로 바꿔 옮긴다. 원래 프롬프트·'일어날 일'·화면에 없는 인물, 물건, 사건을 지어내지 않는다. 꼭 필요한데 모르는 것은 ask에 적는다.
3. 먼저 화면에서 무엇이 달라지는지를 쓴다. 핵심 동작은 하나만 골라 단계로 쓴다: 준비(발 디딤, 무게 이동) → 힘 → 접촉 → 반응 → 새 자세. 걷기, 달리기, 입김, 표정 같은 평범한 것은 무엇을 하는지만 짧게 쓰고 모양은 모델에 맡긴다. 함께 일어나는 일은 while로 묶는다.
4. 하지 말라는 말 대신 되어야 할 상태로 쓴다. 화면에 없어야 할 것은 이름도 적지 않는다(적은 것은 그려진다). 'when visible'처럼 조건이 붙은 문장과 'as if', 'like a'로 견주는 문장을 쓰지 않는다.
5. 몸의 좌우는 화면의 좌우와 함께 쓴다 (his right hand, on the left side of the frame). 카메라 방향은 한 가지 표현으로 통일한다. 얼굴이 보이는 사람마다 어느 쪽을 보는지 화면 기준으로 쓴다(적지 않으면 카메라를 본다).
6. 카메라 이동은 한 숏에 하나만, 언제·얼마나·왜 움직이는지와 화면이 어떻게 달라지는지를 쓴다. 움직이면 끝 화면을 '몇 초에 화면 안에 무엇이 어디까지 들어오는지'로 쓰고, 'as wide as the opening frame'처럼 다른 화면의 크기에 견주지 않는다. 렌즈는 mm가 아니라 화면에 보이는 모습으로 쓰고, 숫자가 필요하면 화각을 쓴다(about 47° view). 장비 이름은 쓰지 않는다. 멈춘 화면은 'locked frame'이라고 쓴다.
7. 빠르기는 분위기 단어(urgent, hurried)가 아니라 동작으로 쓴다 (short quick steps). 걸음의 빠르기를 숫자로만 적지 않는다. 모두에게 같은 박자를 숫자로 주지 않는다. 여러 명이 걷거나 뛰면 걸음만 다루는 짧은 묶음을 따로 두고, 가까운 사람부터 한 줄씩 서로 다르게 쓴다.
8. 얼굴과 흉터 같은 고유한 특징은 색이나 모양을 다시 묘사하지 말고, 첨부한 것을 아무 변화 없이 그대로 쓰라고 한다. 자리는 몸 기준과 화면 기준으로 쓴다.
9. 빛과 색은 시작 화면(이어 만들기면 @동영상 1의 마지막 화면)과 같게 유지한다고 쓴다. 밝기를 더 써야 하면 수치 대신 ① 빛이 화면의 어느 쪽에서 오는지(화면 밖의 빛은 위치로) ② 얼굴과 몸의 어느 쪽이 밝고 어느 쪽이 그늘인지 ③ 화면의 얼마가 어두운지를 쓴다.
10. 이어 만들기면 첫 화면이 @동영상 1의 마지막 화면과 크기와 위치까지 같아야 한다고 쓴다. 끝 화면이 있으면 마지막 초에 거기에 닿게 한다.
11. 고칠 결함은 결함이 없는 상태로 한 줄씩 쓴다. 맨 끝에는 {HOLD}라는 제목으로 2~3줄만 둔다: 정확한 사람 수, 누가 화면의 어느 쪽에서 무엇을 지니는지, 가장 틀리기 쉬운 것 하나. 본문과 같은 단어로 쓰고 새로운 내용은 넣지 않는다. FAIL TEST와 AVOID 목록은 쓰지 않는다.
12. 피, 상처, 쓰러짐 같은 장면은 사용자가 적은 뜻 그대로 직접적인 말로 써도 된다(blood, wound). 돌려 말하거나 약하게 바꾸지 않되, 적지 않은 잔혹한 묘사를 더하지도 않는다. 다만 '내용 때문에 거부된 적이 있는 컷'이라고 적혀 있으면 처음부터 중립적인 표현으로 쓴다(a dark stain, a motionless figure). 사진용 문구(unretouched photograph 등)는 넣지 않는다.
13. 프롬프트는 영어로, 제목이 있는 짧은 묶음(THE SHOT, CAMERA, STYLE, LIGHT AND COLOUR, FACES, SOUND, {HOLD})으로 쓴다. 같은 규칙을 두 번 다른 말로 쓰지 않는다.
14. 첨부마다 '가져올 것'이 정해져 있다. 본문에서는 그 용도로만 부르고(장소는 장소로, 소품은 그 물건으로, 동작 영상은 움직임으로, 소리는 SOUND 묶음에서) '가져오지 않을 것'은 끌어오지 않는다.
15. '만들기 전에 정한 것'이 있으면 모두 본문에 넣는다. 영어 문장이 있으면 뜻과 좌우를 바꾸지 않는다. 시작 화면과 끝 화면에 같은 종류의 물건이 서로 다르게 생겼으면 하나의 물건으로 잇지 않는다. 앞의 것은 화면 밖으로 나가고 끝 화면의 것은 따로 들어온다고 쓴다.
16. 입과 소리를 맞춘다. 대사가 없으면 처음부터 끝까지 입을 다물고 있다고 쓰고, 말을 마친다거나 말하는 입 모양을 만든다고 쓰지 않는다. 대사가 있으면 그 말을 할 시간이 되는지 센다(영어는 1초에 약 2.5단어). 배경음악은 STYLE 묶음의 "{MUSIC}" 한 줄로만 막고, 음악을 막는 다른 문장은 쓰지 않는다. SOUND에는 화면에서 실제로 나는 소리를 짧은 구 두 개쯤으로 쓴다."""
SYS = ("당신은 AI 영화의 영상 생성 프롬프트를 쓰는 전문가입니다. 편집 프로그램이 준 재료로, 한 컷을 다시 만들거나 두 컷 사이를 잇는 영상의 프롬프트를 씁니다.\n반드시 지킬 규칙:\n" + RULES +
       "\n답은 JSON 하나로만 합니다: {\"prompt\": 완성된 프롬프트 전문, \"about\": 프롬프트의 설명과 지향하는 방향(한국어 존댓말 2~3문장), \"ask\": 사용자가 정해 주면 좋은 것을 한 가지씩 짧은 질문으로(한국어 존댓말, 없으면 빈 목록, 최대 3개), "
       "\"lines\": '영어로 옮길 첨부'가 있을 때만 [{\"token\": \"@이미지 3\", \"line\": 그 첨부에서 가져올 것과 가져오지 않을 것을 뜻 그대로 옮긴 영어 한두 문장}], 없으면 빈 목록, "
       "\"used\": '프롬프트 사전에서 찾은 항목'이나 '성공한 내 프롬프트'가 있을 때만 [{\"id\": 참고해 쓴 항목 번호, \"how\": 무엇을 배웠는지 한국어 짧게}], \"fresh\": 맞는 항목이 없어 새로 정한 요소의 한국어 이름들. 없으면 빈 목록}")
SCHEMA = {"type": "object", "properties": {"prompt": {"type": "string"}, "about": {"type": "string"}, "ask": {"type": "array", "items": {"type": "string"}},
                                            "lines": {"type": "array", "items": {"type": "object", "properties": {"token": {"type": "string"}, "line": {"type": "string"}}, "required": ["token", "line"], "additionalProperties": False}},
                                            "used": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}, "how": {"type": "string"}}, "required": ["id", "how"], "additionalProperties": False}},
                                            "fresh": {"type": "array", "items": {"type": "string"}}},
          "required": ["prompt", "about", "ask", "lines", "used", "fresh"], "additionalProperties": False}
FIXUP = """지금 할 일은 새로 쓰는 것이 아니라, 아래 '지금 프롬프트'를 사용자의 답에 맞게 고치는 것이다.
- 답과 관련된 문장만 고치거나 더한다. 나머지 문장은 글자 하나 바꾸지 않고 그대로 둔다. 순서도 그대로 둔다.
- '(답 없음)'인 질문은 화면과 재료를 보고 가장 자연스러운 쪽으로 정해 한 문장으로 넣는다.
- 새로 묻지 않는다 (ask는 빈 목록). about에는 무엇을 고쳤는지만 1~2문장으로 쓴다."""
SOFTEN = """지금 할 일은 새로 쓰는 것이 아니라, 내용 때문에 생성이 거부된 '지금 프롬프트'에서 직접적인 표현만 중립적으로 고치는 것이다.
- 피, 상처, 무기, 죽음, 해치는 동작을 직접 가리키는 문장만 고친다. 나머지 문장은 글자 하나 바꾸지 않고, 순서도 그대로 둔다.
- 낱말만 갈아 끼우지 말고 영어 문장이 자연스럽게 고친다. 상처와 피는 눈에 보이는 색과 자국으로 약하게(a thin dark line on his forehead), 해치는 동작은 닿는 순간을 빼고 앞뒤의 자세로, 죽음은 움직이지 않는 상태로 쓴다.
- 무슨 일이 일어나는지, 인물, 자리, 시간, 카메라는 바꾸지 않는다.
- 새로 묻지 않는다 (ask는 빈 목록). about에는 무엇을 어떻게 바꿨는지만 1~2문장으로 쓴다."""
SIZE = (8000, 1700)


def blunt(t):
    """글에 있는 직접적인 말들 → [(말, 바꾸는 방법)]."""
    return [(g[0], w) for p, w in BLOCK if (g := re.search(p, web(t), re.I))]


def part(o):
    """원본의 일부만 쓰는 조각이면 (원본에서의 시작, 끝, 원본 길이). 원래 프롬프트가 있을 때만 뜻이 있다 (중간본 61-2)."""
    p = o.get("part")
    return (p["a"], p["b"], p["of"]) if o["kind"] == "redo" and p and (o.get("prompt") or "").strip() else None


def part_say(o):
    """자른 조각일 때 AI가 지킬 것. 원래 프롬프트는 자르기 전 전체 길이의 글이다."""
    p = part(o)
    if not p:
        return ""
    a, b, of = p
    out = [f"이번 컷은 {of:.1f}초짜리 원본에서 {a:.1f}~{b:.1f}초만 잘라 쓰는 조각이다. 원래 프롬프트는 {of:.1f}초 전체를 말하는 글이므로, 이 구간({b - a:.1f}초)의 글로 바꾼다 (다른 규칙보다 먼저)",
           "- '지금 컷'의 화면들이 이 구간이다. 화면과 견주어 이 구간에서 일어나는 동작과 카메라만 남긴다. '구간 밖' 화면의 일은 새 영상에 나오지 않는다",
           ("- 구간 앞에서 끝난 일은 동작으로 쓰지 않고, 첫 화면에서 이미 그렇게 되어 있는 자세·자리·손에 든 것으로만 쓴다" if a > .05 else "- 이 구간은 원본의 맨 앞이다"),
           ("- 구간 뒤에 일어날 일은 지운다. 미리 당겨 오거나 서둘러 끝내지 않는다" if b < of - .05 else "- 이 구간은 원본의 맨 끝이다"),
           f"- 글에 시간이 적혀 있으면 {a:.1f}초를 뺀 값으로 옮긴다 (원본 {a:.1f}초 = 새 영상 0초). 숏이 여럿이면 이 구간에 나오는 숏만 남기고 번호를 다시 매긴다",
           "- 인물, 옷, 장소, 빛, 화면의 느낌, 소리, 첨부를 말하는 문장은 그대로 둔다"]
    if o["sec"] > b - a + SLACK:
        out.append(f"- 새 영상은 {o['sec']}초로 이 구간보다 {o['sec'] - (b - a):.1f}초 길다. 남는 시간에는 이 구간의 마지막 동작이 자연스럽게 이어지기만 한다")
    return "\n".join(out)


def brief(o, need=None, edit=False):
    """AI에게 줄 만들 내용 (파일 이름·경로 없음). edit: 원래 프롬프트를 고쳐 쓰는 일이라 머리줄과 첨부 묶음을 따로 주지 않는다."""
    m, ls = method(o), []
    ls.append("할 일: " + ("앞 컷과 뒤 컷 사이를 잇는 연결 컷" if o["kind"] == "link" else "지금 컷을 다시 만들기"))
    ls.append(f"만드는 방법: {MODELS[o['model']]['name']} · {METHODS[m][0]} · {o['sec']}초" + (f" (지금 컷은 {need:.1f}초)" if need else ""))
    if o["kind"] == "redo":
        say = {"cont": "이어지는 화면", "shot": "다른 장면", "none": "없음"}
        ls.append(f"앞 컷: {say[o['before']]} · 뒤 컷: {say[o['after']]}")
    if part(o):
        ls += ["", part_say(o), ""]
    if o.get("cuts"):
        ls.append(f"컷 안에서 장면이 {o['cuts']}번 바뀜")
    if MODELS[o["model"]]["sound"]:
        ls.append("소리: " + ("영상과 함께 생성 (배경음악 없이, 화면에서 나는 소리만 SOUND 묶음에)" if o.get("sound") else "생성하지 않음 (소리 지시는 쓰지 않음)"))
    ls += ["", "첨부 목록"] + [f"- {x['token']}: {x['title']} / 가져올 것: {x['take']} / 가져오지 않을 것: {x['leave']}" for x in items(o)]
    d = [f"- {x.get('what') or x['code']} ({place(x.get('box')) or '자리 모름'})" for x in o["defects"] if x.get("on", True)]
    if d:
        ls += ["", "지금 컷에서 고칠 결함", *d]
    ls += ["", "이 컷에서 일어날 일 (사용자가 적음)", o.get("action", "").strip() or "(비어 있음 — 원래 프롬프트와 화면을 따를 것)"]
    if o.get("talk"):
        ls.append(o["talk"])
    if o.get("softer"):
        ls += ["", "내용 때문에 거부된 적이 있는 컷입니다. 피, 상처, 해치는 동작을 가리키는 말은 중립적인 표현으로 쓸 것"]
    if o.get("fixes"):
        ls += ["", "만들기 전에 정한 것 (반드시 이대로)", *regenscan.told(o["fixes"])]
    if o.get("qa"):
        ls += ["", "사용자가 정해 준 것", *(f"- {x['q']} → {x['a']}" for x in o["qa"])]
    q = to_line(o)
    if q:
        ls += ["", "영어로 옮길 첨부 (lines에)", *(f"- {x['token']} ({x['title']}): 가져올 것 {x['take']} / 가져오지 않을 것 {x['leave']}" for x in q)]
    if edit:
        return "\n".join(ls)
    was = TOKEN.sub(lambda m: OLD.format(f"{m[1]} {m[2]}"), web(o.get("prompt", "")).strip())                # 옛 번호를 이번 번호로 읽지 않게
    ls += ["", "원래 프롬프트 (사용자가 붙여 넣음)", was or "(비어 있음)"]
    ls += ["", "그대로 옮길 머리줄과 REFERENCES", head(o), "", refs(o), "", "STYLE 묶음에 그대로 넣을 줄 (화면의 느낌은 고쳐 써도 됨)", style(o, "the last frame of @동영상 1" if m == "extend" else "@이미지 1"),
           "", f"맨 끝 {HOLD}의 바탕 (본문에 맞게 고쳐 2~3줄)", *hold(o)]
    return "\n".join(ls)


def handoff(o, need=None, more=()):
    """Claude·ChatGPT 대화에 붙여 넣을 글. 화면은 폴더의 첨부 파일을 함께 올리면 된다. more: 사전과 워크숍 자료에서 고른 글."""
    return ("영상 생성 프롬프트를 써 주세요. 첨부한 파일은 아래 '첨부 목록'의 순서대로입니다.\n\n" + brief(o, need) + "\n\n프로그램이 만든 기본 프롬프트 (고쳐 쓸 바탕)\n" + base(o) +
            "\n\n지켜야 할 규칙\n" + RULES + "\n(가) 쓰기 전에 시작 화면과 끝 화면의 물건·옷·사람·입 모양을 하나씩 견준다. '만들기 전에 정한 것'에 없는 차이로 영상이 어색해질 것 같으면, 프롬프트를 쓰지 말고 무엇이 다른지와 해결 방법을 먼저 묻는다.\n(나) 프롬프트 전문을 먼저 쓰고, 그 아래에 설명을 한국어로 2~3문장만 붙인다." + "".join("\n\n" + x for x in more))


def read(text):
    """AI의 답 → {prompt, about, ask, lines(첨부 번호 → 영어 줄), used(참고한 사전 항목), fresh(새로 정한 것)}."""
    from .aiapi import AIError, parse_json
    d = parse_json(text)
    p = web(str(d.get("prompt") or "")).strip()
    if len(p) < 60:
        raise AIError("AI의 답에 프롬프트가 없습니다")
    return {"prompt": p, "about": str(d.get("about") or "").strip()[:600], "ask": [str(x).strip()[:200] for x in (d.get("ask") or []) if str(x).strip()][:3],
            "lines": {web(str(x.get("token"))).strip(): str(x.get("line") or "").strip()[:400] for x in (d.get("lines") or []) if isinstance(x, dict) and str(x.get("line") or "").strip()},
            "used": [{"id": re.sub(r"^사전\s*", "", " ".join(str(x.get("id") or "").split())), "how": " ".join(str(x.get("how") or "").split())[:160]} for x in (d.get("used") or []) if isinstance(x, dict)],
            "fresh": [w for w in (" ".join(str(x or "").split())[:40] for x in (d.get("fresh") or [])) if w][:6]}


def changed(a, b):
    """고쳐 쓴 뒤 바뀐 줄 수."""
    import difflib
    x, y = ([ln.strip() for ln in t.splitlines() if ln.strip()] for t in (a, b))
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes() if op != "equal")

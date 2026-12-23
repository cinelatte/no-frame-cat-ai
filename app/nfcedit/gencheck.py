"""생성 결함 찾기 (중간본 50): 보낼 화면 · 묻는 글 · 답 읽기. 정확도 시험(lab/100)도 이 파일을 그대로 쓴다.

한 컷을 두 번에 나눠 본다.
① 훑어보기: 고르게 뽑은 전체 화면 8~14장 + 얼굴·초점 맞은 곳을 크게 자른 화면. 의심되는 것을 때와 자리(box)로 받는다.
② 다시 보기: '문제'라고 한 것만, 그 자리를 크게 잘라 0.2초 간격으로. 여기서 확인된 것만 알린다.
컷 안에서 장면이 바뀌는 자리(화면 전환)는 NFC가 재서 알려 준다 — 바뀐 뒤 없어진 것을 결함으로 보지 않게.
"""
from __future__ import annotations

import cv2
import numpy as np

from . import aiapi
from .aicheck import GEN_CODES, _num, _obj, focus_box, img

VER = 1
EDGE, CLOSE = 1024, 448
FACE, BODY = 336, 616
STEP, N_MIN, N_MAX = .6, 8, 14        # 훑어볼 간격(초)과 장 수
KEY_AT = (.18, .5, .85)               # 크게 볼 때 (컷 길이에 대한 비율)
DENSE_N, DENSE_STEP, DENSE_EDGE = 9, .2, 560
MAX_ASK = 4                           # 한 컷에서 다시 볼 최대 개수

SYS = """You are a meticulous film editor reviewing an AI-generated video clip for generation defects —
things a real camera could never record. Problem codes (use only these):
- hand: wrong number of fingers, fused or melted fingers, impossible hand shapes
- face: distorted, melting or lopsided face; eyes or mouth malformed or misplaced
- body: extra, missing or impossibly bent limbs; body parts merging into each other or into objects
- text: garbled or nonsense lettering on signs, uniforms, papers
- pop: an object, person or part of one appears or disappears in place, with no cause
- ghost: a semi-transparent person or object that should be solid
- collapse: shapes or the whole picture lose structure — smeared, melting, an object bending or changing shape
NOT defects: motion blur, out-of-focus background, smoke, fog, breath vapour, snow, rain, splashing or clear water; reflections; scars, a clouded eye,
make-up, worn clothes and other deliberate design; someone entering or leaving through the frame edge; the camera moving past or revealing something;
something hidden behind a person or object; people in a line overlapping in perspective; gloves hiding finger detail; an expression such as a grimace or a blink.
The clip may contain cuts to another camera angle. They are marked. A different picture after a cut is not a defect.
Severity: 1 = slight, only visible when looking closely; 2 = noticeable at normal viewing; 3 = obvious.
Report only what you can actually see. Most clips are clean: then return no defects.
Answer with one JSON object only, no other text."""
ASK = """Frames are labeled by s = seconds from the start of the clip. CLOSE pictures are enlarged parts of the frame at that second.
Compare the frames with each other to notice things that appear, vanish or change shape, and look at faces, hands and limbs in the close pictures.
Return JSON exactly in this shape:
{"defects": [{"code": "<code>", "s": [<seconds where visible>], "box": [<left>, <top>, <right>, <bottom>], "where": "<short Korean phrase: what and where>",
"severity": 1, "sure": 0.0}], "note": "<one short Korean sentence>"}
"box" is the place in the FULL frame as percent of its width and height (0-100), at the first second in "s". "sure" is your confidence 0.0-1.0."""
SCHEMA = _obj(defects={"type": "array", "items": _obj(
    code={"type": "string", "enum": list(GEN_CODES)}, s={"type": "array", "items": {"type": "number"}}, box={"type": "array", "items": {"type": "number"}},
    where={"type": "string"}, severity={"type": "integer", "enum": [1, 2, 3]}, sure={"type": "number"})}, note={"type": "string"})

SYS2 = """You are a meticulous film editor double-checking one suspected defect in an AI-generated video clip.
The first look used frames far apart in time. You now see the same part of the picture enlarged, in frames 0.2 seconds apart. Decide what really happens.
It is NOT a defect when there is a natural explanation: someone or something enters or leaves through the frame edge, the camera moves and reveals or passes it,
it is covered by something in front, rises out of water, walks into fog, smoke or darkness; motion blur; out-of-focus background; a reflection; a cut to another angle;
an expression; an intended scar, clouded eye, make-up or costume detail; a glove or clothing that hides detail.
It IS a defect when a real camera could not have recorded it: something appears, vanishes or multiplies in place with no cause, is see-through although it should be solid,
bends, melts or changes its shape, or anatomy is clearly impossible (extra or missing limb or finger, misplaced eye or mouth).
If you cannot see the suspected defect clearly in these pictures, it is not real."""
ASK2 = """Pictures are labeled by s = seconds from the start of the clip; all show the same enlarged part (WHOLE shows the full frame once).
Suspected defect: %s — %s
First describe in one short Korean sentence what happens across the pictures ("what"), then decide.
Return JSON exactly in this shape:
{"what": "<one short Korean sentence>", "real": true | false, "severity": 1, "sure": 0.0, "from": <first second it is visible>, "to": <last second it is visible>}"""
SCHEMA2 = _obj(what={"type": "string"}, real={"type": "boolean"}, severity={"type": "integer", "enum": [1, 2, 3]}, sure={"type": "number"},
               **{"from": {"type": "number"}, "to": {"type": "number"}})
SIZE = (11500, 500)                   # 예상 비용용: 한 컷의 보통 (입력, 출력) 토큰


def times(a, b):
    """훑어볼 시각(초): 쓰는 구간 a~b를 고르게, 처음과 끝 가까이까지."""
    d = max(.05, b - a)
    n = int(min(N_MAX, max(N_MIN, np.ceil(d / STEP))))
    lo, hi = a + min(.1, d / 4), b - min(.12, d / 4)
    return [round(float(t), 2) for t in np.linspace(lo, hi, n)]


def close_boxes(frame, faces, key):
    """크게 볼 자리 [(픽셀 상자, 긴 변)]. 얼굴은 모든 때에, 온몸(멀리 있는 사람)과 초점 맞은 곳은 key 때에만."""
    H, W = frame.shape[:2]
    out = []
    if len(faces):
        L = max(faces, key=lambda q: float(np.ptp(q, 0).max()))
        (x0, y0), (x1, y1) = L.min(0), L.max(0)
        f, cx, cy = float(max(x1 - x0, y1 - y0)), (x0 + x1) / 2, (y0 + y1) / 2
        out.append(((cx - f * .8, cy - f * .8, cx + f * .8, cy + f * .8), CLOSE if key else FACE))
        if key and f < H * .16:
            out.append(((cx - f * 2.2, cy - f * 1.2, cx + f * 2.2, cy + f * 7), BODY))
    if key:
        x, y, s = focus_box(frame)
        out.append(((x, y, x + s, y + s), CLOSE))
    return [(tuple(int(v) for v in (max(0, a), max(0, b), min(W, c), min(H, d))), e) for (a, b, c, d), e in out]


def parts(shots, cuts=(), finder=None):
    """shots: [(초, 화면)] 시간 순. cuts: 장면이 바뀌는 때(초). finder(화면) → 얼굴 점들."""
    p, cuts, n = [], sorted(cuts), len(shots)
    keys = {int(round(k * (n - 1))) for k in KEY_AT}
    last = None
    for i, (t, f) in enumerate(shots):
        for c in cuts:
            if last is not None and last < c <= t:
                p.append(f"--- cut to another camera angle at s={c:.1f} ---")
        last = t
        p += [f"s={t:.1f}", img(f, EDGE)]
        for (x0, y0, x1, y1), e in close_boxes(f, finder(f) if finder else (), i in keys):
            if x1 - x0 > 40 and y1 - y0 > 40:
                p += [f"CLOSE s={t:.1f}", img(f[y0:y1, x0:x1], e)]
    return p + [ASK]


def zoom_box(box, W, H):
    """다시 볼 자리: 짚은 곳의 두 배쯤, 너무 작지 않게 (픽셀)."""
    x0, y0, x1, y1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w = min(W, max((x1 - x0) * 2, (y1 - y0) * 2 * 1.2, W * .3))
    h = min(H, w / 1.2)
    a, b = min(max(0, cx - w / 2), W - w), min(max(0, cy - h / 2), H - h)
    return int(a), int(b), int(a + w), int(b + h)


def dense_times(d, a, b):
    """다시 볼 시각: 처음 보인 때를 가운데쯤 두고 0.2초 간격 (쓰는 구간 안에서)."""
    s = sorted(t for t in d["s"] if a - .5 <= t <= b + .5) or [(a + b) / 2]
    span = DENSE_STEP * (DENSE_N - 1)
    mid = (s[0] + s[-1]) / 2 if s[-1] - s[0] <= span * .8 else s[0] + span * .15
    lo = min(max(a + .02, mid - span / 2), max(a + .02, b - .08 - span))
    return [round(float(lo + i * DENSE_STEP), 2) for i in range(DENSE_N) if lo + i * DENSE_STEP <= b - .04]


def dense_parts(shots, d, cuts=()):
    H, W = shots[0][1].shape[:2]
    x0, y0, x1, y1 = zoom_box(d["box"], W, H)
    near = min(shots, key=lambda q: abs(q[0] - (d["s"] or [q[0]])[0]))
    p, last = [f"WHOLE s={near[0]:.1f}", img(near[1], 768)], None
    for t, f in shots:
        for c in cuts:
            if last is not None and last < c <= t:
                p.append(f"--- cut to another camera angle at s={c:.1f} ---")
        last = t
        p += [f"s={t:.1f}", img(f[y0:y1, x0:x1], DENSE_EDGE)]
    return p + [ASK2 % (d["code"], d["where"] or GEN_CODES[d["code"]])]


def read(text):
    raw, out = aiapi.parse_json(text), []
    if not isinstance(raw.get("defects"), list):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    for it in raw["defects"][:8]:
        if not isinstance(it, dict) or it.get("code") not in GEN_CODES:
            continue
        s = it.get("s")
        s = [float(v) for v in (s if isinstance(s, list) else [s]) if isinstance(v, (int, float))]
        b = it.get("box")
        b = [_num(v, 0, 100, 50) / 100 for v in b] if isinstance(b, list) and len(b) == 4 else [.25, .25, .75, .75]
        b = [min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])]
        if b[2] - b[0] < .02 or b[3] - b[1] < .02:
            b = [max(0, b[0] - .04), max(0, b[1] - .04), min(1, b[2] + .04), min(1, b[3] + .04)]
        out.append({"code": it["code"], "s": s[:12], "box": [round(v, 3) for v in b], "where": str(it.get("where") or "")[:80],
                    "severity": int(_num(it.get("severity"), 1, 3, 1)), "sure": round(_num(it.get("sure"), 0, 1, .5), 2)})
    return {"defects": out, "note": str(raw.get("note") or "")[:120]}


def read2(text):
    raw = aiapi.parse_json(text)
    if not isinstance(raw.get("real"), bool):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    return {"real": raw["real"], "what": str(raw.get("what") or "")[:120], "severity": int(_num(raw.get("severity"), 1, 3, 1)),
            "sure": round(_num(raw.get("sure"), 0, 1, .5), 2), "from": raw.get("from"), "to": raw.get("to")}


def worth(defects):
    """다시 볼 것: 보통 정도(2) 이상이거나 약해도 조금은 확신하는 것, 심한 것부터 (걸러 내는 일은 다시 보기가 한다)."""
    q = [d for d in defects if d["severity"] >= 2 or d["sure"] >= WEAK_SURE]
    return sorted(q, key=lambda d: (-d["severity"], -d["sure"]))[:MAX_ASK]


WEAK_SURE = .35
SHOW_SURE = .5                        # 다시 보고 이만큼은 확신해야 보여 준다


def settle(d, c, a, b):
    """처음 답 d와 다시 본 답 c → 보여 줄 결함 (아니면 None)."""
    if not c["real"] or c["sure"] < SHOW_SURE:
        return None
    lo, hi = c["from"], c["to"]
    s = d["s"] or [(a + b) / 2]
    lo = float(lo) if isinstance(lo, (int, float)) and a - .3 <= lo <= b + .3 else s[0]
    hi = float(hi) if isinstance(hi, (int, float)) and lo <= hi <= b + .3 else max(lo, s[-1])
    return {"code": d["code"], "from": round(min(max(lo, a), b), 2), "to": round(min(max(hi, a), b), 2), "box": d["box"], "where": d["where"], "what": c["what"],
            "severity": c["severity"], "sure": c["sure"]}


def cuts_of(small, fps=12.0):
    """작은 화면들(초당 fps장, 회색)에서 장면이 확 바뀌는 때(초). 앞뒤보다 유난히 큰 변화만."""
    if len(small) < 3:
        return []
    d = np.array([float(np.abs(x.astype(np.int16) - y).mean()) for x, y in zip(small, small[1:])])
    out = []
    for i, v in enumerate(d):
        near = np.delete(d[max(0, i - 4):i + 5], min(i, 4))
        if v > 9 and v > 4 * (np.median(near) + .6) and v > 1.8 * near.max():
            out.append(round((i + 1) / fps, 2))
    return out


IMG_TOK, FACE_TOK, KEY_TOK, AGAIN_TOK = 777, 110, 1100, 600       # 예상 비용: 화면 한 장 · 얼굴 · 크게 본 곳 · 다시 보기 몫(여섯 컷에 한 번꼴)


def merge(reads):
    """여러 AI의 처음 답을 합친다: 같은 종류가 비슷한 때·자리에 있으면 하나로."""
    out = []
    for r in reads:
        for d in r:
            for o in out:
                near = not d["s"] or not o["s"] or min(abs(x - y) for x in d["s"] for y in o["s"]) <= 1.0
                hit = min(d["box"][2], o["box"][2]) > max(d["box"][0], o["box"][0]) and min(d["box"][3], o["box"][3]) > max(d["box"][1], o["box"][1])
                if near and hit:
                    if (d["severity"], d["sure"]) > (o["severity"], o["sure"]):
                        o.update(d)
                    break
            else:
                out.append(dict(d))
    return out

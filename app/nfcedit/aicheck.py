"""AI 검사 공통 부품 (중간본 40): 보낼 장면 고르기 · 묻는 글 · 답 형식 · 답 검사 · 두 AI 답 맞추기.

기능 ①(컷 연결 눈 검사)·A(생성 결함 찾기)·②(이어진 컷인지)가 같은 부품을 쓰고, 정확도 시험(aieval)도
실제 기능과 똑같은 장면 고르기와 묻는 글로 시험한다 — 시험 결과가 실제 기능의 정확도와 같게.

중간본 41: 과선명은 NFC가 재고(over_sharp), A에서 의심되는 곳은 촘촘한 장면으로 다시 확인한다(gen_check).
AI는 정해진 항목(code) 중에서 고르기만 한다. 화면을 바꾸는 숫자는 늘 NFC가 잰다.
답은 JSON 하나. 모르는 항목·범위 밖 값은 버린다 (검사 통과 못 한 답은 '읽지 못함').
"""
from __future__ import annotations

import cv2
import numpy as np

from . import aiapi


def _obj(**props):
    """답 형식 (JSON 스키마): 적은 칸을 모두 채운 물건 하나."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _list_schema(key, codes, at_key, at_type):
    item = _obj(code={"type": "string", "enum": list(codes)}, **{at_key: {"type": "array", "items": {"type": at_type}}},
                where={"type": "string"}, severity={"type": "integer", "enum": [1, 2, 3]}, sure={"type": "number"})
    return _obj(**{key: {"type": "array", "items": item}, "note": {"type": "string"}})


VER = 2                      # 묻는 글이나 장면 고르기를 바꾸면 올린다 (기억해 둔 답과 보고서를 나눔)

# ── ① 컷 연결 눈 검사 ──────────────────────────────────────
SEAM_CODES = {
    "double": "겹쳐 보임",          # 두 장면이 반투명하게 겹친 잔상·이중 윤곽
    "warp": "일그러짐",             # 얼굴·몸·물체가 녹거나 비틀림 (모핑·맞춤 탓)
    "sharp": "지나치게 날카로움",    # 테두리에 흰 띠(헤일로), 피부·머리카락이 거칠게 도드라짐
    "line": "가장자리 줄",          # 화면 가장자리·경계의 줄, 검은 틈, 이음 자국
    "jump": "위치 튐",              # 인물·화면이 한 장 사이에 자리·크기가 확 바뀜
    "tone": "색·밝기 튐",           # 한 장 사이에 색이나 밝기가 확 바뀜
    "blur": "흐려짐",               # 처리 구간에서 갑자기 흐려졌다 돌아옴
}
SEAM_OFFSETS = (-12, -4, -1, 0, 1, 4, 12, 24)     # 컷(뒤 영상 첫 장) 기준 몇 장 앞뒤를 보낼지
CROP_OFFSETS = (-1, 1, 12)                          # 확대 (처리로 가장 많이 바뀐 곳, 없으면 초점 맞은 곳)
CHANGE_AT = (-4, -1, 0, 1, 4)                       # 바뀐 곳을 찾아볼 장
FOCUS_OFFSETS = (-1, 1)                             # 바뀐 곳이 인물과 다를 때 인물(초점 맞은 곳)도 확대
EDGE = 1024
CROP = 512

SEAM_SYS = """You are a meticulous film editor checking an automatic join between two AI-generated video clips.
Software has joined clip A to clip B (by cutting, cross-dissolving, morphing, warping, color-matching or sharpening).
Your job: find visible problems that the JOIN PROCESSING created or failed to fix.
- For double, warp, sharp, line and blur: if the same thing already appears in the original frames (REF_A, REF_B),
  it is NOT a processing problem — ignore it.
- For jump and tone at a CONTINUOUS join: any abrupt change between t=-1 and t=0 counts, even if the originals differ
  (fixing that difference is the processing's job). At a SHOT CHANGE the picture is supposed to change at t=0:
  never report jump or tone there; only report double, warp, sharp, line or blur.
Small natural motion between frames is fine.

Problem codes (use only these):
- double: two images visibly overlap — ghosting, a semi-transparent second outline, doubled edges or features
- warp: a face, body or object looks melted, stretched, twisted or distorted compared with the originals
- sharp: over-sharpened — bright/dark halos along edges, harsh crunchy skin, hair or texture, much harsher than the originals
- line: a straight line, seam, band or black gap along the frame border or across the image
- jump: subject or framing changes position/size abruptly between consecutive frames (t=-1 to t=0)
- tone: color or brightness changes abruptly between consecutive frames
- blur: the image turns noticeably blurry inside the join and then sharp again

Severity: 1 = slight, only visible when looking closely; 2 = noticeable at normal viewing; 3 = obvious.
Report a problem only if you can actually see it in the frames. Do not guess. If nothing is wrong, return no issues.
Answer with one JSON object only, no other text."""

SEAM_ASK = """Frames are labeled by t = frame offset from the cut (t=0 is the first frame of clip B). Frames t<0 come
from clip A, t>=0 from clip B, all AFTER processing. CROP frames are close-ups (same spot in each) of the area the processing changed most; CROP2 frames (if any) are
close-ups of the main subject. Compare the close-ups closely.
Return JSON exactly in this shape:
{"issues": [{"code": "<code>", "t": [<frame offsets where visible>], "where": "<short Korean phrase: what and where>",
"severity": 1, "sure": 0.0}], "note": "<one short Korean sentence>"}
"sure" is your confidence 0.0-1.0. Use an empty list when there is no problem."""

SEAM_SCHEMA = _list_schema("issues", SEAM_CODES, "t", "integer")
# 과선명은 AI가 잘 못 잡는다 (중간본 40 시험: 0/2, 원본이 원래 선명한 04번은 잘못 찾음) → AI 답에서는 빼고 NFC가 잰다.
# 묻는 글의 항목에는 남겨 둔다 (빼면 다른 항목 이름으로 답할 수 있다).
NOT_BY_AI = ("sharp",)
OVER_SHARP = 1.4             # 처리 뒤 잔결이 두 원본 중 선명한 쪽의 이 배를 넘으면 과선명 (시험 묶음: 정상 1.14배 이하, 과선명 4.9배)

# ── A 생성 결함 찾기 ────────────────────────────────────────
GEN_CODES = {
    "hand": "손·손가락 이상",
    "face": "얼굴 일그러짐",
    "body": "팔다리·몸 이상",
    "text": "글자 깨짐",
    "pop": "갑자기 생기거나 사라짐",
    "ghost": "반투명한 형체",
    "collapse": "형태가 무너짐",
}
GEN_N = 8
GEN_SYS = """You are a meticulous film editor reviewing an AI-generated video clip for generation defects —
things a real camera could never record. Problem codes (use only these):
- hand: wrong number of fingers, fused or melted fingers, impossible hand shapes
- face: distorted, melting or asymmetric face; eyes or mouth malformed
- body: extra, missing or impossibly bent limbs; body parts merging into each other or into objects
- text: garbled or nonsense lettering on signs, uniforms, papers
- pop: an object or person suddenly appears or disappears between frames
- ghost: a semi-transparent person or object (see-through figure) that should be solid
- collapse: shapes or the whole picture lose structure — smeared, melting or dissolving into noise
Natural motion blur, depth-of-field blur, smoke, fog, breath vapour, snow and rain are NOT defects.
Severity: 1 = slight, only visible when looking closely; 2 = noticeable at normal viewing; 3 = obvious.
Report only what you can actually see. If the clip is clean, return no defects.
Answer with one JSON object only, no other text."""
GEN_ASK = """Frames are labeled by s = seconds from the start of the clip.
Return JSON exactly in this shape:
{"defects": [{"code": "<code>", "s": [<seconds where visible>], "where": "<short Korean phrase: what and where>",
"severity": 1, "sure": 0.0}], "note": "<one short Korean sentence>"}
"sure" is your confidence 0.0-1.0. Use an empty list when the clip is clean."""
GEN_SCHEMA = _list_schema("defects", GEN_CODES, "s", "number")

# 의심되는 곳 다시 보기: 처음에는 0.6~0.8초 간격이라 그 사이의 움직임(걸어 들어옴·떠오름·안개에 묻힘)을 못 본다.
# '문제'라고 한 곳만 촘촘한 장면으로 다시 물어, 확인된 것만 알린다.
CONFIRM_N = 10
CONFIRM_STEP = 0.2           # 초
CONFIRM_EDGE = 768
CONFIRM_SYS = """You are a meticulous film editor double-checking one suspected defect in an AI-generated video clip.
The first look used frames far apart in time, so natural motion may have looked like a defect. You now see
consecutive frames close together. Decide what really happens.
It is NOT a defect when there is a natural explanation: someone or something enters or leaves through the frame edge,
the camera moves and reveals it, it rises out of water, walks into fog, smoke or darkness, or is covered by something
in front; people standing in a line overlap in perspective; motion blur; an intended make-up or costume detail.
It IS a defect when a real camera could not have recorded it: something appears or vanishes in place with no cause,
is see-through although it should be solid, melts, deforms or loses its structure."""
CONFIRM_ASK = """Frames are labeled by s = seconds from the start of the clip.
Suspected defect: %s — %s
First describe in one short Korean sentence what happens across the frames ("what"), then decide.
Return JSON exactly in this shape:
{"what": "<one short Korean sentence>", "real": true | false, "severity": 1, "sure": 0.0}"""
CONFIRM_SCHEMA = _obj(what={"type": "string"}, real={"type": "boolean"}, severity={"type": "integer", "enum": [1, 2, 3]},
                      sure={"type": "number"})

# ── ② 이어진 컷인지 ────────────────────────────────────────
KIND_CODES = {"cont": "이어진 화면", "shot": "다른 숏", "unsure": "모르겠음"}
KIND_SYS = """You are a film editor. Two AI-generated clips are placed one after another. Decide whether clip B
CONTINUES the same shot as clip A (same camera setup and same moment continuing, as if the camera kept rolling —
the generator was asked to extend clip A), or is a DIFFERENT SHOT (an intentional cut: new angle, framing, subject,
place or time). Small differences in color, sharpness or a slight jump can happen even when it continues.
Compare the background, camera direction and framing first. A camera that keeps moving toward or away from the same
people is still the same shot. If clip B starts slightly earlier or later in that same movement than clip A ended,
it still CONTINUES. Answer with one JSON object only, no other text."""
KIND_ASK = """Frames labeled A are the end of clip A, frames labeled B are the start of clip B.
Return JSON exactly in this shape:
{"why": "<one short Korean sentence>", "kind": "cont" | "shot" | "unsure", "sure": 0.0}"""
KIND_SCHEMA = _obj(why={"type": "string"}, kind={"type": "string", "enum": ["cont", "shot", "unsure"]}, sure={"type": "number"})
KIND_A = (-12, -1)
KIND_B = (0, 12)
KIND_EDGE = 768


# ── 장면 만들기 ────────────────────────────────────────────
def img(frame, edge=EDGE):
    return aiapi.make_image(frame, edge=edge)


def _best_box(m, H, W, side_frac=0.45):
    """값 지도 m(작게 줄인 것)의 합이 가장 큰 정사각 자리 (원래 크기 x, y, 변)."""
    side = max(64, int(min(H, W) * side_frac))
    sy, sx = H / m.shape[0], W / m.shape[1]
    k = max(1, int(round(side / sx)))
    ii = cv2.integral(m.astype(np.float32))
    best, bx, by = -1.0, 0, 0
    for y in range(0, m.shape[0] - k + 1):
        for x in range(0, m.shape[1] - k + 1, 2):
            v = ii[y + k, x + k] - ii[y, x + k] - ii[y + k, x] + ii[y, x]
            if v > best:
                best, bx, by = v, x, y
    return min(W - side, int(bx * sx)), min(H - side, int(by * sy)), side


def focus_box(frame, side_frac=0.45):
    """초점 맞은 곳(잔결 상위 15%)이 가장 많이 들어가는 정사각 자리 (x, y, 변)."""
    from nfc import texture
    H, W = frame.shape[:2]
    m = texture.focus_mask(frame).astype(np.uint8)
    return _best_box(cv2.resize(m, (W // 8, H // 8), interpolation=cv2.INTER_AREA), H, W, side_frac)


def _edges(f):
    g = cv2.cvtColor(cv2.resize(f, (480, 270), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


CHANGE_MIN = 3.0             # 원본과 윤곽 차이가 이보다 작으면 '바뀐 곳'이 없다고 보고 초점 맞은 곳을 확대
CHANGE_SIDE = 0.4


def change_box(pairs, side_frac=CHANGE_SIDE):
    """처리 뒤와 원본의 윤곽 차이가 '한곳에 몰려' 가장 큰 자리 (겹침·과선명·일그러짐이 생기는 곳). pairs: [(처리 뒤, 원본)].
    카메라 따라가기·겹치기는 화면 전체가 조금씩 바뀌므로 합이 아니라 '평소보다 튀는 곳'(가장 큰 값 ÷ 평균)을 고르고,
    몇 화소 밀린 윤곽(위치 맞춤)은 차이로 보지 않는다 (윤곽을 조금 넓혀 서로 비교).
    색 맞춤은 윤곽을 거의 바꾸지 않으므로 색 차이는 잡지 않는다. 가장자리 5%는 빼고 찾는다.
    → (상자, 차이 정도) 또는 (None, 0)."""
    best, score, peak = None, 0.0, 0.0
    for proc, org in pairs:
        if proc is None or org is None or proc.shape != org.shape:
            continue
        ep, eo = _edges(proc), _edges(org)
        k = np.ones((3, 3), np.uint8)              # 몇 화소 밀린 것(위치 맞춤·따라가기)은 바뀐 것으로 보지 않는다
        d = np.maximum(ep - cv2.dilate(eo, k), 0) + np.maximum(eo - cv2.dilate(ep, k), 0)
        d = cv2.GaussianBlur(d, (0, 0), 8)
        h, w = d.shape
        my, mx = int(h * 0.05), int(w * 0.05)
        d[:my], d[-my:], d[:, :mx], d[:, -mx:] = 0, 0, 0, 0
        v = float(d.max())
        sc = v / (float(d.mean()) + 1.0)
        if v >= CHANGE_MIN and sc > score:
            best, score, peak = d, sc, v
    if best is None:
        return None, 0.0
    H, W = pairs[0][0].shape[:2]
    y, x = np.unravel_index(int(np.argmax(best)), best.shape)
    side = max(64, int(min(H, W) * side_frac))
    cx, cy = x * W / best.shape[1], y * H / best.shape[0]
    return (int(min(W - side, max(0, cx - side / 2))), int(min(H - side, max(0, cy - side / 2))), side), peak


def crop(frame, box, edge=CROP):
    x, y, s = box
    return aiapi.make_image(frame[y:y + s, x:x + s], edge=edge)


def seam_layout(get, cut, n, ref_a, ref_b, orig=None):
    """① 보낼 장면들 (이름표 + 장면). get(i): 처리 뒤 타임라인 순서의 i번째 장면, cut: 뒤 영상 첫 장의 번호, n: 장 수.
    ref_a/ref_b: 처리 전 원본 (앞 영상 마지막으로 쓰인 장, 뒤 영상 처음으로 쓰인 장).
    orig(i): 같은 자리의 처리 전 원본 (있으면 확대할 곳을 '처리로 가장 많이 바뀐 곳'으로 고른다)."""
    parts = ["REF_A (original clip A, last used frame, before processing):", img(ref_a),
             "REF_B (original clip B, first used frame, before processing):", img(ref_b)]
    used = []
    for o in SEAM_OFFSETS:
        i = cut + o
        if 0 <= i < n and i not in used:
            used.append(i)
            parts += [f"t={o:+d}", img(get(i))]
    fbox = focus_box(get(min(n - 1, cut + 1)))
    box = None
    if orig is not None:
        box, _ = change_box([(get(cut + o), orig(cut + o)) for o in CHANGE_AT if 0 <= cut + o < n])
    if box is not None and _overlap(box, fbox) < 0.5:       # 처리로 가장 많이 바뀐 곳이 인물(초점)과 다르면 둘 다
        for o in FOCUS_OFFSETS:
            i = cut + o
            if 0 <= i < n:
                parts += [f"CROP2 t={o:+d}", crop(get(i), fbox)]
    box = box or fbox
    for o in CROP_OFFSETS:
        i = cut + o
        if 0 <= i < n:
            parts += [f"CROP t={o:+d}", crop(get(i), box)]
    return parts


def _overlap(a, b):
    ax, ay, s = a
    bx, by, t = b
    w = max(0, min(ax + s, bx + t) - max(ax, bx))
    h = max(0, min(ay + s, by + t) - max(ay, by))
    return w * h / float(min(s * s, t * t))


def seam_ask(kind):
    """① 묻는 글 (장면들 뒤에 붙인다). kind: cont(이어진 화면) | shot(다른 숏)."""
    ctx = ("This join is a CONTINUOUS join: clip B continues the same shot as clip A." if kind == "cont" else
           "This join is a SHOT CHANGE: clip B is intentionally a different shot.")
    return [ctx, SEAM_ASK]


def over_sharp(frames, ref_a, ref_b):
    """과선명 (NFC가 잰 값): 처리 뒤 장면들의 초점 맞은 곳 잔결 ÷ 두 원본 중 선명한 쪽. → (문제인지, 배수).
    뒤 영상을 앞 영상만큼 선명하게 맞춘 것은 과선명이 아니므로 '선명한 쪽'과 비교한다.
    인물이 다가오면 원본도 몇 장 뒤 잔결이 늘어나므로(22번: 1.08 → 1.61배) 가장 작은 값으로 본다 — 과선명이면 모든 장이 높다."""
    from nfc import texture

    def lv(f):
        m = texture.focus_mask(f)
        return texture.lap_var(f, m) if int(m.sum()) >= 500 else 0.0
    base = max(lv(ref_a), lv(ref_b))
    if base < 1.0 or not frames:
        return False, 0.0
    r = min(lv(f) for f in frames) / base
    return r > OVER_SHARP, round(r, 2)


def confirm_times(at, dur):
    """다시 볼 시각(초): 의심되는 때를 가운데 두고 촘촘히. 구간이 길면 처음 의심된 때의 앞뒤를 본다."""
    at = sorted(a for a in at if 0 <= a <= dur) or [dur / 2]
    span = CONFIRM_STEP * (CONFIRM_N - 1)
    lo, hi = at[0], at[-1]
    mid = (lo + hi) / 2 if hi - lo <= span else lo
    a = min(max(0.0, mid - span / 2), max(0.0, dur - 0.1 - span))
    return [round(a + i * CONFIRM_STEP, 2) for i in range(CONFIRM_N) if a + i * CONFIRM_STEP <= max(0.0, dur - 0.05)]


def confirm_parts(frames_at, d):
    """다시 묻기 보낼 내용. frames_at: [(초, 장면 또는 만든 이미지)], d: 의심되는 결함 하나."""
    parts = []
    for t, f in frames_at:
        parts += [f"s={t:.1f}", f if isinstance(f, tuple) else img(f, CONFIRM_EDGE)]
    parts.append(CONFIRM_ASK % (d["code"], d["where"] or GEN_CODES[d["code"]]))
    return parts


def gen_check(send, frames_at, dense):
    """A 한 컷 검사. send(묶음 이름, parts, system, schema) → 답 글, dense(초 목록) → [(초, 장면)] (읽을 수 있는 것만).
    → {"defects": 확인된 것과 약한 것, "dropped": 다시 보고 뺀 것, "note", "desc", "texts": 받은 글들}."""
    t1 = send("gen", gen_parts(frames_at), GEN_SYS, GEN_SCHEMA)
    r = read_gen(t1)
    keep, drop, texts = [], [], [t1]
    dur = max(t for t, _f in frames_at) + 0.25
    for d in r["defects"]:
        if d["severity"] < 2:
            keep.append(d)
            continue
        ts = confirm_times(d["s"], dur)
        fs = dense(ts)
        if len(fs) < 3:                      # 다시 볼 장면이 없으면 첫 판단을 그대로 둔다
            keep.append(d)
            continue
        t2 = send("confirm", confirm_parts(fs, d), CONFIRM_SYS, CONFIRM_SCHEMA)
        texts.append(t2)
        try:
            c = read_confirm(t2)
        except aiapi.AIError:
            keep.append(d)
            continue
        (keep if c["real"] else drop).append({**d, "severity": c["severity"] if c["real"] else d["severity"],
                                              "sure": c["sure"], "what": c["what"]})
    return {**r, "defects": keep, "dropped": drop, "texts": texts}


def gen_times(dur, n=GEN_N):
    """A 보낼 시각(초): 고르게 n-2장 + 끝 1.5초 안에 2장 (생성 영상은 끝에서 잘 무너진다)."""
    if dur <= 0:
        return [0.0]
    even = [dur * (i + 0.5) / (n - 2) for i in range(n - 2)]
    tail = [max(0.0, dur - 1.0), max(0.0, dur - 0.25)]      # 맨 끝 장은 못 읽는 영상이 있어 0.25초 앞
    return sorted(set(round(t, 2) for t in even + tail))


def gen_parts(frames_at):
    """A 보낼 내용. frames_at: [(초, 장면 또는 만든 이미지)]."""
    parts = []
    for t, f in frames_at:
        parts += [f"s={t:.1f}", f if isinstance(f, tuple) else img(f)]
    parts.append(GEN_ASK)
    return parts


def kind_parts(a_frames, b_frames):
    """② 보낼 내용. a_frames/b_frames: [(라벨 숫자, 장면)]."""
    parts = []
    for o, f in a_frames:
        parts += [f"A t={o:+d}", img(f, KIND_EDGE)]
    for o, f in b_frames:
        parts += [f"B t={o:+d}", img(f, KIND_EDGE)]
    parts.append(KIND_ASK)
    return parts


# ── 답 읽기 ────────────────────────────────────────────────
def _num(v, lo, hi, d):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return d
    return min(hi, max(lo, x))


def _items(raw, key, codes, at_key):
    out = []
    for it in (raw.get(key) or []) if isinstance(raw, dict) else []:
        if not isinstance(it, dict) or it.get("code") not in codes:
            continue
        at = it.get(at_key)
        at = [a for a in (at if isinstance(at, list) else [at]) if isinstance(a, (int, float))]
        out.append({"code": it["code"], at_key: at[:8], "where": str(it.get("where") or "")[:80],
                    "severity": int(_num(it.get("severity"), 1, 3, 1)), "sure": round(_num(it.get("sure"), 0, 1, 0.5), 2)})
    return out


def read_seam(text):
    """① 답 → {"issues": [...], "note"} (읽지 못하면 AIError)."""
    raw = aiapi.parse_json(text)
    return {"issues": _items(raw, "issues", SEAM_CODES, "t"), "note": str(raw.get("note") or "")[:120]}


def read_gen(text):
    raw = aiapi.parse_json(text)
    return {"defects": _items(raw, "defects", GEN_CODES, "s"), "note": str(raw.get("note") or "")[:120],
            "desc": ""}           # 컷 설명 자리 (나중 기능)


def read_confirm(text):
    raw = aiapi.parse_json(text)
    if not isinstance(raw.get("real"), bool):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    return {"real": raw["real"], "what": str(raw.get("what") or "")[:120],
            "severity": int(_num(raw.get("severity"), 1, 3, 1)), "sure": round(_num(raw.get("sure"), 0, 1, 0.5), 2)}


def read_kind(text):
    raw = aiapi.parse_json(text)
    k = raw.get("kind")
    if k not in KIND_CODES:
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    return {"kind": k, "sure": round(_num(raw.get("sure"), 0, 1, 0.5), 2), "why": str(raw.get("why") or "")[:120]}


def found(issues, min_sev=2, min_sure=0.0):
    """문제라고 볼 것 (보통 정도 이상). AI가 못 재는 항목(과선명)은 뺀다."""
    return [i for i in issues if i["severity"] >= min_sev and i["sure"] >= min_sure and i["code"] not in NOT_BY_AI]


LINE_SURE = 0.55             # 가장자리 줄은 약함(1)이어도 이만큼 확신하면 문제로 (2026-12-22 시험: 약함으로 본 11·12·15번이 진짜였다)


def problems(issues):
    """① 답에서 문제로 볼 것: 보통 정도 이상 + 확신하는 가장자리 줄 (실제 기능과 정확도 시험이 같이 쓴다)."""
    return found(issues) + [i for i in issues if i["code"] == "line" and i["severity"] == 1 and i["sure"] >= LINE_SURE]


def agree(a, b, min_sev=2):
    """두 AI의 ①·A 판단이 같은지: 문제 있음/없음과 항목이 같으면 같다."""
    ca = {i["code"] for i in found(a, min_sev)}
    cb = {i["code"] for i in found(b, min_sev)}
    return (bool(ca) == bool(cb)) and (not ca or bool(ca & cb))

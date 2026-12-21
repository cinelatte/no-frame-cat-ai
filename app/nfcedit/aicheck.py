"""AI 검사 공통 부품 (중간본 40): 보낼 장면 고르기 · 묻는 글 · 답 형식 · 답 검사 · 두 AI 답 맞추기.

기능 ①(컷 연결 눈 검사)·A(생성 결함 찾기)·②(이어진 컷인지)가 같은 부품을 쓰고, 정확도 시험(aieval)도
실제 기능과 똑같은 장면 고르기와 묻는 글로 시험한다 — 시험 결과가 실제 기능의 정확도와 같게.

AI는 정해진 항목(code) 중에서 고르기만 한다. 화면을 바꾸는 숫자는 늘 NFC가 잰다.
답은 JSON 하나. 모르는 항목·범위 밖 값은 버린다 (검사 통과 못 한 답은 '읽지 못함').
"""
from __future__ import annotations

import cv2
import numpy as np

from . import aiapi

VER = 1                      # 묻는 글이나 장면 고르기를 바꾸면 올린다 (기억해 둔 답과 보고서를 나눔)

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

# ── ② 이어진 컷인지 ────────────────────────────────────────
KIND_CODES = {"cont": "이어진 화면", "shot": "다른 숏", "unsure": "모르겠음"}
KIND_SYS = """You are a film editor. Two AI-generated clips are placed one after another. Decide whether clip B
CONTINUES the same shot as clip A (same camera setup and same moment continuing, as if the camera kept rolling —
the generator was asked to extend clip A), or is a DIFFERENT SHOT (an intentional cut: new angle, framing, subject,
place or time). Small differences in color, sharpness or a slight jump can happen even when it continues.
Answer with one JSON object only, no other text."""
KIND_ASK = """Frames labeled A are the end of clip A, frames labeled B are the start of clip B.
Return JSON exactly in this shape:
{"kind": "cont" | "shot" | "unsure", "sure": 0.0, "why": "<one short Korean sentence>"}"""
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


def gen_times(dur, n=GEN_N):
    """A 보낼 시각(초): 고르게 n-2장 + 끝 1.5초 안에 2장 (생성 영상은 끝에서 잘 무너진다)."""
    if dur <= 0:
        return [0.0]
    even = [dur * (i + 0.5) / (n - 2) for i in range(n - 2)]
    tail = [max(0.0, dur - 1.0), max(0.0, dur - 0.25)]      # 맨 끝 장은 못 읽는 영상이 있어 0.25초 앞
    return sorted(set(round(t, 2) for t in even + tail))


def gen_parts(frames_at):
    """A 보낼 내용. frames_at: [(초, 장면)]."""
    parts = []
    for t, f in frames_at:
        parts += [f"s={t:.1f}", img(f)]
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


def read_kind(text):
    raw = aiapi.parse_json(text)
    k = raw.get("kind")
    if k not in KIND_CODES:
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    return {"kind": k, "sure": round(_num(raw.get("sure"), 0, 1, 0.5), 2), "why": str(raw.get("why") or "")[:120]}


def found(issues, min_sev=2, min_sure=0.0):
    """문제라고 볼 것 (보통 정도 이상)."""
    return [i for i in issues if i["severity"] >= min_sev and i["sure"] >= min_sure]


def agree(a, b, min_sev=2):
    """두 AI의 ①·A 판단이 같은지: 문제 있음/없음과 항목이 같으면 같다."""
    ca = {i["code"] for i in found(a, min_sev)}
    cb = {i["code"] for i in found(b, min_sev)}
    return (bool(ca) == bool(cb)) and (not ca or bool(ca & cb))

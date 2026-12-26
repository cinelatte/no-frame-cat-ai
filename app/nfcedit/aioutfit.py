"""옷 색만 맞추기의 AI 버튼들: 'AI 추천' · 'AI 검사' (중간본 44) · 'AI 자동 미세 조정' · '세 장면 함께 검사' (중간본 49).

색을 재고 바꾸는 계산은 늘 NFC가 한다. AI는 눈으로 보는 일만 한다.
- 추천: NFC가 '원본 색 남기기'마다 진하기를 재어 맞춘 후보 넷을 만들고, AI는 그중 기준과 가장 비슷한 것을 고른다 (중간본 51).
  전에는 진하기가 모두 같은 네 칸이라, 넷 다 1.8배 진해도 그중 하나를 골랐다. 기준 화면에서 뺀 천(배낭)은 회색으로 가려 보낸다. 값은 저절로 바뀌지 않는다.
- 검사: 원본·결과·바뀐 자리에 바둑판을 그려 보내고, 잘못된 칸 이름을 받는다. NFC가 그 칸에서 실제로 고칠 자리를 찾고,
  고칠 것이 없으면 그 지적은 버린다 (AI가 잘못 본 것을 사용자가 가려내지 않아도 되게). 세 장면을 한 번에 물을 수도 있다.
- 미세 조정: 색 기울기·밝기를 한 걸음씩 바꾼 모습을 나란히 보여 주고 기준에 더 가까운 쪽을 고르게 한다. 최대 두 번.
  진하기는 NFC가 재서 맞추고, 걸음마다 다시 재어 기준 색에서 멀어지면 그 걸음은 버리고 멈춘다.
보내는 것은 작은 정지 화면과 짧은 글뿐이다.
"""
from __future__ import annotations

import cv2
import numpy as np

from . import aiapi
from .aicheck import _num, _obj

KEEPS = (0.0, .2, .35, .5)
COLS, ROWS = 12, 7                     # 바둑판: A~L × 1~7
EDGE = 960
SHUFFLE = (2, 0, 3, 1)                 # 칸 차례를 섞어 보낸다 (앞이나 끝 것을 고르는 버릇을 줄이게)

PICK_SYS = """You are a film colorist. A uniform in a shot was recolored to match a REFERENCE shot from the same film.
You see the REFERENCE and four versions (A, B, C, D) of the same frame that differ only in how much of the uniform's own old hue is kept.
Saturation was already measured and equalized to the reference, so do not judge saturation. A flat grey area in the reference is another item (such as a backpack)
that is NOT part of the garment: ignore it, and in the versions compare the coat, trousers and cap, not the backpack.
Each version comes with a measurement of its hue against the reference cloth. Trust it when the two shots are lit alike; go by eye only when the light clearly differs.
Choose the version whose uniform a viewer would most readily accept as the SAME GARMENT as in the reference.
Judge the mix of brown/olive/khaki in lit and shaded cloth. Lighting and exposure of the two shots may differ — allow for that. Ignore faces, background and composition.
Answer in the JSON format. "why" must be one short Korean sentence in polite form (존댓말) about what matches or differs, without naming letters."""
PICK_SCHEMA = _obj(best={"type": "string", "enum": ["A", "B", "C", "D"]}, second={"type": "string", "enum": ["A", "B", "C", "D"]},
                   brightness={"type": "string", "enum": ["ok", "too_dark", "too_bright"]},
                   sure={"type": "number"}, why={"type": "string"})

CHECK_SYS = """You check an automatic recoloring of one garment in a film frame. Only the clothing (coat, trousers, cap, cloth straps of the same cloth) should change color.
For each frame of the shot you get the same picture three times with a grid (columns A-L, rows 1-7): ORIGINAL, RESULT, and CHANGED (pixels that were changed are tinted yellow).
Report only clear mistakes a viewer would notice:
- spill: something that is NOT the clothing changed color — skin, hair, leather, metal, a tree, the ground, the sky.
- missed: a part of the SAME clothing kept its old color, so the garment looks patchy.
Leather, gloves, buckles, scarves and other items that were left unchanged are correct.
Areas tinted BLUE in the CHANGED picture were deliberately handled separately by the user (for example a backpack left unchanged or given its own color): never report them. Slight softness at edges is fine.
Give the frame number and the grid cell that contains the centre of each mistake. At most 3 per frame, most visible first. If there are none, return an empty list.
"where" must be a short Korean noun phrase such as "왼쪽 뺨" or "오른쪽 소매 아래"."""
CHECK_SCHEMA = _obj(mistakes={"type": "array", "items": _obj(
    frame={"type": "integer"}, kind={"type": "string", "enum": ["spill", "missed"]}, cell={"type": "string"}, where={"type": "string"}, sure={"type": "number"})})


# ── 자동 미세 조정 ──
TUNE_MAX = 2
SCENES = ((.08, "처음"), (.5, "가운데"), (.92, "끝"))
TUNE_SIZE, MANY_SIZE = (8200, 1100), (11500, 600)          # 예상 비용용 (입력, 출력) 토큰: 두 번 묻는 것까지
# 한 걸음: 9도 · 옷 밝기 13%. 색 진하기는 맡기지 않는다 (정답을 아는 문제 10개에서 AI가 진하기는 거꾸로 고르는 일이 많았다)
AXES = {"hue": ("tone", 9.0), "light": ("bright", .13)}
SAY = {"light": ("어둡게", "밝게")}
ROW = {"hue": "HUE row (1 = {}, 2 = current, 3 = {})", "light": "LIGHTNESS row (1 = darker, 2 = current, 3 = lighter)"}



def tone_words(hue):
    """색 기울기 막대의 두 쪽 이름 (한국어 둘, 영어 둘). hue: 기준 옷의 색상각."""
    h = float(hue) % 360
    if 20 <= h < 150:
        return ("갈색 쪽", "초록 쪽"), ("browner/redder", "greener")
    if 150 <= h < 330:
        return ("초록 쪽", "보라 쪽"), ("greener", "more purple")
    return ("보라 쪽", "주황 쪽"), ("more purple", "more orange")


TUNE_SYS = """You are a film colorist doing a fine match of ONE garment. The uniform in a shot was recolored to match the uniform in a REFERENCE shot of the same film.
You get the REFERENCE, then one or two rows. Each row starts with the reference uniform (REF) and then shows the same frame three times, changing only one property of the uniform; picture 2 is always the current state.
A flat grey area in the reference is another item (such as a backpack), not part of the garment: ignore it.
For every row choose the picture whose uniform a viewer would most readily accept as the SAME GARMENT as in the reference, looking at that property.
Compare cloth with cloth in similar light: lit cloth with lit cloth, shaded cloth with shaded cloth. The two shots may have different exposure and white balance: use skin, sky and
neutral objects to judge how the light differs, and do not chase differences that come from the light itself.
Choose 2 when the current state is already as good as the others or when you are unsure. If a row is missing, answer 2 for it.
Answer in the JSON format. "why" must be one short Korean sentence in polite form (존댓말) that says how the current uniform differs from the reference, without row names or numbers."""
_ONE = {"type": "integer", "enum": [1, 2, 3]}
TUNE_SCHEMA = _obj(hue=_ONE, light=_ONE, sure={"type": "number"}, why={"type": "string"})


def tune_rows(plan, v, step, limit):
    """지금 값 둘레의 걸음들 → {hue·light: [줄인 값, 지금, 늘린 값]}. 움직일 수 없는 것은 뺀다."""
    out = {}
    for ax, (name, d) in AXES.items():
        a, b = limit[name]
        if ax == "light":                                    # 막대 1이 '기준만큼'이라 한 걸음을 실제 밝기 비율로 바꾼다
            g = np.log(max(plan.L0, 1) / max(plan.Lt, 1))
            if plan.curve is None or abs(g) < .06:
                continue
            dn, up = v[name] + np.log(1 - d * step[ax]) / g, v[name] + np.log(1 + d * step[ax]) / g
        else:
            dn, up = v[name] - d * step[ax], v[name] + d * step[ax]
        qs = [round(float(min(b, max(a, x))), 3) for x in (dn, up)]
        if abs(qs[0] - v[name]) < 1e-3 and abs(qs[1] - v[name]) < 1e-3:
            continue
        out[ax] = [dict(v, **{name: qs[0]}), dict(v), dict(v, **{name: qs[1]})]
    return out


def _crop(w, pad=.08):
    """옷이 많이 보이는 자리 (너무 길쭉하지 않게)."""
    H, W = w.shape
    m = w > .5
    if m.sum() < 400:
        return slice(0, H), slice(0, W)
    xs, ys = np.where(m.sum(0) > H * .01)[0], np.where(m.sum(1) > W * .01)[0]
    if not len(xs) or not len(ys):
        return slice(0, H), slice(0, W)
    x0, x1, y0, y1 = xs[0] - W * pad, xs[-1] + W * pad, ys[0] - H * pad, ys[-1] + H * pad
    h, k = y1 - y0, x1 - x0
    if k < h * .8:
        x0, x1 = x0 - (h * .8 - k) / 2, x1 + (h * .8 - k) / 2
    return slice(int(max(0, y0)), int(min(H, y1))), slice(int(max(0, x0)), int(min(W, x1)))


def strip(ims, S, ref):
    """기준 옷과 세 모습을 한 줄로 나란히 (떨어져 있으면 작은 색 차이를 잘 못 본다). ref: 기준 옷을 자른 화면."""
    out = []
    for n, q in [("REF", ref)] + [(str(i), im[S]) for i, im in enumerate(ims, 1)]:
        k = min(460 / q.shape[1], 420 / q.shape[0])
        q = cv2.resize(q, (int(q.shape[1] * k), int(q.shape[0] * k)), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        q = cv2.copyMakeBorder(q, 34, 6, 6, 6, cv2.BORDER_CONSTANT, value=(40, 40, 40))
        cv2.putText(q, n, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, .8, (255, 255, 255), 2, cv2.LINE_AA)
        out.append(q)
    h = max(q.shape[0] for q in out)
    return np.hstack([cv2.copyMakeBorder(q, 0, h - q.shape[0], 0, 0, cv2.BORDER_CONSTANT, value=(40, 40, 40)) for q in out])


def veil(img, off):
    """기준 화면에서 뺀 천(배낭)은 회색으로 가린다 — AI가 그 색을 옷 색으로 보지 않게."""
    if off is None or not off.any():
        return img
    out = img.copy()
    out[off > 0] = (96, 96, 96)
    return out


def tune_parts(ref, rows, w, hue=90.0):
    """ref: {"img", "w": 기준 화면의 옷 자리, "off": 뺀 자리}"""
    img = veil(ref["img"], ref.get("off"))
    p, S = ["REFERENCE:", aiapi.make_image(img, EDGE, 92)], _crop(w)
    R = img[_crop(ref["w"])]
    for ax, ims in rows.items():
        p += [ROW[ax].format(*tone_words(hue)[1]) + ", with the reference uniform at the left end:", aiapi.make_image(strip(ims, S, R), 1568, 93)]
    return p + ["Choose one picture for each row."]


def read_tune(text):
    raw = aiapi.parse_json(text)
    if any(raw.get(a) not in (1, 2, 3) for a in AXES):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    return {**{a: raw[a] for a in AXES}, "sure": round(_num(raw.get("sure"), 0, 1, .5), 2), "why": str(raw.get("why") or "")[:140]}


def move(v, rows, got, step, last, hue=90.0):
    """답대로 한 걸음. 두 AI가 서로 다르게 고른 것은 그대로 둔다. 지난번과 반대로 가면 반 걸음만, 같은 쪽이면 한 걸음 더."""
    new, say = dict(v), []
    for ax, qs in rows.items():
        a = {g[ax] for g in got}
        n = a.pop() if len(a) == 1 else 2
        if n == 2:
            step[ax] = min(step[ax], .5)
            continue
        name, d = AXES[ax][0], n - 2
        to = qs[n - 1][name]
        if last.get(ax) and last[ax] != d:
            to = round((v[name] + to) / 2, 3)
        last[ax] = d
        if abs(to - v[name]) < 1e-3:
            continue
        new[name] = to
        say.append((SAY[ax] if ax in SAY else [t + "으로" for t in tone_words(hue)[0]])[d > 0])
    return new, " · ".join(say)


def pick_parts(ref, cands, hue=90.0):
    """ref: 기준 화면(뺀 천은 가린 것). cands: KEEPS 차례의 [{"out": 화면, "g": 잰 것}, …]."""
    p = ["REFERENCE:", aiapi.make_image(ref, EDGE, 92)]
    words = tone_words(hue)[1]
    for name, j in zip("ABCD", SHUFFLE):
        g = cands[j].get("g")
        d = "" if not g else " (measured hue: same as the reference)" if abs(g["hue"]) < 3 else f" (measured hue: {abs(g['hue']):.0f} degrees {words[g['hue'] > 0]} than the reference)"
        p += [f"Version {name}{d}:", aiapi.make_image(cands[j]["out"], EDGE, 92)]
    return p + ["Which version matches the REFERENCE uniform best?"]


def read_pick(text):
    raw = aiapi.parse_json(text)
    if raw.get("best") not in ("A", "B", "C", "D"):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    tips = []
    if raw.get("brightness") in ("too_dark", "too_bright"):
        tips.append("옷 밝기를 조금 " + ("밝게" if raw["brightness"] == "too_dark" else "어둡게"))
    return {"i": SHUFFLE["ABCD".index(raw["best"])], "why": str(raw.get("why") or "")[:140], "tips": tips, "sure": round(_num(raw.get("sure"), 0, 1, .5), 2)}


def grid(img, tint=None, kept=None):
    """바둑판을 그린 화면. tint: 바뀐 자리(0~1)를 노랗게. kept: 사용자가 일부러 뺀 자리를 파랗게."""
    h = int(round(img.shape[0] * 1152 / img.shape[1]))
    im = cv2.resize(img, (1152, h), interpolation=cv2.INTER_AREA)
    if tint is not None:
        w = cv2.resize(tint, (1152, h), interpolation=cv2.INTER_AREA)[..., None]
        g = cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR).astype(np.float32)
        im = np.clip(g * (1 - .6 * w) + np.float32([40, 215, 255]) * .6 * w, 0, 255).astype(np.uint8)
        if kept is not None and kept.any():
            z = cv2.resize(kept.astype(np.float32), (1152, h), interpolation=cv2.INTER_AREA)[..., None]
            im = np.clip(im * (1 - .6 * z) + np.float32([255, 120, 30]) * .6 * z, 0, 255).astype(np.uint8)
    for i in range(COLS):
        x = int(1152 * i / COLS)
        cv2.line(im, (x, 0), (x, h), (255, 255, 255), 1)
        for j in range(ROWS):
            y = int(h * j / ROWS)
            cv2.line(im, (0, y), (1152, y), (255, 255, 255), 1)
            for c, t in (((0, 0, 0), 3), ((255, 255, 255), 1)):
                cv2.putText(im, f"{chr(65 + i)}{j + 1}", (x + 4, y + 15), cv2.FONT_HERSHEY_SIMPLEX, .42, c, t, cv2.LINE_AA)
    return im


def check_parts(shots):
    """shots: [(원본, 결과, 바뀐 자리, 일부러 뺀 자리 또는 None), …]"""
    p = []
    for i, (img, out, w, kept) in enumerate(shots, 1):
        blue = ", blue = deliberately handled separately by the user" if kept is not None and kept.any() else ""
        for name, g in (("ORIGINAL", grid(img)), ("RESULT", grid(out)), (f"CHANGED (yellow = recolored{blue})", grid(img, w, kept))):
            p += [f"Frame {i} — {name}:", aiapi.make_image(g, 1152, 90)]
    return p + ["List the mistakes."]


def read_check(text):
    raw, out = aiapi.parse_json(text), []
    if not isinstance(raw.get("mistakes"), list):
        raise aiapi.AIError("AI의 답을 읽지 못했습니다.")
    for m in raw["mistakes"][:9]:
        if not isinstance(m, dict):
            continue
        c = str(m.get("cell") or "").strip().upper()
        if m.get("kind") in ("spill", "missed") and len(c) >= 2 and "A" <= c[0] <= chr(64 + COLS) and c[1:].isdigit() and 1 <= int(c[1:]) <= ROWS:
            out.append({"frame": max(0, int(_num(m.get("frame"), 1, 9, 1)) - 1), "kind": m["kind"], "col": ord(c[0]) - 65, "row": int(c[1:]) - 1, "where": str(m.get("where") or "")[:40],
                        "sure": round(_num(m.get("sure"), 0, 1, .5), 2)})
    return out


def spot(plan, img, f, w, m, kept=None):
    """AI가 짚은 칸에서 실제로 고칠 자리(0~1)를 찾는다. 없으면 None (AI가 잘못 본 것으로 치고 버린다).
    kept: 사용자가 일부러 뺀 자리 — '색이 안 바뀐 옷'으로 되돌려 넣지 않는다."""
    from nfc import outfit
    H, W = w.shape
    cx, cy = (m["col"] + .5) / COLS * W, (m["row"] + .5) / ROWS * H
    rx, ry = W / COLS * .85, H / ROWS * .85
    x0, x1, y0, y1 = int(max(0, cx - rx)), int(min(W, cx + rx)), int(max(0, cy - ry)), int(min(H, cy + ry))
    q = w[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.hypot((xx - cx) / rx, (yy - cy) / ry)
    if m["kind"] == "spill":
        ok = cv2.erode((q > .35).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        cost = d
    else:                                                            # 안 바뀐 곳 가운데 옷과 색이 가까운 자리
        f = int(np.clip(f, 0, plan.sc.n - 1))
        h, r, l = outfit.feats(outfit.lab_of(img[y0:y1, x0:x1]), 2.0)
        dh = np.abs(outfit.hdiff(h, plan.hm[f]))
        ok = (q < .25) & (dh < 48) & (r > max(.06, plan.rm[f] * .3)) & (r < plan.rm[f] * 1.9) & (l > 6)
        for (a0, a1, X, *_) in plan.sc.tracks:                     # 얼굴은 옷이 아니다
            if a0 <= f <= a1:
                z = np.ones(ok.shape, np.uint8)
                cv2.fillPoly(z, [np.round(X[f - a0][outfit.OV] * W / plan.sc.size[0] - [x0, y0]).astype(np.int32)], 0)
                ok &= z > 0
        if kept is not None:
            ok &= kept[y0:y1, x0:x1] < .2
        ok = cv2.erode(ok.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        cost = d + dh / 60
    if ok.sum() < 12:
        return None
    i = int(np.argmin(np.where(ok, cost, 9e9)))
    y, x = divmod(i, ok.shape[1])
    return (x0 + x + .5) / W, (y0 + y + .5) / H

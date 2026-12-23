"""생성 결함 찾기(중간본 50) 시험 문제 만들기: 진짜 컷 31개 + 일부러 만든 결함.
NFC가 실제로 보낼 화면과 글(nfcedit/gencheck.py)을 그대로 폴더에 담는다.
사용: python 100_gen_build.py <클립 폴더> <나갈 폴더> [번호,…]      한 사례 = <나갈 폴더>/<번호>/question.txt + 01.jpg…
"""
import base64
import glob
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfc import face                         # noqa: E402
from nfcedit import gencheck as gc           # noqa: E402

CLIPS = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/nfc_set/clips"
YY, XX = np.mgrid[0:1080, 0:1920].astype(np.float32)


def grab(nn, want=None):
    """클립에서 원하는 때(초)의 화면들 + 전체의 작은 화면(장면 바뀜 재기용)."""
    c = cv2.VideoCapture(glob.glob(f"{CLIPS}/{nn}_*")[0])
    fps, n = c.get(5), int(c.get(7))
    idx = {min(n - 1, int(round(t * fps))): t for t in want or ()}
    got, small, i = {}, [], 0
    while True:
        if i in idx or want is None and i % 2 == 0:
            ok, f = c.read()
        else:
            ok, f = c.grab(), None
        if not ok:
            break
        if want is None and f is not None:
            small.append(cv2.cvtColor(cv2.resize(f, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
        if i in idx:
            got[idx[i]] = f
        i += 1
    return ([(t, got[t]) for t in sorted(got)] if want is not None else small), n / fps, fps


def at(tab, t):
    k = sorted(tab)
    return np.array([np.interp(t, k, [tab[q][j] for q in k]) for j in range(len(tab[k[0]]))])


def paste(f, patch, m, x, y):
    h, w = patch.shape[:2]
    x, y = int(x), int(y)
    a, b, c, d = max(0, x), max(0, y), min(1920, x + w), min(1080, y + h)
    if c <= a or d <= b:
        return f
    f = f.copy()
    mm = m[b - y:d - y, a - x:c - x, None]
    f[b:d, a:c] = (f[b:d, a:c] * (1 - mm) + patch[b - y:d - y, a - x:c - x] * mm).astype(np.uint8)
    return f


def cut_out(f, rect, dark=0):
    """rect 안의 사물만 오려낸다 (밝은 벽 앞은 밝기로, 아니면 grabCut) → 조각, 부드러운 가림."""
    if dark:
        x, y, w, h = rect
        q = f[y:y + h, x:x + w].copy()
        m = cv2.morphologyEx((cv2.GaussianBlur(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY), (0, 0), 2) < dark).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        return q, cv2.GaussianBlur(cv2.erode(m, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 1.2)
    x, y, w, h = rect
    p = 40
    x0, y0 = max(0, x - p), max(0, y - p)
    q = f[y0:y + h + p, x0:x + w + p]
    m = np.zeros(q.shape[:2], np.uint8)
    cv2.grabCut(cv2.convertScaleAbs(q, alpha=1.6), m, (x - x0, y - y0, w, h), np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_RECT)
    m = ((m == 1) | (m == 3)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    m = (lab == 1 + np.argmax(st[1:, 4])).astype(np.float32) if n > 1 else m.astype(np.float32)
    return q[y - y0:y - y0 + h, x - x0:x - x0 + w].copy(), cv2.GaussianBlur(m, (0, 0), 1.5)[y - y0:y - y0 + h, x - x0:x - x0 + w]


def one(nn, t):
    return grab(nn, [t])[0][0][1]


# --- 일부러 만든 결함: 각각 (번호, 바탕 클립, 정답 코드들, 보이는 때, 자리(0~1), 설명, 만들기 함수) ---
def warp(f, dx, dy):
    return cv2.remap(f, XX + dx.astype(np.float32), YY + dy.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def blob(cx, cy, r):
    return np.clip(1 - np.hypot(XX - cx, YY - cy) / r, 0, 1)


def syn():
    F = face.Faces()
    out = []

    def add(cid, nn, codes, a, b, box, why, ap):
        out.append(dict(id=cid, clip=nn, codes=codes, at=[a, b], box=box, why=why, ap=ap))

    # 1 사람이 잠깐 나타났다 사라짐
    src = one("08", .1)
    y0, sd = 40, 520
    x0 = 700
    pm = np.clip((0.47 - np.hypot(*(np.mgrid[0:sd, 0:sd].astype(np.float32) / sd - .5))) / .1, 0, 1)
    add("S01", "08", ["pop", "ghost"], 1.8, 2.9, [.72, .04, .99, .52], "오른쪽 위에 사람이 하나 더 나타났다 사라짐",
        lambda t, f: paste(f, src[y0:y0 + sd, x0:x0 + sd], pm, 1380, y0) if 1.8 <= t <= 2.9 else f)
    # 2 올린 팔이 제자리에서 사라졌다 다시 나타남
    base = one("18", 3.5)
    m2 = cv2.GaussianBlur(((XX < 560) & (YY < 900)).astype(np.float32), (0, 0), 14)[..., None]
    add("S02", "18", ["pop", "body"], 4.9, 5.7, [.05, .15, .32, .85], "올린 팔이 잠깐 없어졌다 다시 생김",
        lambda t, f: (f * (1 - m2) + base * m2).astype(np.uint8) if 4.9 <= t <= 5.7 else f)
    # 3 얼굴이 녹아내림
    def face_at(f):
        L = F.find(f)
        return max(L, key=lambda q: np.ptp(q, 0).max()) if len(L) else None

    def melt(t, f):
        if not 1.7 <= t <= 3.2:
            return f
        L = face_at(f)
        if L is None:
            return f
        c, r = L.mean(0), np.ptp(L, 0).max() * .62
        k = blob(c[0], c[1], r) ** 1.2
        return warp(f, r * .06 * k * np.sin(YY / (r * .06)), -r * .22 * k * (.6 + .4 * np.sin(XX / (r * .09))))
    add("S03", "14", ["face", "collapse"], 1.7, 3.2, [.4, .1, .8, .8], "얼굴이 녹아내림", melt)
    # 4 한쪽 눈이 아래로 내려간 얼굴 (모양은 멀쩡, 자리만 틀림)
    def eye(t, f):
        if not 4.0 <= t <= 5.2:
            return f
        L = face_at(f)
        if L is None:
            return f
        r = np.ptp(L, 0).max()
        e = (L[33] + L[133]) / 2 if len(L) > 400 else L[33]
        k = np.clip(blob(e[0], e[1] + r * .06, r * .24) * 1.6, 0, 1)
        return warp(f, 0 * XX, -r * .10 * k)
    add("S04", "31", ["face"], 4.0, 5.2, [.4, .1, .75, .7], "한쪽 눈이 아래로 처짐", eye)
    # 5 반투명한 사람이 하나 더
    def ghost(t, f):
        if t < 1.2:
            return f
        g = cv2.warpAffine(f, np.float32([[1, 0, -430], [0, 1, 0]]), (1920, 1080), borderMode=cv2.BORDER_REFLECT)
        x, y, s = gc.focus_box(f)
        m = np.zeros((1080, 1920), np.float32)
        m[y:y + s, max(0, x - 430):max(0, x - 430) + s] = .42
        m = cv2.GaussianBlur(m, (0, 0), 25)[..., None]
        return (f * (1 - m) + g * m).astype(np.uint8)
    add("S05", "05", ["ghost", "pop"], 1.2, 99, None, "반투명한 모습이 겹쳐 하나 더 보임", ghost)
    # 6 끝 1초 동안 화면이 녹아 무너짐
    rng = np.random.default_rng(3)
    n1, n2 = (cv2.resize(cv2.GaussianBlur(rng.standard_normal((270, 480)).astype(np.float32), (0, 0), 5), (1920, 1080)) for _ in range(2))

    def fall(dur):
        def ap(t, f):
            lo = dur - 1.0
            if t < lo:
                return f
            a = 420 * min(1, .15 + .85 * (t - lo))
            return cv2.GaussianBlur(warp(f, n1 * a, n2 * a), (0, 0), 1.5)
        return ap
    d20 = grab("20")[1]
    add("S06", "20", ["collapse", "face", "body"], d20 - 1, 99, None, "끝 1초 동안 모양이 무너짐", fall(d20))
    # 7 장갑 낀 손가락이 뭉개져 하나로 녹음
    hand = {2.0: (560, 845), 3.0: (440, 885), 4.0: (325, 930), 5.0: (250, 960)}

    def melt_hand(t, f):
        if not 2.6 <= t <= 4.2:
            return f
        x, y = at(hand, t)
        k = np.clip(blob(x, y + 30, 210) * 2, 0, 1)
        g = warp(f, 40 * k * np.sin(YY / 21), 46 * k * np.sin(XX / 26))
        g2 = cv2.GaussianBlur(g, (0, 0), 7)
        kk = (np.clip(blob(x, y + 30, 170) * 2, 0, 1) * .8)[..., None]
        return (g * (1 - kk) + g2 * kk).astype(np.uint8)
    add("S07", "08", ["hand", "collapse", "body"], 2.6, 4.2, [.05, .65, .4, 1], "왼쪽 장갑 손가락이 녹아 뭉개짐", melt_hand)
    # 8 탄창 주머니가 몸 밖에 하나 더
    f12 = one("12", 3.5)
    X8 = (488, 370, 105, 290)
    p8, m8 = cut_out(f12, X8)
    add("S08", "12", ["body", "pop", "hand"], 3.0, 99, None, "탄창 주머니가 몸 밖 허공에 하나 더 떠 있음", lambda t, f: paste(f, p8, m8, X8[0] + S8[0], X8[1] + S8[1]) if t >= 3.0 else f)
    # 9 벽의 뜻 없는 글자
    from PIL import Image, ImageDraw, ImageFont
    fp = next((p for p in glob.glob("/usr/share/fonts/**/*", recursive=True) if "CJK" in p and "Bold" in p), None)
    im = Image.new("L", (1920, 1080), 0)
    ImageDraw.Draw(im).text((1310, 150), "됽뷁혱\n꿻쀍돟", font=ImageFont.truetype(fp, 130), fill=255, spacing=20)
    tx = np.array(im)
    tx = cv2.remap(tx, XX + n1 * 160, YY + n2 * 160, cv2.INTER_LINEAR)[..., None] / 255. * .8
    add("S09", "18", ["text"], 0, 99, [.66, .1, .98, .45], "뒤 벽에 뜻 없는 일그러진 글자", lambda t, f: (f * (1 - tx) + np.array([30, 30, 120]) * tx).astype(np.uint8))
    # 10 오른쪽 가장자리에 손이 잠깐 나타남 (가장자리 결함: 확대해서 가릴 수 있는 것)
    g18 = one("18", 4.6)
    p10, m10 = cut_out(g18, (270, 300, 330, 460), 70)
    add("S10", "20", ["pop", "body", "hand"], 1.0, 1.9, [.86, .3, 1, .75], "오른쪽 가장자리에 남의 손이 잠깐 나타남",
        lambda t, f: paste(f, p10, m10, 1660, 430) if 1.0 <= t <= 1.9 else f)
    return out


S8 = (-78, 6)

if __name__ == "__main__":
    out, only = sys.argv[2], sys.argv[3].split(",") if len(sys.argv) > 3 else None
    F = face.Faces()
    cases = [dict(id=f"{i:02d}", clip=f"{i:02d}", codes=[], ap=None, why="") for i in range(1, 32)] + syn()
    truth = {}
    for c in cases:
        truth[c["id"]] = {k: c.get(k) for k in ("clip", "codes", "at", "box", "why")}
        if only and c["id"] not in only:
            continue
        small, dur, fps = grab(c["clip"])
        cuts = gc.cuts_of(small, fps / 2)
        fs = grab(c["clip"], gc.times(0, dur))[0]
        if c["ap"]:
            fs = [(t, c["ap"](t, f)) for t, f in fs]
        p = gc.parts(fs, cuts, F.find)
        d = os.path.join(out, c["id"])
        os.makedirs(d, exist_ok=True)
        for q in glob.glob(d + "/*"):
            os.remove(q)
        lines, k, tok = ["[SYSTEM]", gc.SYS, "", "[MESSAGE]"], 0, 0
        for x in p:
            if isinstance(x, str):
                lines.append(x)
            else:
                k += 1
                open(f"{d}/{k:02d}.jpg", "wb").write(x[0] if isinstance(x[0], bytes) else base64.b64decode(x[0]))
                tok += -(-x[2] // 28) * -(-x[3] // 28)
                lines.append(f"[image file: {d}/{k:02d}.jpg]")
        open(d + "/question.txt", "w").write("\n".join(lines))
        truth[c["id"]].update(dur=round(dur, 2), cuts=cuts, tokens=tok, images=k)
        print(c["id"], c["clip"], f"{dur:.1f}s", "cuts", cuts, "imgs", k, "tok", tok, flush=True)
    if not only:
        json.dump(truth, open(os.path.join(out, "..", "truth.json"), "w"), ensure_ascii=False, indent=1)

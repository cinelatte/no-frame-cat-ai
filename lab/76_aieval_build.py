"""AI 검사 시험 묶음 만들기 (중간본 40, 개발용).

    python lab/76_aieval_build.py <출력 폴더>

① 컷 연결 눈 검사: 실제 결과(중간본 34 나쁨·36 좋음, 31컷 묶음 좋음) + 좋은 결과에 NFC가 낼 수 있는 실패를
   그대로 흉내 낸 나쁜 예(겹침·과선명·위치 튐·색 튐·가장자리 줄·흐려짐·일그러짐).
A 생성 결함 찾기: 31컷 일부 클립 (정답은 사람이 보고 붙인 것, tag가 unsure면 점수에 넣지 않음).
② 이어진 컷인지: 31컷 30곳 (lab/truth30.json).

장면 고르기와 이미지 만들기는 nfcedit.aicheck 그대로 (실제 기능과 같은 입력). 묻는 글은 넣지 않는다 —
시험할 때 그때의 묻는 글을 붙인다 (묻는 글을 고쳐도 묶음을 다시 만들 필요 없음).
"""
import json
import os
import shutil
import subprocess
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
from nfcedit import aicheck as ac, seamwork as sw  # noqa: E402

FF = shutil.which("ffmpeg")
FP = shutil.which("ffprobe")
sw.setup(ffmpeg=FF, ffprobe=FP)
CLIPS = "/home/claude/nfc_set/clips"
B31 = "/tmp/b42/b42.mp4"        # 중간본 42 결과 (가장자리 띠를 고친 뒤)
OLD31 = "/tmp/b31/b31.mp4"      # 중간본 37 결과: 11·12·15번 가장자리에 실제로 어두운 띠가 있다
V34 = "/tmp/s10/v34/장면10_NFC_자동처리_중간본34.mp4"
V36 = "/tmp/s10/v34/장면10_NFC_자동처리_중간본36.mp4"
S10 = ["/tmp/s10/src/1_Scene10_Cut1_1080.mp4", "/tmp/s10/src/2_scene10_cut2-1_1080.mp4", "/tmp/s10/src/3_scene10_Cut2-2_1080.mp4"]
F = 29400000
OUT = sys.argv[1]
names = sorted(os.listdir(CLIPS))
clip = {n[:2]: os.path.join(CLIPS, n) for n in names}


def read(path, a, n):
    """영상의 a번째 장부터 n장 (BGR)."""
    r = subprocess.run([FF, "-v", "error", "-i", path, "-vf", f"select='between(n,{a},{a + n - 1})',format=bgr24",
                        "-fps_mode", "vfr", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return [f.copy() for f in np.frombuffer(r, np.uint8).reshape(-1, 1080, 1920, 3)]


_src = {}


def orig(path, i):
    """원본 클립의 24fps로 맞춘 i번째 장 (엔진과 같은 방법)."""
    if path not in _src:
        from nfc import io as nio
        d = int(float(nio.probe(path)["duration"]) * 705600000)
        _src[path] = sw.SeamJob(path, (0, d), path, (0, d))
    return _src[path].A.get(i)


def n_orig(path):
    orig(path, 0)
    return _src[path].A.n


cases = []


def save(cid, group, parts, truth, note, **kw):
    d = os.path.join(OUT, "cases", cid)
    os.makedirs(d, exist_ok=True)
    lay, k = [], 0
    for p in parts:
        if isinstance(p, str):
            lay.append({"text": p})
        else:
            k += 1
            fn = f"{k:02d}.jpg"
            with open(os.path.join(d, fn), "wb") as f:
                f.write(p[0])
            lay.append({"img": fn, "w": p[2], "h": p[3]})
    cases.append(dict({"id": cid, "group": group, "truth": truth, "note": note, "layout": lay}, **kw))
    print(cid, group, truth, flush=True)


# ── ① 처리 결과 ────────────────────────────────────────────
def seam_frames(video, cut):
    a = cut - 12
    fr = read(video, a, 37)
    return fr, 12            # fr[12] = 뒤 영상 첫 장


ONLY = set(filter(None, os.environ.get("ONLY", "").split(",")))      # 이 사례만 다시 만들기


def seam_case(cid, video, cut, ref_a, ref_b, kind, truth, note, ops=None, src=None):
    """src: (앞 원본 경로, 앞 마지막 쓰인 장, 뒤 원본 경로, 뒤 처음 쓰인 장) — 확대할 곳을 고르는 원본."""
    if ONLY and cid not in ONLY:
        return None, None
    fr, c = seam_frames(video, cut)
    if ops:
        fr = ops(fr, c)
    og = None
    if src:
        pa, al, pb, bs = src
        og = lambda i: orig(pa, al + 1 + (i - c)) if i < c else orig(pb, bs + (i - c))   # noqa: E731
    parts = ac.seam_layout(lambda i: fr[i], c, len(fr), ref_a, ref_b, og)
    save(cid, "seam", parts, truth, note, kind=kind)
    return fr, c


# 31컷 이어진 곳: (번호, 타임라인 컷 자리, 앞 끝 프레임, 뒤 시작 프레임) — /tmp/b31 log.txt·cont.txt (중간본 37 결과)
CONT = [("01", 229, 6732600000, 29400000), ("04", 674, 2822400000, 88200000), ("06", 909, 3469200000, 529200000),
        ("11", 1467, 3528000000, 117600000), ("12", 1596, 3910200000, 382200000), ("13", 1769, 5468400000, 147000000),
        ("15", 2234, 6762000000, 382200000), ("22", 3540, 4733400000, 29400000), ("23", 3670, 3851400000, 470400000)]
OLD_LINE = [x for x in CONT if x[0] in ("11", "12", "15")]
# 31컷 다른 숏 (선명도 맞춤이 걸린 곳 포함) — 컷 자리는 out.txt '이음새 시각'
SHOT = [("02", 468), ("10", 1347), ("17", 2607), ("20", 2969), ("25", 3968), ("28", 4378)]


def refs(nn, a_end, b_start):
    a, b = clip[nn], clip[f"{int(nn) + 1:02d}"]
    return orig(a, a_end // F - 1), orig(b, b_start // F)


# 흉내 낸 실패 (NFC가 실제로 낼 수 있는 모양)
def op_double(fr, c):
    out = list(fr)
    for k in range(0, 10):
        g = cv2.warpAffine(fr[c - 1], np.float32([[1, 0, 26], [0, 1, 6]]), (1920, 1080), borderMode=cv2.BORDER_REFLECT)
        w = 0.45 * (1 - k / 10)
        out[c + k] = cv2.addWeighted(fr[c + k], 1 - w, g, w, 0)
    return out


def op_sharp(fr, c):
    out = list(fr)
    for k in range(c, len(fr)):
        amt = 2.4 * max(0.0, 1 - (k - c) / 40)
        bl = cv2.GaussianBlur(fr[k], (0, 0), 1.2)
        out[k] = cv2.addWeighted(fr[k], 1 + amt, bl, -amt, 0)
    return out


def op_jump(fr, c):
    m = cv2.getRotationMatrix2D((960, 540), 0, 1.12)
    m[0, 2] += 48
    m[1, 2] += 20
    return fr[:c] + [cv2.warpAffine(f, m, (1920, 1080), borderMode=cv2.BORDER_REFLECT) for f in fr[c:]]


def op_tone(fr, c):
    lut = np.clip(np.arange(256) * 1.0 + 26, 0, 255).astype(np.uint8)
    out = []
    for f in fr[c:]:
        g = cv2.LUT(f, lut)
        g[..., 2] = cv2.add(g[..., 2], 14)
        g[..., 0] = cv2.subtract(g[..., 0], 10)
        out.append(g)
    return fr[:c] + out


def op_line(fr, c):
    out = list(fr)
    for k in range(c, len(fr)):
        g = np.zeros_like(fr[k])
        g[14:, 10:] = fr[k][:-14, :-10]
        out[k] = g
    return out


def op_blur(fr, c):
    out = list(fr)
    for k in range(c - 2, c + 9):
        out[k] = cv2.GaussianBlur(fr[k], (0, 0), 3.2)
    return out


WARP_AT = {"11": (690, 260, 420)}      # 얼굴 자리 (초점 맞은 곳이 얼굴이 아닌 컷)


def op_warp(fr, c, at=None):
    out = list(fr)
    x0, y0, s = at or ac.focus_box(fr[c + 1])
    yy, xx = np.mgrid[0:1080, 0:1920].astype(np.float32)
    cx, cy = x0 + s / 2, y0 + s / 2
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (s / 2)
    fall = np.clip(1 - r, 0, 1) ** 1.5
    for k in range(c, c + 6):
        a = 30 * (1 - (k - c) / 7)
        mx = xx + a * fall * np.sin(yy / 11.0)
        my = yy + a * fall * np.cos(xx / 13.0)
        out[k] = cv2.remap(fr[k], mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return out


OPS = {"double": op_double, "sharp": op_sharp, "jump": op_jump, "tone": op_tone, "line": op_line, "blur": op_blur,
       "warp": op_warp}
SYN = [("double", "01"), ("double", "22"), ("sharp", "11"), ("sharp", "23"), ("jump", "04"), ("jump", "15"),
       ("tone", "06"), ("tone", "12"), ("line", "13"), ("line", "22"), ("blur", "01"), ("blur", "15"),
       ("warp", "22"), ("warp", "11")]


def build_seam():
    # 장면 10 (중간본 34 나쁨 · 중간본 36 좋음) — 앞 끝·뒤 시작은 실행 기록
    s1 = (orig(S10[0], 161 - 1), orig(S10[1], 1))
    k1 = (S10[0], 160, S10[1], 1)
    seam_case("s10_v34_1", V34, 161, *s1, "cont", {"bad": True, "codes": ["sharp"], "amb": True},
              "장면 10 이음새 1, 중간본 34: 얼굴이 조금 더 날카로움 (선명도 1.6 · σ1.2) — 눈으로는 약해 점수 밖", src=k1)
    seam_case("s10_v34_2", V34, 294, orig(S10[1], 134 - 1), orig(S10[2], 13), "cont", {"bad": True, "codes": ["double"]},
              "장면 10 이음새 2, 중간본 34: 안개·인물이 두 겹으로 겹쳐 보임", src=(S10[1], 133, S10[2], 13))
    seam_case("s10_v36_1", V36, 161, *s1, "cont", {"bad": False, "codes": []}, "장면 10 이음새 1, 중간본 36 (고친 뒤)", src=k1)
    seam_case("s10_v36_2", V36, 291, orig(S10[1], 131 - 1), orig(S10[2], 16), "cont", {"bad": False, "codes": []},
              "장면 10 이음새 2, 중간본 36 (고친 뒤)", src=(S10[1], 130, S10[2], 16))
    base = {}
    for nn, cut, ae, bs in CONT:
        ra, rb = refs(nn, ae, bs)
        src = (clip[nn], ae // F - 1, clip[f"{int(nn) + 1:02d}"], bs // F)
        base[nn] = (cut, ra, rb, src)
        seam_case(f"b31_{nn}", B31, cut, ra, rb, "cont", {"bad": False, "codes": []}, f"31컷 {nn}번 이어진 곳 (중간본 42 결과)",
                  src=src)
    # 진짜 실패 (중간본 37): 모핑이 어두운 끝줄을 띠로 늘림. 처음에는 '문제 없음'으로 잘못 적었던 곳 (2026-12-22 바로잡음)
    for nn, cut, ae, bs in OLD_LINE:
        ra, rb = refs(nn, ae, bs)
        src = (clip[nn], ae // F - 1, clip[f"{int(nn) + 1:02d}"], bs // F)
        amb = {"amb": True} if nn == "11" else {}       # 11번은 물결 모양으로 옅어 점수 밖
        seam_case(f"old_line_{nn}", OLD31, cut, ra, rb, "cont", {"bad": True, "codes": ["line"], **amb},
                  f"31컷 {nn}번, 중간본 37 결과: 화면 {'위' if nn == '11' else '아래'}쪽에 어두운 띠 (실제 실패)", src=src)
    for nn, cut in SHOT:
        a, b = clip[nn], clip[f"{int(nn) + 1:02d}"]
        seam_case(f"b31_{nn}", B31, cut, orig(a, n_orig(a) - 1), orig(b, 0), "shot", {"bad": False, "codes": []},
                  f"31컷 {nn}번 다른 숏 (중간본 42 결과)", src=(a, n_orig(a) - 1, b, 0))
    for code, nn in SYN:
        cut, ra, rb, src = base[nn]
        op = OPS[code]
        if code == "warp" and nn in WARP_AT:
            op = lambda fr, c, at=WARP_AT[nn]: op_warp(fr, c, at)      # noqa: E731
        amb = {"amb": True} if (code, nn) == ("sharp", "23") else {}     # 눈으로도 재어도 앞 컷보다 선명하지 않아 점수 밖
        seam_case(f"syn_{code}_{nn}", B31, cut, ra, rb, "cont", {"bad": True, "codes": [code], **amb},
                  f"31컷 {nn}번 결과에 '{ac.SEAM_CODES[code]}'를 일부러 만든 것", ops=op, src=src)


# ── A 생성 결함 ───────────────────────────────────────────
# 정답 (사람이 장면을 보고 붙임): defects 목록, tag "clear" | "unsure"
GEN = json.load(open(os.path.join(ROOT, "lab", "aieval_gen_truth.json"), encoding="utf-8")) \
    if os.path.exists(os.path.join(ROOT, "lab", "aieval_gen_truth.json")) else {}


def gen_frames(nn):
    from nfc import io as nio
    p = clip[nn]
    dur = float(nio.probe(p)["duration"])
    fs = []
    for s in ac.gen_times(dur):
        r = subprocess.run([FF, "-v", "error", "-ss", f"{s:.3f}", "-i", p, "-frames:v", "1", "-f", "rawvideo",
                            "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
        fs.append((s, np.frombuffer(r, np.uint8).reshape(1080, 1920, 3).copy()))
    return fs


def gen_dense(nn):
    """0.2초마다 한 장 (의심되는 곳을 다시 볼 때 쓰는 촘촘한 장면)."""
    r = subprocess.run([FF, "-v", "error", "-i", clip[nn], "-vf", f"fps={1 / ac.CONFIRM_STEP:g}", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
    return [(round(i * ac.CONFIRM_STEP, 2), f.copy()) for i, f in enumerate(np.frombuffer(r, np.uint8).reshape(-1, 1080, 1920, 3))]


# 흉내 낸 결함: 처음 보는 장면과 촘촘한 장면에 같은 시각이면 같은 결함이 있게 시각으로 정한다. fs → (시각, 장면) → 장면
POP_AT = (700, 200, 460)
FACE_AT = (820, 190, 620)


def g_pop(fs):            # 가운데 잠깐, 다른 곳에 있던 인물이 갑자기 나타났다 사라짐
    ts = [t for t, _f in fs]
    lo, hi = (ts[2] + ts[3]) / 2, (ts[5] + ts[6]) / 2
    x0, y0, sd = POP_AT                                     # 인물 머리·어깨
    patch = fs[0][1][y0:y0 + sd, x0:x0 + sd].astype(np.float32)
    tx = 1920 - sd - 20
    yy, xx = np.mgrid[0:sd, 0:sd].astype(np.float32) / sd - 0.5
    m = np.clip((0.47 - np.sqrt(xx ** 2 + yy ** 2)) / 0.10, 0, 1)[..., None]     # 네모 조각이 아니라 부드러운 둘레

    def ap(t, f):
        if not lo <= t <= hi:
            return f
        f = f.copy()
        q = f[y0:y0 + sd, tx:tx + sd].astype(np.float32)
        f[y0:y0 + sd, tx:tx + sd] = (q * (1 - m) + patch * m).astype(np.uint8)
        return f
    return ap


def g_ghost(fs):          # 인물이 반투명하게 하나 더
    lo = (fs[1][0] + fs[2][0]) / 2

    def ap(t, f):
        if t < lo:
            return f
        g = cv2.warpAffine(f, np.float32([[1, 0, -420], [0, 1, 0]]), (1920, 1080), borderMode=cv2.BORDER_REFLECT)
        x0, y0, sd = ac.focus_box(f)
        m = np.zeros((1080, 1920), np.float32)
        m[y0:y0 + sd, max(0, x0 - 420):max(0, x0 - 420) + sd] = 0.38
        m = cv2.GaussianBlur(m, (0, 0), 25)[..., None]
        return (f * (1 - m) + g * m).astype(np.uint8)
    return ap


def g_collapse(fs):       # 끝 1초 동안 점점 녹아 무너짐
    lo, hi = fs[-3][0] - 0.1, fs[-1][0]
    yy, xx = np.mgrid[0:1080, 0:1920].astype(np.float32)
    rng = np.random.default_rng(3)
    n1, n2 = (cv2.GaussianBlur(rng.standard_normal((1080, 1920)).astype(np.float32), (0, 0), 18) for _ in range(2))

    def ap(t, f):
        if t < lo:
            return f
        a = 1000 * min(1.0, 0.15 + 0.85 * (t - lo) / (hi - lo))
        return cv2.GaussianBlur(cv2.remap(f, xx + n1 * a, yy + n2 * a, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT), (0, 0), 1.5)
    return ap


def g_face(fs):           # 가운데에서 얼굴이 녹아내림
    ts = [t for t, _f in fs]
    lo, hi = (ts[3] + ts[4]) / 2, (ts[5] + ts[6]) / 2
    yy, xx = np.mgrid[0:1080, 0:1920].astype(np.float32)

    def ap(t, f):
        if not lo <= t <= hi:
            return f
        x0, y0, sd = FACE_AT
        r = np.sqrt((xx - x0 - sd / 2) ** 2 + (yy - y0 - sd / 2) ** 2) / (sd / 2)
        fall = np.clip(1 - r, 0, 1) ** 1.5
        return cv2.remap(f, xx + 25 * fall * np.sin(yy / 13.0), yy - 60 * fall * (0.6 + 0.4 * np.sin(xx / 17.0)),
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return ap


GEN_SYN = [("pop", "08", g_pop), ("ghost", "05", g_ghost), ("collapse", "20", g_collapse), ("face", "14", g_face)]


def save_gen(cid, nn, truth, note, op=None):
    if ONLY and cid not in ONLY:
        return
    fs, ds = gen_frames(nn), gen_dense(nn)
    if op:
        ap = op(fs)
        fs, ds = [(t, ap(t, f)) for t, f in fs], [(t, ap(t, f)) for t, f in ds]
    save(cid, "gen", ac.gen_parts(fs)[:-1], truth, note)
    d = os.path.join(OUT, "cases", cid)
    dense = []
    for t, f in ds:
        b, _m, w, h = ac.img(f, ac.CONFIRM_EDGE)
        fn = f"d{int(round(t * 100)):05d}.jpg"
        with open(os.path.join(d, fn), "wb") as o:
            o.write(b)
        dense.append({"s": t, "img": fn, "w": w, "h": h})
    cases[-1]["dense"] = dense


def build_gen():
    for nn, t in sorted(GEN.items()):
        save_gen(f"gen_{nn}", nn, {k: v for k, v in t.items() if k != "why"},
                 f"31컷 {nn}번 클립 ({os.path.basename(clip[nn])[3:-9]})" + (f" — {t['why']}" if t.get("why") else ""))
    for code, nn, op in GEN_SYN:
        save_gen(f"gen_syn_{code}_{nn}", nn, {"defects": [code], "tag": "clear"},
                 f"31컷 {nn}번 클립에 '{ac.GEN_CODES[code]}'를 일부러 만든 것", op)


# ── ② 이어진 컷인지 ───────────────────────────────────────
def build_kind():
    truth = json.load(open(os.path.join(ROOT, "lab", "truth30.json"), encoding="utf-8"))
    for nn, k in sorted(truth.items()):
        a, b = clip[nn], clip[f"{int(nn) + 1:02d}"]
        na = n_orig(a)
        af = [(o, orig(a, na + o)) for o in ac.KIND_A]
        bf = [(o, orig(b, o)) for o in ac.KIND_B]
        kind = "cont" if k == "cont" else "shot"
        save(f"kind_{nn}", "kind", ac.kind_parts(af, bf)[:-1], {"kind": kind, "amb": nn == "13"},
             f"31컷 {nn}번 ({'이어진 화면' if kind == 'cont' else '다른 숏'}{', 애매한 곳' if nn == '13' else ''})")


if __name__ == "__main__":
    what = sys.argv[2].split(",") if len(sys.argv) > 2 else ["seam", "gen", "kind"]
    os.makedirs(OUT, exist_ok=True)
    tp = os.path.join(OUT, "truth.json")
    if os.path.exists(tp):
        old = json.load(open(tp, encoding="utf-8"))["cases"]
        cases.extend(c for c in old if c["group"] not in what or (ONLY and c["id"] not in ONLY))
    if "seam" in what:
        build_seam()
    if "gen" in what:
        build_gen()
    if "kind" in what:
        build_kind()
    order = {"seam": 0, "gen": 1, "kind": 2}
    cases.sort(key=lambda c: (order[c["group"]], c["id"]))
    with open(tp, "w", encoding="utf-8") as f:
        json.dump({"ver": 1, "name": "NO FRAME CAT AI 검사 시험 묶음", "cases": cases}, f, ensure_ascii=False, indent=1)
    print("사례", len(cases))

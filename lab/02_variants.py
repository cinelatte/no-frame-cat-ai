"""1단계 시험: 한 후보 지점에 대해 처리 단계별 결과 영상을 만들고, 이음매가 얼마나 튀는지 잰다."""
import sys, json, subprocess, numpy as np, cv2
sys.path.insert(0, ".")
from nfc.io import read_frames, Writer, probe
from nfc import seam
from nfc.flowutil import flow, gray_norm

A_PATH, B_PATH, I, J, OUT = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
BEFORE, AFTER = 60, 75          # 이음매 앞 2초, 뒤 2.5초
ia, ib = probe(A_PATH), probe(B_PATH)
W, H, FPS, LAST = ia["w"], ia["h"], ia["fps"], ia["n"] - 1
a0 = I - BEFORE + 1
A = read_frames(A_PATH, a0, LAST - a0 + 1)
B = read_frames(B_PATH, 0, J + AFTER + 2)
get_a = lambda n: A[n - a0]
get_b = lambda n: B[n]

def jump(frames, s):
    """s-1 -> s 사이(이음매)의 움직임 끊김: 이음매를 건너는 흐름과 앞뒤 흐름의 차이."""
    g = [gray_norm(cv2.resize(f, (320, 180), interpolation=cv2.INTER_AREA)) for f in frames]
    v = []
    for t in range(1, len(g) - 1):
        f1, f2 = flow(g[t - 1], g[t]), flow(g[t], g[t + 1])
        v.append(float(np.mean(np.hypot(*(f2 - f1).transpose(2, 0, 1)))))
    v = np.array(v)                      # v[t-1] : t 번 프레임 앞뒤의 움직임 변화
    base = float(np.median(np.r_[v[:s - 3], v[s + 3:]]))
    return float(max(v[s - 2], v[s - 1])), base

variants = {
    "1_cut_only":       dict(do_color=False, do_align=False, do_morph=False),
    "2_color":          dict(do_color=True,  do_align=False, do_morph=False),
    "3_color_align":    dict(do_color=True,  do_align=True,  do_morph=False),
    "4_color_align_morph": dict(do_color=True, do_align=True, do_morph=True),
}
report = {}
# 0: 그냥 붙임 (A 전체 + B 전체)
plain = [get_a(n) for n in range(LAST - BEFORE + 1, LAST + 1)] + [get_b(n) for n in range(0, AFTER)]
report["0_plain"] = dict(zip(("seam_jump", "baseline"), jump(plain, BEFORE)))
results = {"0_plain": plain}
for name, opt in variants.items():
    head, tail, info = seam.render(get_a, get_b, I, J, LAST, AFTER, **opt)
    frames = [head.get(n, get_a(n)) for n in range(a0, I + 1)] + tail
    results[name] = frames
    info.update(dict(zip(("seam_jump", "baseline"), jump(frames, BEFORE))))
    report[name] = info
print(json.dumps(report, indent=1))
json.dump(report, open(f"{OUT}_report.json", "w"), indent=1)
for name, frames in results.items():
    w = Writer(f"{OUT}_{name}.mp4", W, H, FPS)
    for f in frames: w.write(f)
    w.close()
# 이음매 앞뒤 프레임을 한 장으로 (검수용)
rows = []
for name, frames in results.items():
    idx = range(BEFORE - 3, BEFORE + 5)
    rows.append(np.hstack([cv2.resize(frames[t], (384, 216), interpolation=cv2.INTER_AREA) for t in idx]))
cv2.imwrite(f"{OUT}_sheet.jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])

"""결과 영상 검수: 프레임 수, 소리 길이, 이음매 끊김, 색 이어짐, 가장자리 빈 곳."""
import sys, json, subprocess, numpy as np
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc.io import read_frames, probe
from nfc.flowutil import flow, gray_norm
from nfc.color import gain_between
out, seams = sys.argv[1], [int(x) for x in sys.argv[2].split(",")]
i = probe(out)
a = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration", "-of", "json", out], capture_output=True, text=True).stdout)["streams"]
print(f"프레임 {i['n']}, 영상 {i['n']/float(i['fps']):.3f}s, 소리 {float(a[0]['duration']) if a else None}s, 비트레이트 {i['vbitrate']}")
F = read_frames(out, 0, i["n"], (320, 180))
g = [gray_norm(f) for f in F]
fl = [flow(g[t], g[t + 1]) for t in range(len(g) - 1)]
v = np.array([np.mean(np.hypot(*(fl[t] - fl[t - 1]).transpose(2, 0, 1))) for t in range(1, len(fl))])
print(f"움직임 변화: 평소 {np.median(v):.2f}, 전체 최대 {v.max():.2f} (프레임 {int(v.argmax()) + 1})")
for s in seams:
    w = v[s - 6:s + 5]
    lv = []
    for t in range(s - 4, s + 6):
        lv.append(gain_between(F[t - 1], F[t])[0])
    step = max(abs(np.log(x)).max() for x in lv)
    print(f"  이음매 프레임 {s}: 주변 움직임 변화 최대 {w.max():.2f}, 프레임 간 색 변화 최대 {step*100:.1f}%")
G = read_frames(out, 0, i["n"], (480, 270))
edge = [min(f[:2].mean(), f[-2:].mean(), f[:, :2].mean(), f[:, -2:].mean()) for f in G]
print("가장자리 밝기 최소", round(float(min(edge)), 1), "(0에 가까우면 빈 띠)")

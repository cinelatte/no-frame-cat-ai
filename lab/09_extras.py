"""마지막 프레임·끝부분 영상 저장 검수."""
import sys, os, subprocess, numpy as np, cv2
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc.extras import save_last_frame, save_tail
from nfc.io import read_frames, probe
src = sys.argv[1]
png = save_last_frame(src); png2 = save_last_frame(src)
print("저장:", os.path.basename(png), "/ 두 번째:", os.path.basename(png2))
img = cv2.imdecode(np.fromfile(png, np.uint8), cv2.IMREAD_COLOR)
n = probe(src)["n"]
ref = read_frames(src, n - 1, 1)[0]; prev = read_frames(src, n - 2, 1)[0]
print(f"PNG {img.shape[1]}x{img.shape[0]}, 마지막({n-1}번) 프레임과 차이 {np.abs(img.astype(int)-ref).mean():.3f}, 그 앞 프레임과 차이 {np.abs(img.astype(int)-prev).mean():.2f}")
tail = save_tail(src); tail2 = save_tail(src)
ti = probe(tail)
ad = subprocess.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=duration","-of","csv=p=0",tail],capture_output=True,text=True).stdout.strip()
print("저장:", os.path.basename(tail), "/ 두 번째:", os.path.basename(tail2))
print(f"tail: {ti['w']}x{ti['h']} {ti['fps']}fps 프레임 {ti['n']} 소리 {ad}s 비트레이트 {ti['vbitrate']}")
T = read_frames(tail, 0, ti["n"], (480, 270)); S = read_frames(src, n - ti["n"], ti["n"], (480, 270))
d = [np.abs(T[k].astype(int) - S[k]).mean() for k in range(ti["n"])]
d1 = np.abs(T[0].astype(int) - read_frames(src, n - ti["n"] - 1, 1, (480, 270))[0]).mean()
print(f"tail 각 프레임과 원본 마지막 {ti['n']}장 차이: 최대 {max(d):.2f} (한 칸 어긋났을 때 {d1:.2f})")

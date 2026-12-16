"""변형본 만들기: 컷 31개를 화질 조건만 바꿔 다시 만든다 (내용·순서·소리는 그대로).
python3 lab/58_make_variants.py [원본 폴더] [변형 폴더]  → 변형 폴더/<이름>/ 에 같은 파일 이름으로"""
import os, sys, subprocess, time
SRC = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/nfc_set/clips"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/home/claude/nfc_var"
V = {  # 이름: (영상 필터, crf)
    "bright": ("eq=brightness=0.07", 18),          # 밝게 (약 +18단계)
    "dark": ("eq=brightness=-0.07", 18),           # 어둡게
    "lowcon": ("eq=contrast=0.75", 18),            # 대비 낮춤
    "noise": ("noise=alls=10:allf=t+u", 18),       # 노이즈·그레인
    "720p": ("scale=1280:720:flags=lanczos", 18),
    "comp": (None, 36),                            # 강한 압축
    "reenc": (None, 18),                           # 대조군: 다시 압축만 (화질 조건 그대로)
    "letterbox": ("scale=1920:800:flags=lanczos,pad=1920:1080:0:140:black", 18),
    "fps25": ("fps=25", 18),
    "fps60": ("fps=60", 18),
}
only = sys.argv[3:] or list(V)
for name in only:
    vf, crf = V[name]; d = os.path.join(OUT, name); os.makedirs(d, exist_ok=True); t = time.time()
    for f in sorted(os.listdir(SRC)):
        o = os.path.join(d, f)
        if os.path.exists(o):
            continue
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", os.path.realpath(os.path.join(SRC, f))]
        if vf:
            cmd += ["-vf", vf]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "copy", o + ".part.mp4"]
        subprocess.run(cmd, check=True); os.replace(o + ".part.mp4", o)
    print(name, f"{time.time() - t:.0f}초", flush=True)

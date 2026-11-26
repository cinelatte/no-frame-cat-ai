"""색감 맞춤 검수: 정답을 아는 4개 연결에서 색이 얼마나 정답에 가깝고, 이어 갈수록 오차가 쌓이는지."""
import sys, time, numpy as np
sys.path.insert(0, "app")
from nfc.engine import Job
from nfc.io import FrameSource, probe
from nfc.grade import delta_e, matched
T = "/home/claude/work/t2/"; U = "/mnt/user-data/uploads/"
paths = [T + "1번 영상.mp4", T + "2번 영상.mp4", T + "3번 영상.mp4", T + "4번 영상.mp4"]
job = Job(paths); seams = job.analyze()
ch = [s[0] for s in seams]
print("고른 지점", [(c["a"], c["b"]) for c in ch])
t = time.time()
out, info = job.render(ch, method="opencv", out_path="/home/claude/work/color/chain4.mp4")
print("저장 %.1fs" % (time.time() - t))
for k, i in enumerate(info):
    print(f"이음매 {k+1} 색감 맞춤:", i.get("grade"))
plans, proc = job._plans(ch, None, "opencv")
O = FrameSource(out)
s1 = ch[0]["a"] + 1                                   # 결과에서 2번 영상이 시작하는 위치
seg2 = (ch[0]["b"] + 1, ch[1]["a"]); s2 = s1 + seg2[1] - seg2[0] + 1
seg3 = (ch[1]["b"] + 1, ch[2]["a"]); s3 = s2 + seg3[1] - seg3[0] + 1
R1, R2 = FrameSource(U + "0ef57f38-scene1_1080.mp4"), FrameSource(U + "d595d05e-scene2_1080.mp4")
def de(o, ref):
    bv, av, _ = matched(ref, o); return delta_e(bv, av)
# 2번 영상 구간: 정답 = scene1 원본 (2번 영상 j 번 = scene1 180+j)
r = [de(O.get(s1 + i), R1.get(180 + seg2[0] + i)) for i in range(0, seg2[1] - seg2[0] + 1, 12)]
print(f"2번 영상 구간 (정답=원본 scene1): ΔE 평균 {np.mean(r):.2f}, 최대 {np.max(r):.2f}")
# 4번 영상 구간: 기대 모습 = 3번 영상(= scene2) 에 이음매 2 의 색감 맞춤을 적용한 것 (4번 영상 j = scene2 170+j)
n4 = probe(paths[3])["n"]
r = []
for i in range(0, n4 - 1 - ch[2]["b"], 12):
    j = ch[2]["b"] + 1 + i
    expect = plans[1].grade.apply(R2.get(170 + j), 999)
    r.append(de(O.get(s3 + i), expect))
print(f"4번 영상 구간 (기대=3번 영상의 색감, 두 번 이어진 보정): ΔE 평균 {np.mean(r):.2f}, 최대 {np.max(r):.2f}")
# 비교: 보정 없이 붙였을 때 4번 영상 구간의 차이
r0 = []
for i in range(0, n4 - 1 - ch[2]["b"], 12):
    j = ch[2]["b"] + 1 + i
    r0.append(de(FrameSource(paths[3]).get(j), plans[1].grade.apply(R2.get(170 + j), 999)))
print(f"   (보정 안 했다면: ΔE 평균 {np.mean(r0):.2f})")

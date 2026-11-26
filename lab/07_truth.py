"""정답을 아는 시험: 후보가 정답(같은 순간) 짝을 찾는지 확인."""
import sys
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc.engine import Job
U = "/mnt/user-data/uploads/"
job = Job(["1번 영상.mp4", "2번 영상.mp4", "3번 영상.mp4", "4번 영상.mp4"])
seams = job.analyze()
truth = [lambda a: a - 180, None, lambda a: a - 170]
for k, cands in enumerate(seams):
    row = []
    for c in cands:
        ok = "" if truth[k] is None else ("O" if c["b"] == truth[k](c["a"]) else f"X({truth[k](c['a'])})")
        row.append(f"{c['a']}/{c['b']} {c['score']} {c['grade']} {ok}")
    print(f"이음매 {k+1}:", " | ".join(row))
real = Job([U + "0ef57f38-scene1_1080.mp4", U + "d595d05e-scene2_1080.mp4"]).analyze()[0]
print("실제 쌍:", " | ".join(f"{c['a']}/{c['b']} {c['score']} {c['grade']}" for c in real))

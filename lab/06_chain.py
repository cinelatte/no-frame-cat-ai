"""2단계 시험: 영상 여러 개를 이어 붙인다. 후보는 이음매마다 1순위를 고른다."""
import sys, time, json
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc import morph
from nfc.engine import Job
paths = sys.argv[1:]
t = time.time()
job = Job(paths)
seams = job.analyze()
print("analyze %.1fs" % (time.time() - t))
for k, cands in enumerate(seams):
    print(f"이음매 {k+1}:", [(c["a"], c["b"], c["score"], c["grade"], c["cut_a_sec"], c["cut_b_sec"]) + (("끝까지",) if c.get("keeps_first_clip") else ()) for c in cands])
t = time.time()
out, info = job.render([c[0] for c in seams], method="opencv",
                       progress=lambda s, f: None)
print("render %.1fs" % (time.time() - t), out)
print(json.dumps(info, ensure_ascii=False))

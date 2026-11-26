"""2단계 결과물: 실제 두 씬을 RIFE 보간으로 이어 붙이고, 마지막 프레임·끝부분을 저장한다."""
import sys, time, json
sys.path.insert(0, "/home/claude/no-frame-cat/app")
from nfc import morph
from nfc.engine import Job
from nfc.extras import save_last_frame, save_tail
R = sys.argv[3]
morph.set_rife(f"{R}/rife-ncnn-vulkan", f"{R}/rife-v4.6", gpu="0", env={"VK_ICD_FILENAMES": "/usr/share/vulkan/icd.d/lvp_icd.json"})
job = Job(sys.argv[1:3]); c = job.analyze()[0]
print("후보:", [(x["a"], x["b"], x["score"], x["grade"], x["cut_a_sec"], x["cut_b_sec"]) for x in c])
t = time.time(); out, info = job.render([c[0]])
print("저장:", out, "%.1fs" % (time.time() - t)); print(json.dumps(info, ensure_ascii=False))
print(save_last_frame(sys.argv[1]), save_tail(sys.argv[1]))

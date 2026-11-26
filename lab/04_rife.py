"""1단계 RIFE 시험: 보간을 RIFE 로 바꿔 후보 1, 후보 6 을 다시 만든다."""
import sys, json, os
sys.path.insert(0, ".")
from nfc import morph
from nfc.join import join_two
A, B, OUT, EXE, MODEL = sys.argv[1:6]
morph.set_rife(EXE, MODEL, gpu="0", env={"VK_ICD_FILENAMES": "/usr/share/vulkan/icd.d/lvp_icd.json"})
assert morph.rife_ready()
ex = dict(before=60, after=75)
r = {}
r["c1"] = join_two(A, B, 284, 0, f"{OUT}/비교5_후보1_RIFE보간.mp4", **ex)
r["c6"] = join_two(A, B, 299, 18, f"{OUT}/비교6_후보6_RIFE보간.mp4", **ex)
print(json.dumps(r, ensure_ascii=False))

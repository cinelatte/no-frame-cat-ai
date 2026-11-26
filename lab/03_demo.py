"""1단계 시험 결과물 만들기: 비교용 짧은 영상과 전체 결과 영상."""
import sys, json
sys.path.insert(0, ".")
from nfc.join import join_two
A, B, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
ex = dict(before=60, after=75)
r = {}
join_two(A, B, 0, 0, f"{OUT}/비교1_그냥붙임.mp4", plain=True, **ex)
r["2"] = join_two(A, B, 284, 0, f"{OUT}/비교2_후보1_자르기만.mp4", do_color=False, do_align=False, do_morph=False, **ex)
r["3"] = join_two(A, B, 284, 0, f"{OUT}/비교3_후보1_색+위치+보간.mp4", **ex)
r["4"] = join_two(A, B, 299, 18, f"{OUT}/비교4_후보6_앞영상끝까지.mp4", **ex)
r["full"] = join_two(A, B, 284, 0, f"{OUT}/전체결과_후보1.mp4")
print(json.dumps(r, ensure_ascii=False, indent=1))

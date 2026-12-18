"""편집기 컷 연결 처리 흐름 시험 (창 없이 Api만):
불러오기 → 자동 분석·적용 → 알림 → 처리 구간·색감 화면 만들기 → 재생 목록에 들어감 → 방법 바꾸기 → 되돌리기.

python3 lab/41_seam_api.py A.mp4 B.mp4
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcore import resolve  # noqa: E402
from nfcedit import prep  # noqa: E402

events = []
api = Api(tempfile.mkdtemp(prefix="nfcseam_"), notify=events.append)
work = tempfile.mkdtemp(prefix="nfcsrc_")
paths = []
for i, p in enumerate(sys.argv[1:3]):
    q = os.path.join(work, f"cut{i + 1}.mp4")
    shutil.copy(p, q)
    paths.append(q)


def wait(cond, sec, what):
    t = time.time()
    while time.time() - t < sec:
        if cond():
            print(f"  {what}: {time.time() - t:.1f}초")
            return True
        time.sleep(0.5)
    raise SystemExit(f"시간 초과: {what}")


r = api.import_media(paths)
assert r["ok"], r
tl = api._ed.timeline
v = tl.tracks[0].clips
print("불러옴:", [(c.start, c.dur) for c in v])
wait(lambda: any(e.get("type") == "toast" for e in events), 600, "자동 적용 알림")
print("알림:", [e["text"] for e in events if e.get("type") == "toast"])
tl = api._ed.timeline
s = next(x for x in tl.seams if x.kind == "nfc")
F = tl.frame
print("컷 연결:", s.p["method"], "앞", s.pre // F, "뒤", s.post // F, "자르기", (s.p["orig"][1] - s.p["a_end"]) // F,
      (s.p["b_start"] - s.p["orig"][2]) // F, "속도", s.p.get("ramp"))
print("되돌리기 이름:", api._ed.history.undo_label)
badges = api._view()["seam_badges"]
print("표시:", badges)


def covered():
    p = api._ed.project
    sigs = {m.id: m.sig for m in p.media}
    segs = resolve.video_segments(p.timeline, sigs, cached=lambda k: os.path.exists(prep.render_path(api._cache, k)))
    return [g.kind for g in segs]


need = (1 if s.pre or s.post else 0) + (1 if any(x.kind == "grade" for x in tl.find(s.right)[1].fx) else 0)
print("만들 화면 수:", need)
wait(lambda: covered().count("cache") >= need, 900, "처리 구간·색감 화면 준비")
print("재생 조각:", covered())
d = api.seam_detail(s.left, s.right)["seam"]
print("방법 순위:", [(m["key"], m["why"][:40]) for m in d["methods"]])
# 방법 바꾸기: 디졸브
ev0 = len(events)
r = api.seam_choose(s.left, s.right, "dissolve")
assert r["ok"], r
wait(lambda: any(e.get("type") == "toast" for e in events[ev0:]), 300, "디졸브로 바꿈")
s2 = next(x for x in api._ed.timeline.seams if x.kind == "nfc")
print("바뀐 방법:", s2.p["method"], s2.info.get("blend"))
# 그냥 붙이기 → 원래 자리
r = api.seam_choose(s.left, s.right, "plain")
c = api._ed.timeline.tracks[0].clips
assert (c[0].dur, c[1].src_in) == (s.p["orig"][1] - s.p["orig"][0], s.p["orig"][2]), "원래 자리가 아님"
print("그냥 붙이기: 원래 자리로 돌아옴")
api.undo()
api.undo()
s3 = next(x for x in api._ed.timeline.seams if x.kind == "nfc")
print("두 번 되돌린 뒤:", s3.p["method"])
api._close()
print("성공")

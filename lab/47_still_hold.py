"""머무는 동작 시험: 실제 영상 두 개(끝·시작이 자세만 유지하는 하드컷 자리)에서 정지인지 묻는 질문이 뜨는지,
줄이기·그대로 두기와 답 기록이 맞는지 본다.   python3 lab/47_still_hold.py A.mp4 B.mp4"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcore.time import TPS  # noqa: E402

F = TPS // 24
events = []
api = Api(tempfile.mkdtemp(prefix="nfchold_"), notify=events.append)
work = tempfile.mkdtemp(prefix="nfcsrc_")
paths = []
for i, p in enumerate(sys.argv[1:3]):
    q = os.path.join(work, f"cut{i + 1}.mp4")
    shutil.copy(p, q)
    paths.append(q)
t0 = time.time()


def wait(cond, sec, what):
    t = time.time()
    while time.time() - t < sec:
        if cond():
            print(f"  {what}: {time.time() - t0:.1f}초")
            return
        time.sleep(0.2)
    raise SystemExit(f"시간 초과: {what}")


api.import_media(paths)
wait(lambda: any(e.get("type") == "toast" for e in events), 900, "자동 적용")
s = next(x for x in api._ed.timeline.seams if x.kind == "nfc")
print("  방법:", s.p["method"])
wait(lambda: any(e.get("type") == "seam_still" for e in events), 120, "정지 알림")
time.sleep(1)
st = [e for e in events if e.get("type") == "seam_still"]
for e in st:
    print(f"  알림 {e['side']}: {e['mode']} · {e['level']} · {e['sec']}초 · 줄일 {e['cut']}초 · 소리 {e['sound']}")
tl = api._ed.timeline
a = tl.find(s.left)[1]
end0 = (a.src_in + a.dur) // F
n = len(events)
r = api.seam_still(s.left, s.right, "a", "cut")
wait(lambda: any(e.get("type") == "toast" and "정지" in e.get("text", "") for e in events[n:]), 120, "앞 끝 줄임")
a = api._ed.timeline.find(s.left)[1]
print("  앞 영상 끝:", end0, "→", (a.src_in + a.dur) // F, "프레임")
if any(e["side"] == "b" for e in st):
    print("  뒤 시작 그대로 두기:", api.seam_still(s.left, s.right, "b", "keep")["ok"])
rows = [json.loads(x) for x in open(os.path.join(api._data, "labels", "still.jsonl"), encoding="utf-8")]
print("  답 기록:", [(x["side"], x["level"], x["frames"], x["answer"]) for x in rows])
api._close()

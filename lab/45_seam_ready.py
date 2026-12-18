"""1단계 시험: 컷 연결 처리가 타임라인에 들어가는 순간 재생에 필요한 파일이 이미 다 있는지
(덜 된 화면이 재생되는 때가 한 번도 없는지) 계속 지켜본다. 방법을 바꿀 때도 같은지 본다.

python3 lab/45_seam_ready.py A.mp4 B.mp4
"""
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcedit import prep  # noqa: E402
from nfcore import resolve  # noqa: E402

events = []
api = Api(tempfile.mkdtemp(prefix="nfcready_"), notify=events.append)
work = tempfile.mkdtemp(prefix="nfcsrc_")
paths = []
for i, p in enumerate(sys.argv[1:3]):
    q = os.path.join(work, f"cut{i + 1}.mp4")
    shutil.copy(p, q)
    paths.append(q)


def missing():
    """지금 타임라인을 틀 때 컷 연결 자리에 필요한데 없는 파일 이름들."""
    p = api._ed.project
    tl, by = p.timeline, p.media_by_id()
    sigs = {m.id: m.sig for m in p.media}
    pos = {c.id: c for _, c in tl.clips()}
    out = []
    for s in tl.seams:
        if s.kind != "nfc":
            continue
        a, b = pos.get(s.left), pos.get(s.right)
        if not resolve.nfc_live(s, a, b):
            continue
        if s.pre or s.post:
            k = resolve.seam_key(s, a, b, sigs, (tl.fps, tl.size))
            if not os.path.exists(prep.render_path(api._cache, k)):
                out.append("처리 구간")
        for c in (a, b):
            k = resolve.fx_key(sigs[c.media], c.fx)
            if k and not os.path.exists(prep.render_path(api._cache, k)):
                out.append("색감 화면")
            m = by[c.media]
            if prep.needs_conform(m) and not os.path.exists(prep.proxy_path(api._cache, m)):
                out.append("24fps 사본")
    return out


seen_bad, stop = [], threading.Event()


def watch():
    while not stop.is_set():
        with api._lock:
            m = missing()
            meth = [s.p.get("method") for s in api._ed.timeline.seams if s.kind == "nfc"]
        if m:
            seen_bad.append((round(time.time() - t0, 1), meth, m))
        time.sleep(0.1)


t0 = time.time()
threading.Thread(target=watch, daemon=True).start()
api.import_media(paths)


def wait(cond, sec, what):
    t = time.time()
    while time.time() - t < sec:
        if cond():
            print(f"  {what}: {time.time() - t0:.1f}초")
            return
        time.sleep(0.3)
    raise SystemExit(f"시간 초과: {what}")


wait(lambda: any(e.get("type") == "toast" for e in events), 900, "자동 적용 (처리 화면 준비 뒤)")
tl = api._ed.timeline
s = next(x for x in tl.seams if x.kind == "nfc")
print("  자동으로 고른 방법:", s.p["method"], "· 적용 순간 없는 파일:", missing() or "없음")
d = api.seam_detail(s.left, s.right)["seam"]
other = next(m for m in d["methods"] if m["vi"] != s.p.get("vi") and m["key"] in ("morph", "dissolve", "cut"))
n0 = len(events)
r = api.seam_choose(s.left, s.right, other["key"], other["pick"], None, other["vi"])
before = next(x for x in api._ed.timeline.seams if x.kind == "nfc").p["method"]
print(f"  '{other['label']}'로 바꾸기 누름 → 바로 뒤 타임라인 방법: {before} (바꾸기 전 그대로여야 함), 응답 {r}")
wait(lambda: any(e.get("type") == "toast" for e in events[n0:]), 900, "바꾼 방법 적용 (처리 화면 준비 뒤)")
s2 = next(x for x in api._ed.timeline.seams if x.kind == "nfc")
print("  바뀐 방법:", s2.p["method"], "· 적용 순간 없는 파일:", missing() or "없음")
time.sleep(1.0)
stop.set()
api._close()
log = open(os.path.join(api._data, "editor.log"), encoding="utf-8").read().splitlines()
for line in log:
    if "컷 연결" in line and ("준비 끝" in line or "적용 " in line or "완성" in line):
        print("  기록:", line.split(" INFO ")[-1][:150])
print("덜 된 화면이 타임라인에 들어가 있던 순간:", seen_bad[:5] or "한 번도 없음")
if seen_bad:
    raise SystemExit("실패")
print("성공")

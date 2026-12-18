"""정지 구간 줄이기 시험: 하드컷 자리에서 앞 영상 끝·뒤 영상 시작의 정지 화면을 찾아 알리고(묻고),
줄이기·되돌리기·그대로 두기가 맞게 되는지, 그동안 덜 된 화면이 타임라인에 들어간 순간이 없는지 본다.

python3 lab/46_still_cut.py A.mp4 B.mp4   (A: 끝에 정지, B: 다른 숏이고 시작에 정지)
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
from nfcore.time import TPS  # noqa: E402

F = TPS // 24
events = []
api = Api(tempfile.mkdtemp(prefix="nfcstill_"), notify=events.append)
work = tempfile.mkdtemp(prefix="nfcsrc_")
paths = []
for i, p in enumerate(sys.argv[1:3]):
    q = os.path.join(work, f"cut{i + 1}.mp4")
    shutil.copy(p, q)
    paths.append(q)


def missing():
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
        for c in (a, b):
            k = resolve.fx_key(sigs[c.media], c.fx)
            if k and not os.path.exists(prep.render_path(api._cache, k)):
                out.append("색감 화면")
    return out


bad, stop = [], threading.Event()


def watch():
    while not stop.is_set():
        with api._lock:
            m = missing()
        if m:
            bad.append((round(time.time() - t0, 1), m))
        time.sleep(0.1)


def wait(cond, sec, what):
    t = time.time()
    while time.time() - t < sec:
        if cond():
            print(f"  {what}: {time.time() - t0:.1f}초")
            return
        time.sleep(0.2)
    raise SystemExit(f"시간 초과: {what}")


def seam():
    return next(x for x in api._ed.timeline.seams if x.kind == "nfc")


def edges():
    tl = api._ed.timeline
    s = seam()
    a, b = tl.find(s.left)[1], tl.find(s.right)[1]
    au = [c for t in tl.tracks if t.kind == "audio" for c in t.clips]
    return {"a_end": (a.src_in + a.dur) // F, "b_in": b.src_in // F, "end": tl.end // F,
            "audio": [(c.src_in // F, c.dur // F) for c in au],
            "grade_b": next((x.p.get("b") for x in b.fx if x.id == "seamgrade"), None)}


fail = []


def check(ok, what):
    print(("  ✓ " if ok else "  ✗ ") + what)
    if not ok:
        fail.append(what)


t0 = time.time()
threading.Thread(target=watch, daemon=True).start()
api.import_media(paths)
wait(lambda: any(e.get("type") == "toast" for e in events), 900, "자동 적용")
s = seam()
print("  자동으로 고른 방법:", s.p["method"])
check(s.p["method"] == "hardcut", "서로 다른 숏이라 하드컷으로 이음")
wait(lambda: sum(e.get("type") == "seam_still" for e in events) >= 2, 120, "정지 구간 알림 두 개")
st = {e["side"]: e for e in events if e.get("type") == "seam_still"}
for k, e in st.items():
    print(f"  알림 {k}: {e['mode']} · 정지 {e['sec']}초 · 줄일 {e['cut']}초 · 소리 {e['sound']}")
check(st["a"]["mode"] == "hint" and st["b"]["mode"] == "ask", "앞 끝은 제안, 뒤 시작은 질문")
check(abs(st["a"]["sec"] - 1.0) <= 0.1, "앞 끝 정지 약 1초를 찾음")
check(abs(st["b"]["sec"] - 0.6) <= 0.1, "뒤 시작 정지 약 0.6초를 찾음")
e0 = edges()
print("  줄이기 전:", e0)

n = len(events)
r = api.seam_still(s.left, s.right, "a", "cut")
check(r["ok"], f"앞 끝 줄이기 요청 {r.get('error', '')}")
wait(lambda: any(e.get("type") == "toast" and "정지" in e.get("text", "") for e in events[n:]), 120, "앞 끝 줄임 적용")
e1 = edges()
print("  앞 끝 줄인 뒤:", e1)
cut_a = round(st["a"]["cut"] * 24)
check(e0["a_end"] - e1["a_end"] == cut_a and e0["end"] - e1["end"] == cut_a, f"앞 끝 {cut_a}프레임 줄고 전체도 그만큼 당겨짐")
check(e1["audio"][0][1] == e0["audio"][0][1] - cut_a, "연결된 소리도 함께 줄어듦")

n = len(events)
r = api.seam_still(s.left, s.right, "b", "cut")
check(r["ok"], f"뒤 시작 줄이기 요청 {r.get('error', '')} pending={r.get('pending')}")
before = edges()
check(before["b_in"] == e1["b_in"], "색감 화면을 만드는 동안은 바꾸기 전 모습 그대로")
wait(lambda: any(e.get("type") == "toast" and "정지" in e.get("text", "") for e in events[n:]), 600, "뒤 시작 줄임 적용 (색감 화면 준비 뒤)")
e2 = edges()
print("  뒤 시작 줄인 뒤:", e2)
cut_b = round(st["b"]["cut"] * 24)
check(e2["b_in"] - e1["b_in"] == cut_b and e1["end"] - e2["end"] == cut_b, f"뒤 시작 {cut_b}프레임 줄고 전체도 당겨짐")
check(e2["grade_b"] == (e1["grade_b"] or 0) + cut_b, "색감 맞춤이 보이는 첫 프레임부터 시작")

d = api.seam_detail(s.left, s.right)["seam"]
check(set((d.get("still") or {}).get("done", {})) == {"a", "b"}, "컷 연결 패널에 줄인 것이 보임")
n = len(events)
r = api.seam_still(s.left, s.right, "a", "undo")
wait(lambda: any(e.get("type") == "toast" and "되돌" in e.get("text", "") for e in events[n:]), 120, "앞 끝 되돌리기")
e3 = edges()
check(e3["a_end"] == e0["a_end"] and e3["b_in"] == e2["b_in"], "앞 끝만 원래대로")
api.undo()
e4 = edges()
check(e4["a_end"] == e2["a_end"], "Ctrl+Z 한 번이면 되돌리기 전으로")
r = api.seam_still(s.left, s.right, "b", "keep")
check(r["ok"], "그대로 두기 답 저장")
time.sleep(0.5)
stop.set()
api._close()
print("덜 된 화면이 타임라인에 들어가 있던 순간:", bad[:5] or "한 번도 없음")
if bad:
    fail.append("덜 된 화면")
print("실패: " + ", ".join(fail) if fail else "성공")

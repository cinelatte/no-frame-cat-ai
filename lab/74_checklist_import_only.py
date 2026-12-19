"""시험 (중간본 31): 컷 체크리스트는 사용자가 영상을 불러올 때만.
불러오면서 생긴 이음새만 판단·표시하고 한 번 띄우라고 알린다. 클립을 지우거나 옮겨 생긴 이음새는 판단도 표시도 하지 않는다.
저장한 프로젝트를 열면 띄우지 않는다. 실행: python lab/74_checklist_import_only.py (파일: 컷모음 scene4·5·6·1)"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ["NFC_SEAM_AUTO"] = "1"
from nfcedit.api import Api  # noqa: E402

D = "/mnt/user-data/uploads/컷모음"
F = {k: os.path.join(D, f"scene{k}_1080.mp4") for k in (1, 4, 5, 6)}
ev = []
api = Api(tempfile.mkdtemp(prefix="nfc74_"), notify=lambda e: ev.append(e), dialogs=None)
ok = fail = 0


def check(name, cond, info=""):
    global ok, fail
    print(("  ok  " if cond else "  XX  ") + name + (f" — {info}" if info and not cond else ""))
    ok, fail = ok + bool(cond), fail + (not cond)


def st():
    p = api._ed.project
    tl, by = p.timeline, p.media_by_id()
    S = api._seams
    return S, tl, by, S.pending(tl, by), S.badges(tl, by)


def wait_table(sec=150):
    t0 = time.time()
    while time.time() - t0 < sec:
        if any(e.get("type") == "seam_table" for e in ev):
            return True
        time.sleep(0.5)
    return False


def idle(sec=60):
    t0 = time.time()
    while time.time() - t0 < sec:
        if not [j for j in api._q.pending() if j.kind in ("seamkind", "seamstill")]:
            return True
        time.sleep(0.3)
    return False


S, *_ = st()
if not S.ok:
    print("컷 연결 엔진이 없어 건너뜀"); sys.exit(0)
api.import_media([F[4], F[5], F[6]])
S, tl, by, pend, bad = st()
check("불러오면 이음새 2곳이 컷 체크리스트에", len(pend) == 2 and len(S.watch) == 2, str(len(pend)))
check("불러온 뒤 판단이 끝나면 체크리스트를 띄우라고 한 번 알림", wait_table(), str([e.get("type") for e in ev][-10:]))
idle()
n_tbl = sum(e.get("type") == "seam_table" for e in ev)
mid = tl.tracks[0].clips[1] if tl.tracks[0].clips else None
base = next(t for t in tl.tracks if t.clips)
mid = base.clips[1]
kinds_before = len(S.kinds)
ev.clear()
api.do("ripple_delete_clips", {"clip_ids": [mid.id]})          # 가운데 클립 지우기 → 새 이음새 (scene4 → scene6)
time.sleep(3)
idle()
S, tl, by, pend, bad = st()
b = next(t for t in tl.tracks if t.clips)
pair = (b.clips[0].id, b.clips[1].id)
check("편집으로 생긴 이음새는 체크리스트에 없음", pair not in {(a.id, c.id) for a, c in pend} and not pend, str(len(pend)))
check("편집으로 생긴 이음새는 타임라인 표시 없음", not any((d["left"], d["right"]) == pair for d in bad))
check("편집으로 생긴 이음새는 판단하지 않음", len(S.kinds) == kinds_before)
check("편집 뒤 체크리스트를 띄우라고 하지 않음", not any(e.get("type") == "seam_table" for e in ev))
v = S.pending_view(tl, by)
check("버튼 숫자에도 안 셈 (확인 전 0곳)", v["seam_pending"] == 0, str(v))
api.import_media([F[1]])                                       # 새 영상 더 불러오기 → 원래 마지막 클립과 만나는 곳도
S, tl, by, pend, bad = st()
check("더 불러오면 원래 클립과 새 영상이 만나는 이음새를 판단", len(pend) == 1 and pend[0][1].media == next(m.id for m in api._ed.project.media if m.path == F[1]))
check("그때는 다시 띄우라고 알림", wait_table())
idle(120)
S, tl, by, pend, bad = st()
pr = (pend[0][0].id, pend[0][1].id)
S.analyzing.add(("다른", "자리")); S.go[pr] = {"color": True}; S.busy = None
S.scan(api._ed.project)
check("무거운 분석이 돌고 있으면 같은 자리를 겹쳐 넣지 않음 (같은 컷 연결 두 번 처리 막기)",
      not [j for j in api._q.pending() if j.kind == "seam"])
S.analyzing.clear(); S.go.pop(pr, None)
S, tl, by, pend, bad = st()
pr = (pend[0][0].id, pend[0][1].id)
api.seam_confirm([{"left": pr[0], "right": pr[1], "kind": "shot", "color": False, "sharp": False, "still": {}}])   # 이대로 작업 (그냥 붙이기)
S, tl, by, pend, bad = st()
check("이대로 작업한 자리는 작업 끝", pr in S.seam_pairs(tl) and not pend)
sm = next(x for x in tl.seams if (x.left, x.right) == pr)
api.do("clear_nfc_seam", {"left": pr[0], "right": pr[1], "a_end": sm.p["orig"][1], "b_start": sm.p["orig"][2]})   # 뒤 편집으로 처리가 풀림
S, tl, by, pend, bad = st()
check("작업 뒤 편집으로 처리가 풀려도 확인 전이 되지 않음 (표시·숫자 없음)", not pend and not any(d.get("pend") for d in bad) and S.pending_view(tl, by)["seam_pending"] == 0)
api.undo()                                                     # 그 편집 되돌리기 → 처리가 돌아옴
S, tl, by, pend, bad = st()
check("그 편집을 되돌리면 다시 작업 끝", pr in S.seam_pairs(tl) and not pend)
api.undo()                                                     # 체크리스트로 한 작업 되돌리기
S, tl, by, pend, bad = st()
check("체크리스트로 한 작업을 되돌리면 다시 확인 전", [(a.id, b.id) for a, b in pend] == [pr])
api.redo()
S, tl, by, pend, bad = st()
check("다시 하기면 다시 작업 끝 (확인 전 아님)", pr in S.seam_pairs(tl) and not pend)
path = os.path.join(tempfile.mkdtemp(prefix="nfc74p_"), "t.nfcp")
api._ed.save(path)
ev.clear()
api.open_project(path)
time.sleep(3)
S, tl, by, pend, bad = st()
check("저장한 프로젝트를 열면 띄우지 않음 (확인 전도 없음)", not pend and not any(e.get("type") == "seam_table" for e in ev))
print(f"\n{ok} 통과 · {fail} 실패")
os._exit(1 if fail else 0)

"""전체 점검 2 (중간본 45): 크기·fps·소리가 섞인 타임라인, 긴 클립의 컷 연결, 불러오자마자 내보내기, 검사하는 동안 지우기·저장·열기.
    python lab/91_check_mix.py <시험 영상 폴더> [경우]   (경우: 섞기 · 바로 · 도중 · 긴연결 · 긴옷)"""
import glob, os, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import cv2, numpy as np
from nfcedit.api import Api
from nfcore.time import TPS
D = sys.argv[1]; W = sys.argv[2].split(",") if len(sys.argv) > 2 else ["섞기", "바로", "도중", "긴연결"]; bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


def new(files):
    d = tempfile.mkdtemp(prefix="nfc91_"); ev = []

    class Dlg:
        def save_project(self, a, b): return d + "/t.nfcp"
        def save_file(self, a, n, k): return f"{d}/out.{k}"
        def open_image(self, a): return REF
    a = Api(d, notify=ev.append, dialogs=Dlg()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
    t = time.time(); r = a.import_media([f if f.startswith("/") else os.path.join(D, f) for f in files]); a.diag_answer({"video": True, "deform": True, "audio": True}, "light", True)
    ck("불러오기", r["ok"] and not r["errors"], f"{time.time() - t:.2f}초 {r.get('errors')}"); a.ev, a.d = ev, d; return a


def idle(a, t=1500):
    t0, k = time.time(), 0
    while time.time() - t0 < t and k < 5: time.sleep(.5); s = a._seams; k = 0 if (s.go or s.busy or s.sharp_wait or a._q.pending() or a._export.state) else k + 1
    return time.time() - t0


def vlen(f):
    from nfcedit.media import tools
    o = subprocess.run([tools()[1], "-v", "error", "-show_entries", "stream=codec_type,duration,nb_frames,width,height", "-of", "csv=p=0", f], capture_output=True, text=True).stdout.split("\n"); return [x for x in o if x]


def export(a, tag):
    t = time.time(); r = a.export_start("video", {"size": "orig"}); ck(tag + " 내보내기 시작", r["ok"], str(r.get("error") or "")); m = 0
    while a._export.state and time.time() - t < 2400: q = time.time(); a.state(); m = max(m, time.time() - q); time.sleep(.3)
    f = a.d + "/out.mp4"; L = vlen(f) if os.path.exists(f) else []; end = a._ed.timeline.end / TPS
    ds = [float(x.split(",")[-2]) for x in L if x.split(",")[-2] != "N/A"]
    ck(tag + " 내보내기", len(ds) == 2 and all(abs(x - end) < .09 for x in ds), f"{time.time() - t:.0f}초 타임라인 {end:.2f} 파일 {L} 누름 {m:.2f}초"); er = [e for e in a.ev if e.get("type") == "error"]; ck(tag + " 오류 알림 없음", not er, str(er[:2])); return f


def order(f, a):                         # 내보낸 화면이 타임라인의 그 시각 화면과 같은지 (클립 가운데마다)
    c = cv2.VideoCapture(f); by = a._ed.project.media_by_id(); w = 0
    for t, x in a._ed.timeline.clips():
        if t.kind != "video": continue
        at = (x.start + x.dur // 2) / TPS; c.set(1, int(at * 24)); p = c.read()[1]; s = cv2.VideoCapture(by[x.media].path); s.set(0, (x.src_in + x.dur // 2) / TPS * 1000); q = s.read()[1]
        if p is None or q is None: w = 99; continue
        q = cv2.resize(q, (320, 180)); H, W2 = by[x.media].size[1], by[x.media].size[0]
        if abs(W2 / H - 16 / 9) > .1: continue
        w = max(w, cv2.absdiff(cv2.GaussianBlur(cv2.resize(p, (320, 180)), (0, 0), 3), cv2.GaussianBlur(q, (0, 0), 3)).mean())
    return w


C = "/home/claude/nfc_set/clips/"; REF = "/mnt/user-data/uploads/0dbe1094-image.png"
if "섞기" in W:
    a = new(["fifty/c05.mp4", "VS.mp4", "KS.mp4", "S_24.mp4", "VFR.mp4", "FS.mp4", "MOV.mov"]); print("  준비", round(idle(a)), "초"); rows = a.seam_table()["rows"]; ck("컷 표", len(rows) == 6, str([r["prog"] for r in rows]))
    r = a.seam_confirm([{"left": r["left"], "right": r["right"], "kind": "shot", "color": i in (1, 2), "sharp": i == 1, "still": {}} for i, r in enumerate(rows)]); ck("적용", r["ok"], str(r.get("error") or "")); print("  컷 작업", round(idle(a)), "초"); f = export(a, "섞기"); print("  화면 차이", round(order(f, a), 1))
if "바로" in W:
    a = new(["m30b.mp4"]); f = export(a, "불러오자마자"); w = order(f, a); ck("화면 맞음", w < 12, f"{w:.1f}"); idle(a)
if "도중" in W:
    a = new(["m30.mp4", "V_30.mp4"]); a.save(); t = time.time(); r = a.open_project(a.d + "/t.nfcp"); ck("검사 중 저장·열기", r["ok"], f"{time.time() - t:.2f}초"); V = [c for t, c in a._ed.timeline.clips() if t.kind == "video"]
    r = a.do("split", {"t": 40 * TPS}); a.do("ripple_delete_clips", {"clip_ids": [V[0].id]}); n = len(a._ed.history._past); idle(a); m = a._ed.project.media; ck("설명 붙음·되돌리기 단계 그대로", all(x.conform for x in m if x.id in {c.media for _, c in a._ed.timeline.clips()}) and len(a._ed.history._past) == n, str([(x.dur / TPS, x.conform) for x in m])); a.undo(); a.undo(); ck("되돌린 뒤에도 설명", bool(a._ed.project.media[0].conform)); ck("길이", abs(a._ed.timeline.end / TPS - 180) < .1, str(a._ed.timeline.end / TPS))
    a = new(["m30.mp4"]); r = a.remove_media([a._ed.project.media[0].id]); ck("검사 중 미디어 지우기", r["ok"], str(r.get("error") or "")); print("  끝나기", round(idle(a)), "초"); ck("오류 없음", not [e for e in a.ev if e.get("type") == "error"], str([e for e in a.ev if e.get("type") == "error"][:1]))
if "긴연결" in W:
    a = new(["LS.mp4", glob.glob(C + "11_*")[0], glob.glob(C + "12_*")[0], "S_24.mp4"]); print("  준비", round(idle(a)), "초"); rows = a.seam_table()["rows"]; print("  ", [(r["prog"]) for r in rows])
    t = time.time(); r = a.seam_confirm([{"left": r["left"], "right": r["right"], "kind": "cont", "color": True, "sharp": True, "still": {}} for r in rows]); ck("적용 누름", r["ok"] and time.time() - t < 1, f"{time.time() - t:.2f}초 {r.get('error') or ''}"); print("  컷 작업", round(idle(a, 2400)), "초", [(s.kind, s.p.get("method")) for s in a._ed.timeline.seams]); export(a, "긴 연결")
if "긴옷" in W:
    a = new([sys.argv[3]]); V = [c.id for t, c in a._ed.timeline.clips() if t.kind == "video"]; idle(a); a.outfit_open(V); a.outfit_ref_file(); a.outfit_pick_ref(.6, .745); print(a.outfit_pick_src(V[0], float(sys.argv[4]), float(sys.argv[5]), float(sys.argv[6])).get("color")); t = time.time(); r = a.outfit_still(V[0], .5); ck("미리보기", r["ok"], f"{time.time() - t:.1f}초 {r.get('why')}"); a.outfit_apply(); print("  만들기", round(idle(a, 3000)), "초", a._outfit.states(a._ed.timeline, a._ed.project.media_by_id()))
print("모두 통과" if not bad else f"실패 {bad}", flush=True); os._exit(0)

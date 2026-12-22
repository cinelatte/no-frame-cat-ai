"""전체 점검 (중간본 45): 길이·초당 프레임·크기가 다른 영상으로 사용자가 하는 일을 차례로 해 보고, 기다린 시간을 잰다.
    PATH에 ffmpeg, python lab/90_check_all.py <시험 영상 폴더> <경우|all> [export] [quick]
두 가지를 본다: 누르고 기다리는 시간(누름) · 뒤에서 도는 일(뒤). 기준을 넘으면 '넘음'.
quick: 뒤 일이 끝나기를 기다리지 않고 20초만 (판을 보내기 전마다 — lab/gate.sh)."""
import glob, json, os, shutil, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
from nfcedit.api import Api
from nfcore.time import TPS
D, WHICH = sys.argv[1], sys.argv[2]
LIM = {"불러오기": 2.0, "파일 여러 개": 6.0, "보기": .2, "누름": .2, "파형": 1.0, "저장": .5, "열기": 2.0, "창": 5.0}
CASES = {"2분30": ["m30.mp4"], "2분30b": ["m30b.mp4"], "2분24": ["m24.mp4"], "10분30": ["L10_30.mp4"], "10분24": ["L10_24.mp4"], "4K": ["K4_30.mp4"], "세로": ["V_30.mp4"],
         "무음": ["S_24.mp4"], "60": ["F60.mp4"], "25": ["F25.mp4"], "들쭉날쭉": ["VFR.mp4"], "265": ["H265_2997.mp4"], "mov": ["MOV.mov"], "50개": ["fifty/*.mp4"]}
bad, LOGAT = [], {}


def run(name, files):
    data = tempfile.mkdtemp(prefix="nfc90_"); ev, J = [], {}

    class Dlg:
        def save_project(self, a, b): return data + "/t.nfcp"
        def save_file(self, a, n, k): return f"{data}/out.{k}"
    api = Api(data, notify=ev.append, dialogs=Dlg()); api._settings["cache_root"] = api._cache = data + "/cache"; api._set_cad_dir()
    on = api._q.on_event

    def hook(j, what):
        if what == "start": J[j.id] = [j.kind, j.lane, j.label, time.time(), None, ""]
        elif what in ("done", "error", "cancel") and j.id in J: J[j.id][4], J[j.id][5] = time.time(), what + (" " + j.error if j.error else "")
        on(j, what)
    api._q.on_event = hook
    out = []

    def tm(n, fn, lim, good=lambda r: r.get("ok", True)):
        t = time.time()
        try: r = fn()
        except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}      # noqa: BLE001
        t = time.time() - t; ok = bool(good(r)) if isinstance(r, dict) else True; over = t > LIM[lim]
        if over or not ok: bad.append(f"{name}/{n} {t:.2f}초" + ("" if ok else " 오류 " + str(r.get("error"))[:120]))
        out.append(f"{n} {t:.2f}{'!' if over else ''}{'' if ok else ' 오류:' + str(r.get('error'))[:80]}"); return r
    fs = sorted(sum((glob.glob(os.path.join(D, f)) for f in files), []))
    T0 = time.time(); r = tm("불러오기", lambda: api.import_media(fs), "파일 여러 개" if len(fs) > 1 else "불러오기")
    api.diag_answer({"video": True, "deform": True, "audio": True}, "light", True)
    tl = lambda: api._ed.timeline
    V = lambda: [c for t, c in tl().clips() if t.kind == "video"]
    tm("화면 자료", api.state, "보기"); n0 = len(V()); end = tl().end
    print(f"── {name}: 클립 {n0} 길이 {end / TPS:.2f}초 fps {[m.fps for m in api._ed.project.media][:2]}")
    mid = V()[0].start + V()[0].dur // 2 // tl().frame * tl().frame
    tm("나누기", lambda: api.do("split", {"t": mid}), "누름"); tm("되돌리기", api.undo, "누름"); tm("다시", api.redo, "누름")
    tm("지우고 당기기", lambda: api.do("ripple_delete_clips", {"clip_ids": [V()[0].id]}), "누름"); api.undo(); api.undo()
    tm("정지 화면", lambda: api.frame_image(end // 2), "창"); tm("파형 자세히", lambda: api.wave_detail(next((c.id for t, c in tl().clips() if t.kind == "audio"), V()[0].id), 0, 10 * TPS, 800), "파형", good=lambda r: True)
    tm("컷 표", api.seam_table, "누름"); tm("저장", api.save, "저장")
    t0 = time.time(); slow = []; k = 0; mark = {}
    while time.time() - t0 < (20 if "quick" in sys.argv else 900) and k < 6:                                  # 뒤 일이 도는 동안에도 누름이 빨라야 한다
        t = time.time(); api.state(); a = time.time() - t; t = time.time(); api.do("split", {"t": mid}); api.undo(); b = time.time() - t
        slow.append((max(a, b), 'state' if a > b else 'do', sorted({x[0] for x in J.values() if x[4] is None}))); time.sleep(.5); k = 0 if api._q.pending() or api._seams.busy else k + 1
    for m in api._ed.project.media[:1]: print("   미디어", m.dur / TPS, m.conform)
    from nfcedit import prep; from nfc import io as nio
    for m in api._ed.project.media:                                        # 정리한 사본의 길이가 타임라인·소리와 같은지
        px = prep.proxy_path(api._cache, m)
        if os.path.exists(px):
            n = nio.probe(px)["n"]
            if n < m.dur // tl().frame: bad.append(f"{name}/사본이 짧음 {n} < {m.dur // tl().frame}")
        elif prep.needs_conform(m) and 'quick' not in sys.argv: bad.append(f"{name}/사본 없음")
    print("   누름:", " · ".join(out)); print(f"   뒤 일이 도는 동안 가장 느린 누름 {max(slow)[0]:.2f}초 {max(slow)[1:]}, 모두 끝나기까지 {time.time() - T0 - 3:.0f}초, 끝 {tl().end / TPS:.2f}초")
    if max(slow)[0] > LIM["누름"] * 2: bad.append(f"{name}/뒤 일 도는 동안 누름 {max(slow)[0]:.2f}초")
    S = {}
    for kind, lane, label, a, b, st in J.values(): S.setdefault((kind, lane), []).append(((b or time.time()) - a, st, label))
    for (kind, lane), L in sorted(S.items(), key=lambda x: -sum(y[0] for y in x[1])):
        e = [f"{x[1]}" for x in L if not x[1].startswith("done")]
        print(f"   뒤 {kind}({lane}) {len(L)}번 합 {sum(x[0] for x in L):.1f}초 가장 긴 {max(x[0] for x in L):.1f}초 {('못 함 ' + str(e[:2])) if e else ''}")
        if any(x.startswith("error") for x in e): bad.append(f"{name}/뒤 {kind} {e[:1]}")
    er = [e for e in ev if e.get("type") == "error"]; er and bad.append(f"{name}/알림 오류 {er[:1]}")
    L0 = glob.glob(data + "/editor.log") or glob.glob(tempfile.gettempdir() + "/nfc90_*/editor.log"); log = open(L0[0], encoding="utf-8").read()[LOGAT.get(L0[0], 0):] if L0 else ""; LOGAT.update({L0[0]: LOGAT.get(L0[0], 0) + len(log)} if L0 else {}); tr = [x for x in log.split("\n") if " ERROR " in x or " WARNING " in x]
    if tr: print("   기록:", *tr[:4], sep="\n      "); 
    p2 = tm("다시 열기", lambda: api.open_project(data + "/t.nfcp"), "열기"); print("   ", out[-1])
    if "export" in sys.argv:
        t = time.time(); r = api.export_start("video", {"size": "orig"}); print("   내보내기 시작", r.get("ok"), r.get("error"))
        while api._export.state and time.time() - t < 1500: time.sleep(.5)
        f = data + "/out.mp4"; print(f"   내보내기 {time.time() - t:.0f}초", os.path.exists(f) and os.path.getsize(f) // 2**20, "MB"); os.path.exists(f) and shutil.copy(f, f"/tmp/exp_{name}.mp4")
    print(f"   캐시 {sum(os.path.getsize(os.path.join(a, x)) for a, _, c in os.walk(data + '/cache') for x in c) // 2**20} MB"); api._closed.set(); api._q.close(); time.sleep(.6); shutil.rmtree(data + '/cache', ignore_errors=True)


for n in (CASES if WHICH == "all" else WHICH.split(",")): run(n, CASES[n])
print("모두 기준 안" if not bad else "넘음:\n  " + "\n  ".join(bad), flush=True); os._exit(0)

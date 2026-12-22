"""중간본 43·44: 옷 색만 맞추기 — 창 순서대로 고르고, 정지 화면으로 보고, 적용해서 화면이 만들어지고, 되돌리기·멈추기·전환·내보내기까지.
    PATH에 ffmpeg 9.1, python lab/80_outfit_flow.py <클립 폴더> <기준 이미지> [자료 폴더]"""
import glob, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import base64, cv2, numpy as np
from nfcedit.api import Api
from nfcore import ops, resolve
from nfcedit import prep
from nfcore.time import TPS
CL, REF = sys.argv[1], sys.argv[2]
D = sys.argv[3] if len(sys.argv) > 3 else tempfile.mkdtemp(prefix="nfc80_")
OUT = "/tmp/nfc80"; os.makedirs(OUT, exist_ok=True)
ev, bad = [], []


class Dlg:
    def open_image(self, start): return REF
    def save_file(self, start, name, kind): return f"{OUT}/{name}.{kind}"


def ok(n, c, info=""):
    print("통과" if c else "실패", n, info, flush=True); c or bad.append(n)


def dec(u): return cv2.imdecode(np.frombuffer(base64.b64decode(u.split(",")[1]), np.uint8), 1)


api = Api(D, notify=ev.append, dialogs=Dlg())
api._settings["cache_root"] = os.path.join(D, "cache"); api._cache = api._settings["cache_root"]
api._seams.auto = False
fs = [glob.glob(f"{CL}/{n}_*")[0] for n in ("09", "11", "12", "30", "24")]
r = api.import_media(fs)
ok("영상 넣기", r and r["ok"], str(r)[:120] if not (r and r["ok"]) else "")
tl = lambda: api._ed.timeline
V = lambda: [c for t, c in tl().clips() if t.kind == "video"]
t0 = time.time()
while api._q.pending() and time.time() - t0 < 400: time.sleep(.5)
print("준비", round(time.time() - t0), "초", [c.id for c in V()])
ids = [c.id for c in V()]
A = api.outfit_open(ids[1:])
ok("창 열기", A["ok"] and len(A["clips"]) == 4 and len(A["refs"]) == 5, str({k: A.get(k) for k in ("warn", "error")}))
ok("고르기 전 미리보기는 막힘", not api.outfit_still(ids[1], .5)["ok"])
q = api.outfit_ref_file(); ok("이미지 기준", q["ok"] and q["name"], q.get("name"))
q = api.outfit_pick_ref(.6, .745); ok("기준 옷 클릭", q["ok"], str(q.get("color"))); cv2.imwrite(OUT + "/ref.jpg", dec(q["img"]))
q = api.outfit_ref_clip(ids[0], .5); ok("클립 기준", q["ok"], q.get("name"))
q = api.outfit_ref_file(); q = api.outfit_pick_ref(.6, .745)
q = api.outfit_target(ids[1], .2); ok("바꿀 화면", q["ok"])
q = api.outfit_pick_src(ids[1], .2, .22, .93); ok("바꿀 옷 클릭", q["ok"], str(q.get("color") or q)); cv2.imwrite(OUT + "/src.jpg", dec(q["img"]))
rows = []; D30 = next(i for i in ids if os.path.basename(api._ed.project.media_by_id()[tl().find(i)[1].media].path).startswith("30"))
for i in ids[1:]:
    t = time.time(); q = api.outfit_still(i, .5); dt = time.time() - t
    ok("미리보기", q["ok"], f"{dt:.1f}초 {q.get('state')} {q.get('why') or q.get('error')}")
    t = time.time(); api.outfit_vals({'mult': 1.3}); q2 = api.outfit_still(i, .5); print("   진하기만 바꿈", round(time.time() - t, 2), "초")
    rows.append(np.hstack([dec(q["a"]), dec(q["b"]), dec(q2["b"])])); api.outfit_vals({'mult': 1.0}); q = api.outfit_still(i, .5)
q = api.outfit_fix(D30, .5, "add", .262, .78); ok("넣기", q["ok"] and q["fix"] == 1, str(q.get("error"))); rows.append(np.hstack([dec(q["a"]), dec(q["b"]), dec(q["b"])]))
q = api.outfit_fix(D30, .5, "skip", .39, .92); ok("빼기", q["ok"] and q["fix"] == 2, str(q.get("error"))); rows.append(np.hstack([dec(q["a"]), dec(q["b"]), dec(q["b"])]))
q = api.outfit_fix(D30, .5, "undo"); ok("되돌리기(하나)", q["fix"] == 1)
q = api.outfit_fix(D30, .5, "skip", .39, .92)
cv2.imwrite(OUT + "/still.jpg", np.vstack(rows))
q = api.outfit_four(ids[1], .5); ok("네 칸", q["ok"] and [x["keep"] for x in q["four"]] == [0, .2, .35, .5] and len({x["img"] for x in q["four"]}) == 4)
cv2.imwrite(OUT + "/four.jpg", np.hstack([dec(x["img"]) for x in q["four"]]))
q = api.outfit_vals({"keep": .5, "bright": .6}, ids[2]); ok("한 클립만 다르게", q["own"] == {ids[2]: {"keep": .5, "bright": .6}} and abs(q["vals"]["keep"] - .35) < .01, str(q))
rev = tl()
q = api.outfit_apply(); ok("적용", q["ok"] and q["n"] == 4, str(q.get("error")))
P = {c.id: c.fx[0].p for c in V() if c.fx}
ok("효과 값", P[ids[1]]["v"] == 2 and abs(P[ids[1]]["keep"] - .35) < .01 and P[ids[2]]["keep"] == .5 and len(P[ids[1]]["dst"]["curve"]) == 15 and P[ids[1]]["at"]["path"] == REF)
ok("상태", set(q["view"]["outfits"].values()) == {"wait"}, str(q["view"]["outfits"]))
t0 = time.time(); seen = set(); first = None
while time.time() - t0 < 900:
    for x in api._tasks.view():
        if x["id"] == "outfit" and x["bubble"] + x["title"] not in seen: seen.add(x["bubble"] + x["title"]); print("  ", round(time.time() - t0), x["bubble"], "|", x["title"], "|", x["detail"], round(x["f"], 2))
    st = api._outfit.states(tl(), api._ed.project.media_by_id())
    if set(st.values()) == {"done"}: break
    time.sleep(.5)
ok("다 만들어짐", set(st.values()) == {"done"}, f"{time.time() - t0:.0f}초")
ok("진행 표시", len(seen) >= 4)
api.undo(); ok("한 번에 되돌리기", not any(x.id == ops.OUTFIT for _, c in tl().clips() for x in c.fx)); api.redo()
by = api._ed.project.media_by_id()
for i in ids[1:]:
    _, c = tl().find(i); f = prep.render_path(api._cache, resolve.fx_key(by[c.media].sig, c.fx)); a = cv2.VideoCapture(f); print("  ", os.path.basename(by[c.media].path), int(a.get(7)), a.get(3), a.get(4))
_, c = tl().find(ids[1]); m = by[c.media]; P = api._outfit; api.outfit_open([ids[1]])      # 가벼운 미리보기와 완성 화면이 같은 색인지
sv = os.path.join(api._cache, "grade"); hid = [f for f in os.listdir(sv) if f.startswith("os-")]; [os.rename(os.path.join(sv, f), os.path.join(sv, "x" + f)) for f in hid]
q = api.outfit_still(ids[1], .5); [os.rename(os.path.join(sv, "x" + f), os.path.join(sv, f)) for f in hid]
a = cv2.VideoCapture(prep.render_path(api._cache, resolve.fx_key(m.sig, c.fx))); a.set(1, P.clip(ids[1]).at(.5)); z = cv2.resize(a.read()[1], (960, 540), interpolation=cv2.INTER_AREA).astype(int); b = dec(q["b"]).astype(int)
dd = np.abs(z - b).max(2); ok("미리보기 = 완성 화면", dd.mean() < 3 and (dd > 10).mean() < .004, f"평균 {dd.mean():.2f}, 10 넘는 화소 {(dd > 10).mean() * 100:.2f}%"); api.outfit_close()
# 전환: 디졸브도 새 색으로
q = api.do("set_transition", {"left": ids[1], "right": ids[2], "kind": "tr_dissolve"}); print("전환", q.get("ok"), q.get("error"))
t0 = time.time(); time.sleep(1.5)
while api._q.pending() and time.time() - t0 < 60: time.sleep(.3)
s = next((s for s in tl().seams if s.kind == "tr_dissolve"), None)
if s:
    pos = {c.id: c for _, c in tl().clips()}; k = resolve.seam_key(s, pos[ids[1]], pos[ids[2]], {m.id: m.sig for m in api._ed.project.media}, (tl().fps, tl().size))
    f = prep.render_path(api._cache, k); ok("전환 화면", os.path.exists(f)); c = cv2.VideoCapture(f); cv2.imwrite(OUT + "/tr.jpg", c.read()[1])
# 멈추기: 새 진하기로 바꾸다 멈추면 전 값으로
api.outfit_set(ids[1], {"mult": 1.4}); time.sleep(3); api.cancel_task("outfit"); time.sleep(1)
_, c = tl().find(ids[1]); x = next(x for x in c.fx if x.id == ops.OUTFIT); ok("멈추면 전 값으로", x.p["mult"] == 1.0, str(x.p["mult"]))
api.outfit_clear([ids[4]]); ok("지우기", ids[4] not in api._outfit.states(tl(), by))
# 중간본 43에서 맞춘 클립: 값·이름표 그대로, 다시 고치기는 기준 옷부터
old = {"src": {"hue": 54.0, "ratio": .53, "l": 30.0, "rgb": [126, 92, 70]}, "dst": {"hue": 96.0, "ratio": .75, "l": 20.0, "rgb": [90, 88, 50]}, "mult": .7, "adds": [], "skips": [], "ref": "예전"}
api._outfit.set({ids[4]: old}); _, c = tl().find(ids[4]); k0 = resolve.fx_key(by[c.media].sig, c.fx)
q = api.outfit_open([ids[4]]); ok("예전 클립 열기", q["ok"] and q["old"] and not q["again"] and q["src"] and not q["dst"], str(q.get("error"))); api.outfit_close()
api.outfit_set(ids[4], {"keep": .5}); _, c = tl().find(ids[4]); ok("예전 클립 값 그대로", resolve.fx_key(by[c.media].sig, c.fx) == k0 and "keep" not in c.fx[0].p)
api.outfit_set(ids[4], {"mult": .5}); _, c = tl().find(ids[4]); ok("예전 클립도 진하기는 됨", c.fx[0].p["mult"] == .5)
print("기록 오류", [e for e in ev if e.get("type") == "error"])
print("모두 통과" if not bad else f"실패 {bad}"); os._exit(0)

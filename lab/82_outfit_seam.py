"""중간본 43·44: 이어짐으로 처리한 컷 연결 + 옷 색만 맞추기 → 내보낸 영상을 프레임마다 검사 (이음매·전환에서 원래 색이 비치지 않는지, 깜빡임이 없는지).
    python lab/82_outfit_seam.py <클립 폴더> <기준 이미지> [bag]
    bag(중간본 52): 기준은 배낭 멘 뒷모습(scene4 60번 장면)이어야 한다. 12→13만 잇고 두 컷의 배낭을 따로 맞춰, 이음매를 지나도 배낭 색이 그대로인지 본다."""
import glob, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import cv2, numpy as np
from nfcedit.api import Api
from nfcore import ops
CL, REF = sys.argv[1:3]; BAG = sys.argv[3:] == ["bag"]; OUT = "/tmp/nfc82" + ("b" if BAG else ""); os.makedirs(OUT, exist_ok=True); bad = []; ev = []
for f in glob.glob(OUT + "/*"): os.remove(f)                # 지난번 결과를 읽고 통과하지 않게


class Dlg:
    def open_image(self, start): return REF
    def save_file(self, start, name, kind): return f"{OUT}/{Dlg.n}.mp4"


def ok(n, c, info=""): print("통과" if c else "실패", n, info, flush=True); c or bad.append(n)
def idle(t=900):
    t0, k = time.time(), 0
    while time.time() - t0 < t and k < 5: time.sleep(.5); s = api._seams; k = 0 if (s.go or s.busy or s.sharp_wait or api._q.pending() or api._export.state) else k + 1


api = Api(tempfile.mkdtemp(prefix="nfc82_"), notify=ev.append, dialogs=Dlg())
api.import_media([glob.glob(f"{CL}/{n}_*")[0] for n in (("12", "13") if BAG else ("11", "12", "13"))]); idle()
rows = api.seam_table()["rows"]; print([(r["prog"], r["names"]) for r in rows])
api.seam_confirm([{"left": r["left"], "right": r["right"], "kind": r["prog"], "color": r["prog"] == "cont", "sharp": False, "still": {}} for r in rows]); idle()
tl = lambda: api._ed.timeline
print("컷 연결", [(s.p.get("method"), s.pre, s.post) for s in tl().seams if s.kind == "nfc"])
Dlg.n = "before"; print(api.export_start("video", {"size": "orig"})); time.sleep(1); idle()
V = [c for t, c in tl().clips() if t.kind == "video"]
if BAG:
    api.outfit_open([c.id for c in V]); api.outfit_ref_file(); print("기준", api.outfit_pick_ref(.31, .68).get("cut")); print(api.outfit_pick_src(V[0].id, .5, .575, .6).get("color"))
    for c, p, box in ((V[0], .5, (.60, .29, .755, .635)), (V[1], .01, (.60, .29, .76, .63))):
        q = api.outfit_fix(c.id, p, "bag", *box); ok("배낭 네모", q["ok"], str(q.get("error") or (q["say"], q["bagsay"]))[:200]); ok("따라가기", api.outfit_follow(c.id)["ok"])
else:
    r = api.outfit_open([V[0].id]); ok("한쪽만 고르면 알림", bool(r["warn"]) == any(s.kind == "nfc" and s.left == V[0].id and (s.pre or s.post) for s in tl().seams), str(r["warn"]))
    api.outfit_open([c.id for c in V]); api.outfit_ref_file(); api.outfit_pick_ref(.6, .745); print(api.outfit_pick_src(V[0].id, .2, .22, .93).get("color"))
    q = api.outfit_fix(V[1].id, .5, "skip", .76, .40); ok("빼기(얼굴 아닌 곳)", q["ok"], str(q.get("error")))
t0 = time.time(); q = api.outfit_apply(); ok("적용", q["ok"]); idle(); print("옷 색 + 이음매 다시", round(time.time() - t0), "초")
ok("다 됨", set(api._outfit.states(tl(), api._ed.project.media_by_id()).values()) == {"done"})
Dlg.n = "after"; api.export_start("video", {"size": "orig"}); time.sleep(1); idle()
a, b = cv2.VideoCapture(OUT + "/before.mp4"), cv2.VideoCapture(OUT + "/after.mp4"); R = []; keep = []; B = []; AB = []
print("길이", a.get(7), b.get(7)); i = 0
while True:
    k1, x = a.read(); k2, y = b.read()
    if not (k1 and k2): break
    L = [cv2.cvtColor(cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA).astype(np.float32) / 255, cv2.COLOR_BGR2LAB) for f in (x, y)]
    h, r = [np.degrees(np.arctan2(q[..., 2], q[..., 1])) for q in L], [np.hypot(q[..., 1], q[..., 2]) / np.maximum(q[..., 0], 3) for q in L]
    m = (h[0] > 47) & (h[0] < 72) & (r[0] > .42) & (L[0][..., 0] > 12); still = m & (h[1] < h[0] + 6) & (r[1] > .38)       # 색이 거의 안 돌아간 곳 (원본 색을 35% 남겨도 10도 넘게 돈다)
    d = np.abs(L[1] - L[0]).max(2)
    if BAG: B.append([float(np.degrees(np.arctan2(*np.median(L[1][S].reshape(-1, 3), 0)[[2, 1]]))) for S in ((slice(120, 160), slice(400, 425)), (slice(235, 265), slice(370, 392)))])      # 배낭 덮개 · 옷자락
    AB.append(L[1][m][:, 1:].mean(0) if m.any() else [np.nan] * 2)
    R.append((m.mean() * 100, still.mean() * 100, np.median(h[1][m]) if m.any() else np.nan, np.median(r[1][m]) if m.any() else np.nan)); keep.append(cv2.resize(y, (480, 270))); i += 1
R = np.array(R); print("프레임", len(R), "원래 갈색 넓이 %.1f%%" % R[:, 0].mean(), "남은 갈색 가운데 %.2f%% 최대 %.2f%% (%d번)" % (np.median(R[:, 1]), R[:, 1].max(), R[:, 1].argmax()))
print("색상 범위", np.nanpercentile(R[:, 2], [1, 50, 99]).round(1), "진하기", np.nanpercentile(R[:, 3], [1, 50, 99]).round(2))
j = np.argsort(-np.abs(np.diff(R[:, 2])))[:4]; print("색상 튐", [(int(x) + 1, round(float(np.diff(R[:, 2])[x]), 1)) for x in j])
ok("이음매에서 갈색이 안 비침", R[:, 1].max() < R[:, 0].mean() * .12); J = np.hypot(*np.diff(np.array(AB), axis=0).T); J[np.abs(np.diff(R[:, 0])) > 8] = 0      # 소재 안에서 화면이 정말 바뀌는 자리(옷 넓이가 확 달라짐)는 뺀다
ok("깜빡임 없음", np.nanmax(J) < .8, f"옷 평균 색의 가장 큰 변화 {np.nanmax(J):.2f}")      # 색상각의 가운데값은 거의 회색인 기준에서 8비트 계단 때문에 튄다
cuts = [int(c.start / tl().frame) for c in V[1:]]; V = [c for t, c in tl().clips() if t.kind == "video"]; cuts = [c.start // tl().frame for c in V[1:]]; print("컷", cuts)
if BAG:
    q = np.array(B)[cuts[0] - 10:cuts[0] + 10]; print("이음매 앞뒤 10장 배낭 색상각", q[:, 0].round(1), "옷", q[:, 1].round(1))
    ok("이음매를 지나도 배낭 색 그대로", np.ptp(q[:, 0]) < 6 and np.median(q[:, 0] - q[:, 1]) > 8, f"배낭 {np.median(q[:, 0]):.0f}도 (흔들림 {np.ptp(q[:, 0]):.1f}) · 옷 {np.median(q[:, 1]):.0f}도")
cv2.imwrite(OUT + "/seam.jpg", np.vstack([np.hstack(keep[c - 6:c + 6:3] ) for c in cuts])); c = (V[1].start + V[1].dur // 2) // tl().frame
cv2.imwrite(OUT + "/skip.jpg", np.vstack([np.hstack([keep[min(len(keep) - 1, max(0, c + d))] for d in (-60, -40, -20, 0)]), np.hstack([keep[c + d] for d in (15, 30, 45, 60)])]))
er = [e for e in ev if e.get("type") == "error"]; ok("오류 알림 없음", not er, str(er[:2])); print("모두 통과" if not bad else f"실패 {bad}"); os._exit(0)

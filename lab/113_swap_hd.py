"""연결 컷: 끝을 자르면 맞는지 알려 주고 잘라 넣기 · 이음새 작업 뒤 초안을 고화질로 바꾸기 (중간본 57). 화면 없이 Api만, 이음새는 진짜로 계산한다.
    python lab/113_swap_hd.py 앞컷.mp4 뒤컷.mp4 새영상480.mp4 같은영상1080.mp4 다른영상.mp4 [내보낼 폴더]"""
import os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcore.time import TPS  # noqa: E402
F, T, fails = TPS // 24, tempfile.mkdtemp(prefix="sw_"), []
A, B, NEW, HD, ETC = (shutil.copy(p, os.path.join(T, n)) for p, n in zip(sys.argv[1:6], ("1_a.mp4", "2_b.mp4", "new.mp4", "new_hd.mp4", "etc.mp4")))


def ok(name, good, info=""):
    print(("통과 " if good else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not good: fails.append(name)


def must(r):
    if not r.get("ok"): raise SystemExit("멈춤: " + str(r.get("error")))
    return r


class Dlg:
    out = ""
    def save_file(self, a, n, k): return self.out  # noqa: E301


dlg = Dlg(); api = Api(os.path.join(T, "data"), notify=lambda e: None, dialogs=dlg); must(api.import_media([A, B]))
V = lambda: api._ed.timeline.first("video").clips; by = lambda: api._ed.project.media_by_id(); row = lambda: [(os.path.basename(by()[c.media].path)[:-4], c.start // F, c.dur // F, c.src_in // F) for c in V()]  # noqa: E702,E731
SM = lambda: [(s.p.get("method"), s.p.get("a_end", 0) // F, s.p.get("b_start", 0) // F, s.pre // F, s.post // F, s.p.get("wh")) for s in api._ed.timeline.seams if s.kind == "nfc"]  # noqa: E731


def wait(n=6):
    k = 0
    while k < n: time.sleep(.5); k = 0 if api._q.pending() or api._seams.busy or api._seams.pre or api._seams.renews else k + 1


wait(); v0 = row(); must(api.order_open("link", [c.id for c in V()])); must(api.order_set({"room": "add", "text": "x " * 60})); d = api._order
d.add_new([NEW]); n = must(api.order_view())["order"]["new"]; print("  ", [x["t"] for x in n["rows"]], "\n  ", n["plan"], n["say"])
cut = (n["end"] or {}).get("cut"); ok("끝을 몇 장 자르면 맞는지 알려 줌", cut and n["say"] == "끝을 자르면 맞음" and "자르고 넣습니다" in n["plan"], cut)
print("  ", must(api.order_done())["say"]); m = V()[1]; ok("그만큼 자르고 넣음", m.dur // F == 96 - cut and m.src_in == 0, row()); wait()
api.seam_confirm([{"left": a.id, "right": b.id, "kind": "cont", "color": True, "sharp": True} for a, b in zip(V(), V()[1:])]); wait(); r1, s1 = row(), SM(); print("  ", r1, s1); ok("이음새 두 곳", len(s1) == 2 and all(x[0] != "plain" for x in s1))
must(api.order_open("redo", [V()[1].id])); d.add_new([HD]); n = must(api.order_view())["order"]["new"]; print("  ", n["plan"]); ok("같은 영상의 고화질인 것을 알아봄", "화질만 바꿉니다" in n["plan"])
print("  ", must(api.order_done())["say"]); wait(); r2, s2 = row(), SM(); print("  ", r2, s2)
ok("자리와 길이는 그대로, 소재만 고화질", [x[1:] for x in r1] == [x[1:] for x in r2] and r2[1][0] == "new_hd"); ok("이음새 방법과 자리도 그대로", [x[:3] for x in s1] == [x[:3] for x in s2] and s2[1][5] is None and s1[1][5], (s1, s2))
if len(sys.argv) > 6: dlg.out = os.path.join(sys.argv[6], "swap.mp4"); must(api.export_start("video", {"size": "orig"})); time.sleep(2); [time.sleep(.5) for _ in iter(lambda: bool(api._export.state), False)]
must(api.undo()); ok("되돌리기 한 번으로 초안 상태", row() == r1 and SM() == s1, (row(), SM())); wait(); ok("되돌린 뒤 다시 바뀌지 않음", row() == r1 and SM() == s1)
must(api.order_open("redo", [V()[1].id])); d.add_new([ETC]); n = must(api.order_view())["order"]["new"]; print("  ", n["plan"]); must(api.order_done()); r3 = row(); print("  ", r3, SM())
ok("다른 영상으로 갈면 앞뒤에서 잘렸던 것이 되돌아옴", r3[0][2] == v0[0][2] and r3[2][3] == 0 and r3[2][2] == v0[1][2] and not SM())
print("실패 " + ", ".join(fails) if fails else "모두 통과"); os._exit(bool(fails))

"""'완료' 시험 (중간본 54): 새 영상을 타임라인 제자리에 넣기 · 다시 갈아 끼우기 · 폴더 정리 · 성공한 프롬프트. 화면 없이 Api만 쓴다.
    python lab/106_order_done.py 앞컷.mp4 뒤컷.mp4 셋째컷.mp4 새영상.mp4 소리있는새영상.mp4 시트.png   (앞·뒤 컷은 이어지는 컷, 새 영상은 앞 컷에서 이어지는 4초)"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
os.environ["NFC_SEAM_AUTO"] = "0"
from nfcedit.api import Api  # noqa: E402
from nfcore import ops  # noqa: E402
from nfcore.time import TPS  # noqa: E402
T = tempfile.mkdtemp(); fails = []
A, B, C, NEW, LOUD = (shutil.copy(p, os.path.join(T, n)) for p, n in zip(sys.argv[1:6], ("01_a.mp4", "02_b.mp4", "03_c.mp4", "new1.mp4", "new2.mp4")))
SHEET = sys.argv[6]


def ok(name, good, info=""):
    print(("통과 " if good else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not good:
        fails.append(name)


def must(r):
    if not r.get("ok"):
        raise SystemExit("멈춤: " + str(r.get("error")))
    return r


api = Api(os.path.join(T, "data"))
must(api.import_media([A, B, C]))
tl = lambda: api._ed.timeline  # noqa: E731
sec = lambda t: round(t / TPS, 2)  # noqa: E731
by = lambda: api._ed.project.media_by_id()  # noqa: E731
name = lambda c: os.path.basename(by()[c.media].path)[:-4]  # noqa: E731
row = lambda k: [(name(c), sec(c.start), sec(c.dur), sec(c.src_in)) for c in tl().first(k).clips]  # noqa: E731
clean = lambda: ops.problems(tl(), api._ed.media_dur())  # noqa: E731
v0, a0, end0 = row("video"), row("audio"), tl().end
ids = [c.id for c in tl().first("video").clips]
print(v0, a0)


def fill(o):
    must(api.order_attach("sheet", SHEET)) if not o["items"] or not any(x["id"].startswith("add") for x in o["items"]) else None
    must(api.order_base())
    return must(api.order_make())


# 1) 두 컷 사이, 전체 길이 유지
o = must(api.order_open("link", ids[:2]))["order"]
must(api.order_set({"room": "keep"}))              # 56부터: 잘리는 자리에 소리가 있으면 '사이에 끼우기'가 먼저 골라져 있다
r = fill(o); d = r["folder"]
open(os.path.join(d, "내 메모.txt"), "w").close()
n = must(api.order_new(NEW))["order"]["new"]
print("  ", n["plan"], [x["t"] for x in n["rows"]])
g = must(api.order_done()); print("  ", g["say"])
v = row("video")
ok("연결 컷: 앞뒤를 2초씩 덜어 내고 그 자리에", [x[0] for x in v] == ["01_a", "new1", "02_b", "03_c"] and v[0][2] == round(v0[0][2] - 2, 2) and v[2][2] == round(v0[1][2] - 2, 2) and v[2][3] == 2.0, v)
ok("전체 길이 그대로", tl().end == end0, (sec(end0), sec(tl().end)))
ok("맞닿아 있고 규칙에 맞음", all(abs(x.end - y.start) == 0 for x, y in zip(tl().first("video").clips, tl().first("video").clips[1:])) and not clean(), clean())
ok("새 이음매 두 곳이 컷 체크리스트에", len(api._seams.watch) >= 2, len(api._seams.watch))
ok("직접 넣은 파일은 남고 NFC가 만든 것만 치움", os.listdir(d) == ["내 메모.txt"], os.listdir(d))
ok("성공한 프롬프트 1개", len(api._order.goods()) == 1 and "/" not in str({k: x for k, x in api._order.goods()[0].items() if k != "prompt"}))
must(api.undo())
ok("되돌리기 한 번으로 처음 그대로", (row("video"), row("audio"), len(api._ed.project.media)) == (v0, a0, 3))
ok("되돌리면 성공 기록도 빠짐", api._order.goods() == [])
must(api.redo())
ok("다시 하면 돌아옴", row("video") == v and len(api._order.goods()) == 1)

# 2) 저장했다 열고, 넣은 연결 컷을 다른 영상(소리 있음)으로 다시
os.remove(os.path.join(d, "내 메모.txt"))
api._ed.save(os.path.join(T, "영화.nfcp")); api.open_project(os.path.join(T, "영화.nfcp"))
mid = [c for c in tl().first("video").clips if name(c) == "new1"][0]
o = must(api.order_open("redo", [mid.id]))["order"]
ok("넣은 연결 컷을 다시 열면 두 컷 사이로, 쓰던 내용 그대로", o["kind"] == "link" and o["mid"] and len(o["text"]) > 100 and any(x["id"] == "add0" for x in o["items"]), (o["kind"], o["mid"], o["place"]))
r = fill(o)
ok("폴더는 프로젝트 옆", os.path.dirname(os.path.dirname(os.path.dirname(r["folder"]))) == T, r["folder"])
print("  ", must(api.order_new(LOUD))["order"]["new"]["plan"])
g = must(api.order_done()); print("  ", g["say"])
w = row("video")
ok("같은 자리에서 갈아 끼움 (앞뒤 컷은 그대로)", [x[0] for x in w] == ["01_a", "new2", "02_b", "03_c"] and w[0] == v[0] and w[2] == v[2] and tl().end == end0, w)
ok("새 영상의 소리도 같은 자리에", any(x[0] == "new2" and x[1:3] == w[1][1:3] for x in row("audio")), row("audio"))
ok("빈 폴더까지 치움", not os.path.exists(os.path.join(T, "영화_연결컷")))
ok("같은 컷의 성공 기록은 새것만", len(api._order.goods()) == 1)
ok("먼저 넣은 영상은 미디어 목록에 남음", any(m.path.endswith("new1.mp4") for m in api._ed.project.media))
ok("규칙에 맞음", not clean(), clean())

# 3) 컷 다시 만들기: 짧은 새 영상 → 뒤를 당김, 긴 새 영상 → 남는 끝은 안 씀
last = tl().first("video").clips[-1]; first = tl().first("video").clips[0]
o = must(api.order_open("redo", [last.id]))["order"]
ok("컷 다시 만들기", o["kind"] == "redo" and not o["mid"], (o["before"], o["after"]))
must(api.order_base()); before = row("video"); e1 = tl().end
print("  ", must(api.order_new(NEW))["order"]["new"]["plan"])
must(api.order_done()); w = row("video")
ok("마지막 컷을 갈아 끼움", w[-1][0] == "new1" and w[-1][1] == before[-1][1] and w[:-1] == before[:-1], w[-1])
ok("새 영상에 소리가 없으면 원래 소리를 새 영상 길이까지", row("audio")[-1] == ("03_c", w[-1][1], w[-1][2], 0.0) and tl().first("audio").clips[-1].link == tl().first("video").clips[-1].link and not clean(), row("audio")[-1])
must(api.undo())
o = must(api.order_open("redo", [first.id]))["order"]; must(api.order_base())
print("  ", o["before"], o["after"], must(api.order_new(NEW))["order"]["new"]["plan"])
must(api.order_done()); w = row("video"); vs = tl().first("video").clips; au = {c.link: c for c in tl().first("audio").clips if c.link}
ok("첫 컷을 짧은 영상으로: 뒤가 빈틈없이 당겨짐", w[0][0] == "new1" and all(x.end == y.start for x, y in zip(vs, vs[1:])), w)
ok("뒤 컷의 소리도 함께 당겨짐", all(au[c.link].start == c.start for c in vs if c.link in au), row("audio"))
ok("규칙에 맞음(당긴 뒤)", not clean(), clean())
text = api._order.goods_text(); ok("내보낼 글", text.count("모델:") == 2 and T not in text, text.count("모델:"))

# 4) 창을 연 사이 타임라인이 바뀌면 넣지 않는다
i = [c.id for c in tl().first("video").clips]
o = must(api.order_open("link", i[1:3])); must(api.order_base()); must(api.order_new(NEW))
api._ed.do("trim", clip_id=i[1], edge="out", t=tl().find(i[1])[1].end - tl().frame * 24)
r = api.order_done(); ok("그사이 바뀌었으면 멈춤", not r["ok"] and "바뀌었습니다" in r["error"], r.get("error"))
api._close(); shutil.rmtree(T, ignore_errors=True)
print("모두 통과" if not fails else "실패 " + str(fails)); sys.exit(bool(fails))

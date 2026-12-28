"""만들기 전 확인 시험 (중간본 56). 화면 없이 Api만 쓰고, AI는 이 파일의 가짜 답으로 바꾼다.
    python lab/109_precheck.py joins <컷 폴더>                 모든 이음에서 프로그램이 직접 확인한 것 (표)
    python lab/109_precheck.py ai 앞컷.mp4 뒤컷.mp4 시트.png [보낸 그림을 둘 폴더]   견주기 → 고르기 → 쓰기 → 다시 읽기 → 고치기"""
import json, os, shutil, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "app")); os.environ["NFC_SEAM_AUTO"] = "0"
from nfcedit.api import Api  # noqa: E402
from nfcedit import regen, regenscan  # noqa: E402
T = tempfile.mkdtemp(); fails = []


def ok(name, good, info=""):
    print(("통과 " if good else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not good: fails.append(name)


def must(r):
    if not r.get("ok"): raise SystemExit("멈춤: " + str(r))
    return r


def load(paths):
    api = Api(tempfile.mkdtemp(), notify=lambda e: None); must(api.import_media(paths))
    return api, api._ed.timeline.first("video").clips


if sys.argv[1] == "joins":
    fs = sorted(os.path.join(sys.argv[2], f) for f in os.listdir(sys.argv[2]) if f.endswith(".mp4"))
    api, cs = load(fs); slow = 0
    for a, b in zip(cs, cs[1:]):
        t = time.time(); v = must(api.order_open("link", [a.id, b.id]))["order"]; t = time.time() - t; slow = max(slow, t); must(api.order_look())
        api._order.set({"room": "keep"}); w = {x["id"]: x["say"] for x in api._order.pre()}
        print(f"{v['name']:<58} 처음 고른 자리: {'끼우기' if v['room'] == 'add' else '길이 유지'}  대사 잘림: {w.get('talk', '-')[-22:]:<24} 이미 이어짐: {'예' if 'joined' in w else '-'}  {t:.1f}초", flush=True)
        api.order_close()
    print(f"가장 오래 걸린 열기 {slow:.1f}초"); sys.exit()

A, B, SHEET = sys.argv[2:5]; KEEP = sys.argv[5] if len(sys.argv) > 5 else ""
api, cs = load([shutil.copy(p, os.path.join(T, n)) for p, n in ((A, "01_a.mp4"), (B, "02_b.mp4"))]); ids = [c.id for c in cs]
sent = []
MIC = {"kind": "prop", "say": "앞 컷의 마이크는 길쭉하고 뒤 컷의 마이크는 둥급니다.", "bad": "움직이는 동안 마이크 모양이 변할 수 있습니다.",
       "fixes": [{"label": "화면 밖으로 내보내기", "do": "길쭉한 마이크가 먼저 화면 오른쪽 밖으로 나가고, 둥근 마이크는 아래에서 따로 들어온다.", "en": "The long ribbed microphone leaves past the right edge of the frame in the first second and stays out. The round microphone enters separately from the bottom of the frame."},
                 {"label": "처음부터 가리기", "do": "카메라가 얼굴로 다가가 마이크가 보이지 않는다.", "en": "The framing tightens on his face, leaving the microphone outside the frame."}]}
MODE = {"scan": [MIC], "read": [{"hit": "He finishes his phrase", "why": "대사가 없는데 말을 마친다고 썼습니다.", "fix": "처음부터 입을 다물고 있다고 쓴다."}]}


def fake(task, text, images=(), max_tokens=800, system=None, ctx=None, parts=None, schema=None, feature=None, only=None):
    kind = "scan" if system == regenscan.SYS else "read" if system == regenscan.READ else "write"
    sent.append({"kind": kind, "text": "\n".join(p for p in parts if isinstance(p, str)), "imgs": [p[0] for p in parts if not isinstance(p, str)], "only": only})
    if kind == "scan": t = {"start": ["마이크"], "end": ["마이크"], "issues": MODE["scan"]}
    elif kind == "read": t = {"problems": MODE["read"]}
    else:
        fix = "다시 읽어 찾은 고칠 점" in sent[-1]["text"]
        t = {"prompt": regen.head(api._order.o) + "\n\nREFERENCES\nx\n\nTHE SHOT\nThe camera travels around him. " + ("His lips stay closed for the whole shot." if fix else "He finishes his phrase and closes his mouth.") + "\nThe long microphone leaves past the right edge of the frame.\n\nSOUND\nRoom tone. No spoken words.\n\n" + "\n".join(regen.TAIL), "about": "설명", "ask": [], "lines": []}
    return [{"who": "claude", "text": json.dumps(t, ensure_ascii=False), "usd": .05}]


api.ai_ask = fake; api.ai_why = lambda: None; api._settings["claude"] = dict(api._settings.get("claude") or {}, on=True); api.ai_use = lambda: "claude"
d = api._order
v = must(api.order_open("link", ids))["order"]
ok("말하는 도중에 잘리는 자리 → 처음부터 끼우기", v["room"] == "add" and v["room_by"] == "auto" and not v["pre"], v["place"])
v = must(api.order_set({"room": "keep"}))["order"]; ok("길이 유지로 바꾸면 대사 잘림을 알림", [x["id"] for x in v["pre"]] == ["talk"] and v["room_by"] == "user", v["pre"][0]["say"])
v = must(api.order_set({"skip": "talk"}))["order"]; ok("'그대로'를 누르면 사라짐", not v["pre"])
v = must(api.order_set({"room": "add"}))["order"]
must(api.order_attach("sheet", SHEET)); v = must(api.order_set({"prompt": "START FRAME: @[이미지 1](image_1) is the exact first frame.", "action": "카메라가 정면으로 돈다"}))["order"]
ok("쓰기 전에 견줄 것이 있음", v["ai"]["scan"] and not v["looked"] and v["ai"]["usd"] > v["ai"]["fix"], v["ai"])
r = must(api.order_scan()); v = r["order"]; s = sent[-1]
ok("견주기: 두 화면과 시트, 파일 이름 없음", s["kind"] == "scan" and len(s["imgs"]) == 3 and ".mp4" not in s["text"] and "시작 화면의 순간은 조용하다" in s["text"] and "끝 화면의 순간은 조용하다" in s["text"], s["text"].splitlines()[2])
if KEEP:
    os.makedirs(KEEP, exist_ok=True)
    for i, im in enumerate(s["imgs"]): open(os.path.join(KEEP, f"scan_{i}.jpg"), "wb").write(im)
ok("찾은 것과 해결 방법", len(v["scan"]) == 1 and v["scan"][0]["pick"] == 0 and len(v["scan"][0]["fixes"]) == 2 and v["looked"])
n = len(sent); must(api.order_scan()); ok("같은 화면이면 다시 묻지 않음", len(sent) == n)
r = must(api.order_ai()); v = r["order"]; w = [x for x in sent if x["kind"] == "write"]
ok("고른 방법이 쓰는 AI에게 감", "길쭉한 마이크가 먼저" in w[0]["text"] and "The long ribbed microphone" in w[0]["text"])
ok("옛 첨부 번호는 옛것으로 표시", "[원래 첨부 이미지 1] is the exact first frame" in w[0]["text"] and "@[" not in w[0]["text"])
ok("다시 읽고 고침", len(w) == 2 and "말을 마친다고" in w[1]["text"] and "stay closed" in v["text"] and any("1곳을 고쳤습니다" in c["t"] for c in v["check"]) and not [c for c in v["check"] if c["lv"] == "bad"], [c["t"] for c in v["check"] if c["lv"] != "ok"])
ok("쓴 돈을 모두 더함", abs(r["usd"] - .15) < 1e-6, r["usd"])
v = must(api.order_set({"fix": [0, 1]}))["order"]; ok("고른 방법을 바꾸면 다시 쓰라고 알림", any(c.get("again") for c in v["check"]) and api._order.unsure(), [c["t"] for c in v["check"] if c.get("again")])
v = must(api.order_set({"fix": [0, "own", "마이크를 아예 치운다"]}))["order"]; d._sync(); ok("직접 적기", regenscan.lines(d.o["fixes"]) == ["마이크를 아예 치운다"])
v = must(api.order_set({"fix": [0, -1]}))["order"]; d._sync(); ok("그대로 두기", regenscan.lines(d.o["fixes"]) == [] and "그대로 두기로 함" in regenscan.told(d.o["fixes"])[0])
v = must(api.order_set({"fix": [0, 0]}))["order"]; ok("되돌리면 알림이 사라짐", not any(c.get("again") for c in v["check"]))
v = must(api.order_set({"room": "keep"}))["order"]; ok("자리를 바꾸면 견준 것을 다시 하고 글도 다시 쓰라고 알림", v["ai"]["scan"] and not v["scan"] and any(c.get("again") and "넣을 자리" in c["t"] for c in v["check"]))
v = must(api.order_set({"room": "add"}))["order"]; ok("돌아오면 견준 것이 그대로", len(v["scan"]) == 1 and not v["ai"]["scan"])
must(api.order_base()); t = d.o["text"]; ok("기본 틀에도 들어감", "The long ribbed microphone leaves" in t)
must(api.order_back()); ok("이전 글로 돌아가면 다시 읽은 표시도", any("다시 읽고" in c["t"] for c in d.view()["check"]))
api.order_close(); v = must(api.order_open("link", ids))["order"]; ok("닫았다 열어도 그대로", len(v["scan"]) == 1 and v["room"] == "add" and any("다시 읽고" in c["t"] for c in v["check"]))
MODE["read"] = []; must(api.order_ai()); v = d.view(); ok("어긋난 곳이 없으면 프로그램 검사가 걸린 것만 고침", "stay closed" in v["text"], [c["t"] for c in v["check"] if "AI가" in c["t"]])
# 55에서 쓴 글이 있는 일감: 자리는 바꾸지 않고 알리기만, 바꾸면 다시 쓰라고
f = os.path.join(d._dir(), d.o["key"] + ".json"); api.order_close(); j = json.load(open(f, encoding="utf-8")); j = {k: v for k, v in j.items() if k not in ("room_by", "scan", "skip", "made", "review")}; j["room"] = "keep"; json.dump(j, open(f, "w", encoding="utf-8"), ensure_ascii=False)
v = must(api.order_open("link", ids))["order"]; ok("55의 일감: 자리는 그대로, 잘림을 알림", v["room"] == "keep" and [x["id"] for x in v["pre"]] == ["talk"] and not any(c.get("again") for c in v["check"]))
v = must(api.order_set({"room": "add"}))["order"]; ok("자리를 바꾸면 다시 쓰라고", any(c.get("again") for c in v["check"]))
# 53에서 넣은 시트 (정해진 글이 없음)
f = os.path.join(d._dir(), d.o["key"] + ".json"); api.order_close(); j = json.load(open(f, encoding="utf-8")); j["sheets"] = [{"path": SHEET, "name": "s.png", "who": ""}]; j.pop("adds"); json.dump(j, open(f, "w", encoding="utf-8"), ensure_ascii=False)
v = must(api.order_open("link", ids))["order"]; x = v["items"][-1]; ok("53의 시트도 칸이 채워짐", x["take"] == regen.ADD["sheet"][2] and x["leave"] == regen.ADD["sheet"][3], x["take"])
v = must(api.order_set({"add": [[0, "take", ""], [0, "leave", ""]]}))["order"]; d._sync(); ok("칸을 비워도 정해진 글이 들어감", "face, hair, clothing and equipment only" in regen.refs(d.o) and v["items"][-1]["std"][0] == regen.ADD["sheet"][2])
print("실패 " + ", ".join(fails) if fails else "모두 통과"); sys.exit(bool(fails))

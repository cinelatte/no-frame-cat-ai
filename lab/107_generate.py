"""Higgsfield 연결 시험 (중간본 55, 가짜 CLI — lab/fake_hf.py). 화면 없이 Api만 쓴다. 크레딧은 들지 않는다.
    python lab/107_generate.py 앞컷.mp4 뒤컷.mp4 시트.png 새영상1.mp4 새영상2.mp4 …"""
import http.server, json, os, shutil, sys, tempfile, threading, time, functools
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "app"))
T = tempfile.mkdtemp(); V = os.path.join(T, "web"); os.makedirs(V); fails = []
vids = [shutil.copy(p, os.path.join(V, f"r{i}.mp4")) for i, p in enumerate(sys.argv[4:])]
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=V)); threading.Thread(target=srv.serve_forever, daemon=True).start()
FAKE = os.path.join(T, "fake"); os.makedirs(FAKE)
os.environ.update(NFC_SEAM_AUTO="0", NFC_HF_CLI=sys.executable + "|" + os.path.join(HERE, "fake_hf.py"), NFC_FAKE_HF=FAKE, NFC_FAKE_HF_VIDEO="|".join(vids), NFC_FAKE_HF_PORT=str(srv.server_port), NFC_HF_EVERY="0.4", no_proxy="127.0.0.1")
from nfcedit.api import Api  # noqa: E402
from nfcedit import regen, takedesk  # noqa: E402


def ok(name, good, info=""):
    print(("통과 " if good else "실패 ") + name + (f" — {info}" if info != "" else ""), flush=True)
    if not good: fails.append(name)


def must(r):
    if not r.get("ok"): raise SystemExit("멈춤: " + str(r))
    return r


def mode(*m): open(os.path.join(FAKE, "mode.txt"), "w").write(",".join(m))
S = lambda: json.load(open(os.path.join(FAKE, "s.json"), encoding="utf-8"))  # noqa: E731
def until(fn, t=40):
    e = time.time() + t
    while time.time() < e:
        if fn(): return True
        time.sleep(.2)
    return False


told = []
A, B = (shutil.copy(p, os.path.join(T, n)) for p, n in zip(sys.argv[1:3], ("01_a.mp4", "02_b.mp4")))
api = Api(os.path.join(T, "data"), notify=told.append); must(api.import_media([A, B]))
api._ed.save(os.path.join(T, "영화.nfcp")); ids = [c.id for c in api._ed.timeline.first("video").clips]
# 연결 상태
mode("login"); h = must(api.hf_state())["hf"]; ok("로그인 안 됨", h["st"] == "login", h["why"])
must(api.hf_login()); ok("로그인 뒤 알림", until(lambda: any(e.get("login") for e in told)))
mode("workspace"); h = must(api.hf_state())["hf"]; ok("작업 공간 고르기", h["st"] == "workspace" and len(h["spaces"]) == 2, h["spaces"])
h = must(api.hf_space(h["spaces"][1]["id"]))["hf"]; ok("연결됨 · 크레딧", h["st"] == "ok" and h["credits"] == 4331.09 and "example" not in json.dumps(h), h)
# 비용 → 생성 4개 (두 번째는 거부)
must(api.order_open("link", ids)); must(api.order_attach("sheet", sys.argv[3])); must(api.order_base())
r = api.hf_start(1, 12); ok("비용을 보기 전에는 보낼 수 없음", not r["ok"], r["error"])
q = must(api.hf_quote())["quote"]; ok("비용표", (q["each"], q["balance"], q["max"]) == (12, 4331.09, 4), q)
args = [a for a in S()["log"] if a[:2] == ["generate", "cost"]][-1]; f = dict(zip(args[3::2], args[4::2]))
ok("보낸 항목", (f["--mode"], f["--extension_mode"], f["--duration"], f["--resolution"], f["--generate_audio"]) == ("video_extension", "forward", "4", "480p", "true") and args.count("--image-references") == 2 and args.count("--video-references") == 1)
ok("프롬프트는 여러 줄 그대로, 첨부는 <<<>>>로", f["--prompt"].count("\n") > 8 and "<<<video_1>>>" in f["--prompt"] and "@" not in f["--prompt"])
ok("올린 파일 이름은 영어", sorted(S()["up"].values()) == ["image2.png", "image3.png", "video1.mp4"], sorted(S()["up"].values()))
must(api.hf_quote()); ok("같은 첨부는 다시 올리지 않음", len(S()["up"]) == 3)
r = api.hf_start(4, 12); ok("합계가 다르면 보내지 않음", not r["ok"], r["error"])
must(api.order_set({"text": api._order.o["text"] + "\nHe looks ahead.", "how": "hand"})); r = api.hf_start(4, 48); ok("글을 고치면 비용을 다시 확인", not r["ok"] and "바뀌었습니다" in r["error"], r["error"])
must(api.hf_quote()); mode("nsfw2"); r = must(api.hf_start(4, 48)); ok("네 개 보냄", r["made"] == 4 and len(S()["jobs"]) == 4, r["made"])
r = api.hf_start(4, 48); ok("같은 비용표로 두 번 보낼 수 없음", not r["ok"] and len(S()["jobs"]) == 4, r["error"])
c = [t for t in api._tasks.view() if t["id"] == "hfgen"]; ok("진행 카드", c and c[0]["bubble"] == "Generating 0/4", c and c[0]["title"])
must(api.order_close()); ok("창을 닫아도 받음", until(lambda: not [x for x in api._takes._rows() if x["st"] == "run"]))
rows = api._takes._rows(); ok("세 개 완성, 한 개 거부와 이유", [x["st"] for x in rows].count("done") == 3 and any(x["st"] == "stop" and "거부" in x["why"] for x in rows), [(x["st"], x["why"]) for x in rows])
ok("완성 알림에 다시 여는 값", any(e.get("type") == "takes" and "3개가 완성" in (e.get("text") or "") and e.get("open") for e in told), [e["text"] for e in told if e.get("text")])
home = os.path.join(T, "영화_생성영상"); ok("프로젝트 옆 폴더에 저장", sorted(os.listdir(home)) == ["01_a - 02_b 사이 1.mp4", "01_a - 02_b 사이 3.mp4", "01_a - 02_b 사이 4.mp4"], sorted(os.listdir(home)))
# 고르고 이어 보기
o = must(api.order_open("link", ids))["order"]; ts = o["takes"]; ok("다시 열면 네 개가 보임", [t["n"] for t in ts] == [1, 2, 3, 4] and ts[0]["img"].startswith("data:image"))
o = must(api.take_look(ts[2]["id"]))["order"]; ok("재기만 해서는 고르지 않음", o["pick"] == "" and o["takes"][2]["look"], o["takes"][2]["look"])
o = must(api.take_pick(ts[0]["id"]))["order"]; ok("고르기", o["pick"] == ts[0]["id"] and "2.0초" in o["new"]["plan"], (o["takes"][0]["look"], o["new"]["plan"]))
p = must(api.take_play(ts[0]["id"])); ok("이어 보기: 앞 2초 + 새 영상 4초 + 뒤 2초", p["at"] == [2.0, 6.0] and abs(p["dur"] - 8) < .1 and p["src"].startswith("data:video/mp4;base64,"), (p["at"], p["dur"], len(p["src"]) // 1024))
import base64, subprocess  # noqa: E402
open(os.path.join(T, "play.mp4"), "wb").write(base64.b64decode(p["src"].split(",")[1])); shutil.copy(os.path.join(T, "play.mp4"), "/tmp/nfc_play.mp4")
j = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration,width,height", "-of", "json", os.path.join(T, "play.mp4")], capture_output=True, text=True).stdout
st = json.loads(j)["streams"]; ok("이어 보기 영상의 길이와 소리", {x["codec_type"] for x in st} == {"video", "audio"} and all(abs(float(x["duration"]) - 8) < .12 for x in st), [(x["codec_type"], x["duration"]) for x in st])
must(api.order_done()); ok("완료: 고른 것만 타임라인에, 나머지 파일은 그대로", len(api._ed.timeline.first("video").clips) == 3 and len(os.listdir(home)) == 3)
# 초안을 고화질로
mid = api._ed.timeline.first("video").clips[1].id; o = must(api.order_open("redo", [mid]))["order"]; t = o["takes"][0]
ok("넣은 컷을 다시 열면 만든 영상들이 그대로", o["mid"] and len(o["takes"]) == 4 and t["placed"] and t["draft"] and t["left"] >= 6)
mode("strict"); q = must(api.hf_quote_final(t["id"], "1080p"))["quote"]; ok("고화질 완성 비용 (CLI가 더 달라고 하면 처음 항목까지)", q["each"] == 64 and q["final"] and q["max"] == 1, q)
mode(); q = must(api.hf_quote_final(t["id"], "1080p"))["quote"]; a = [x for x in S()["log"] if x[:2] == ["generate", "cost"]][-1]; ok("초안 번호로 요청", "--draft_job_id" in a and a[a.index("--draft_job_id") + 1] == api._takes.row(t["id"])["job"])
must(api.hf_start(1, q["each"])); ok("고화질 완성", until(lambda: any(x.get("from") and x["st"] == "done" for x in api._takes._rows())))
o = must(api.order_view())["order"]; n = o["takes"][-1]; ok("다섯 번째로 나타나고 초안에는 표시", n["final"] and n["res"] == "1080p" and n["name"].endswith("5 고화질.mp4") and o["takes"][0]["hd"], n["name"])
must(api.take_pick(n["id"])); must(api.order_done()); by = api._ed.project.media_by_id(); v = api._ed.timeline.first("video").clips
ok("타임라인의 초안과 바뀜", len(v) == 3 and by[v[1].media].path.endswith("5 고화질.mp4"), os.path.basename(by[v[1].media].path))
# 문제들
must(api.order_open("redo", [v[1].id])); must(api.hf_quote()); jobs = len(S()["jobs"]); mode("poor"); r = api.hf_start(1, 12); ok("크레딧 부족", not r["ok"] and r["code"] == "credits" and not [x for x in api._takes._rows() if x["st"] == "run"], r["error"])
mode("net"); r = must(api.hf_start(2, 24)); L = [x for x in api._takes._rows() if x["st"] == "lost"]; ok("요청 뒤 답을 못 받으면 한 번만 보내고 알림", r["made"] == 0 and len(L) == 1 and "먼저 확인" in L[0]["why"], L and L[0]["why"])
r = api.hf_quote(); ok("인터넷 끊김", not r["ok"] and r["code"] == "net", r["error"])
mode(); must(api.order_set({"model": "kling"})); must(api.order_base()); r = api.hf_quote(); ok("CLI에 없는 모델", not r["ok"] and r["code"] == "missing" and "폴더에 모으기" in r["error"], r["error"])
must(api.order_set({"model": "seedance"})); must(api.order_base())
# 껐다 켜기
mode("slow"); must(api.hf_quote()); must(api.hf_start(1, 12)); must(api.order_close()); api._closed.set(); time.sleep(.6); mode()
s = S(); [j.update(wait=0) for j in s["jobs"].values()]; json.dump(s, open(os.path.join(FAKE, "s.json"), "w")); told2 = []
api2 = Api(os.path.join(T, "data"), notify=told2.append); ok("껐다 켜도 이어서 받음", until(lambda: any("완성" in (e.get("text") or "") for e in told2)), [e["text"] for e in told2 if e.get("text")])
raw = open(os.path.join(T, "data", "orders", "takes.json"), encoding="utf-8").read(); log = "".join(open(os.path.join(r_, f_), encoding="utf-8", errors="replace").read() for r_, _d, fs in os.walk(os.path.join(T, "data")) for f_ in fs if f_.endswith(".log"))
ok("기록에 이메일·프롬프트 없음", "example.com" not in raw + log and "REFERENCES" not in log)
ok("Kling 시작·끝 화면 항목", (lambda k: k[0] == "kling4_0" and "--start-image" in k and "--end-image" in k and "the start frame" in k[-1] and "@" not in k[-1] and "generate_audio" not in " ".join(k))(regen.cli_args(dict(kind="link", model="kling", before="cont", after="cont", sec=4, res="1080p", ratio="16:9", adds=[], sound=True, text="@이미지 1 — first. To @이미지 2."), {"@이미지 1": "u1", "@이미지 2": "u2"})))
api2._close(); srv.shutdown(); shutil.rmtree(T, ignore_errors=True); print("모두 통과" if not fails else "실패 " + str(fails)); os._exit(bool(fails))

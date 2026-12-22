"""① AI 컷 연결 검사와 다시 고치기 전 과정 (가짜 AI, 진짜 영상·진짜 이음매 계산).

    python lab/78_aiseam_flow.py fix|worse|clean|undo|limit|shot  [클립 번호들, 기본 12,13,14]
fix:   첫 자리를 '겹쳐 보임'이라고 답함 → 다른 방법으로 다시 고침 → 문제 없음, 둘째 자리는 문제 없음
worse: 첫 자리는 늘 문제라고 답하고 갈수록 심하다고 함 → 2번 다시 고친 뒤 처음 결과로 되돌림
undo:  다시 고치는 중에 되돌리기 → 손을 떼고 처리도 풀림
limit: 첫 답을 받은 뒤 한도에 닿음 → 확인하지 못한 다시 고치기는 남기지 않고 처음 결과로, 이유를 적음
shot:  다른 숏 + 선명도 맞춤, 문제라고 답해도 방법은 그대로
"""
import base64, json, logging, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcedit import aiapi, aiseam  # noqa: E402
MODE = sys.argv[1]
D = "/home/claude/nfc_set/clips"
ids = (sys.argv[2] if len(sys.argv) > 2 else ("12,13,14" if MODE == "fix" else "12,13")).split(",")
clips = [os.path.join(D, n) for i in ids for n in sorted(os.listdir(D)) if n.startswith(i)]
ev, lines, calls = [], [], []
data = tempfile.mkdtemp(prefix="nfc78_")
json.dump({"claude": {"on": True, "limit": 50.0, "notice": True}}, open(os.path.join(data, "editor_settings.json"), "w"))
api = Api(data, notify=ev.append)
h = logging.Handler(); h.emit = lambda r: (lines.append(r.getMessage()), print("   ", r.getMessage()[:230], flush=True) if "AI" in r.getMessage() or "적용" in r.getMessage() else None); api._log.addHandler(h)


class Mem:
    v = "sk-test-0000"
    def get(self): return self.v
    def set(self, k): self.v = k
    def delete(self): self.v = None


def iss(code, sev=2):
    return {"issues": [{"code": code, "t": [0], "where": "가운데 인물", "severity": sev, "sure": 0.8}], "note": ""}


def post(body, key, timeout):
    n = len(calls); c = body["messages"][0]["content"]
    calls.append({"model": body["model"], "img": [x["source"]["data"] for x in c if x["type"] == "image"], "txt": [x["text"] for x in c if x["type"] == "text"]})
    time.sleep(0.5)
    ans = {"issues": [], "note": ""}
    if MODE == "fix" and n == 0: ans = iss("double")
    if MODE == "undo": ans = iss("double")
    if MODE == "worse": ans = iss("double", 2 if n == 0 else 3)
    if MODE == "shot": ans = iss("double")
    if MODE == "limit" and n == 0: ans = iss("double")
    if MODE == "limit": api.ai("claude")._s["limit"] = 0.0          # 첫 답을 받은 뒤 한도에 닿음
    return {"content": [{"type": "text", "text": json.dumps(ans)}], "usage": {"input_tokens": 9500, "output_tokens": 300}, "stop_reason": "end_turn"}


api._ai_objs["claude"] = aiapi.AI("claude", data, api._settings["claude"], api._save_settings, lambda: api._cache, api._log,
                                  keys=aiapi.KeyStore(Mem()), post=post, get_list=lambda k: {"data": []}, on_stat=api._ai_changed)
t0 = time.time()
api.import_media(clips)
while time.time() - t0 < 600 and not any(e.get("type") == "seam_table" for e in ev):
    time.sleep(0.5)
rows = api.seam_table()["rows"]
kind = "shot" if MODE == "shot" else "cont"
pick = [{"left": r["left"], "right": r["right"], "kind": kind, "color": kind == "cont", "sharp": MODE == "shot" or bool(r.get("sharp")),
         "still": {s: "keep" for s in r["still"]} if kind == "shot" else {}} for r in rows]
t1 = time.time(); print(f"준비 {t1 - t0:.0f}초 · {len(rows)}곳", flush=True)
api.seam_confirm(pick)
eye, undone = api._seams.eye, False
idle = 0
while time.time() - t1 < 1500 and idle < 6:
    time.sleep(0.5)
    if MODE == "undo" and not undone and any("다시 고침" in x for x in lines):
        undone = True; print("   >>> 되돌리기", api.undo().get("did"), flush=True)
    s = api._seams
    idle = 0 if (s.go or s.busy or s.sharp_wait or eye.want or api._q.pending()) else idle + 1
print(f"끝 {time.time() - t1:.0f}초 · AI 요청 {len(calls)}번 · 모델 {sorted({c['model'] for c in calls})}", flush=True)
for r in api.seam_table(True)["rows"]:
    print(" ", r["names"], "|", r["state"], "|", r["ai"], "| 작업 중" if r["busy"] else "")
print("알림:", [e["text"] for e in ev if e.get("type") in ("aiseam", "error", "seam_fail")])
print("되돌리기 목록:", api._ed.history.undo_label, len(api._ed.history._past))
out = os.environ.get("OUT")
if out:
    os.makedirs(out, exist_ok=True)
    for i, c in enumerate(calls):
        for k, d in enumerate(c["img"]):
            open(os.path.join(out, f"{i}_{k:02d}.jpg"), "wb").write(base64.b64decode(d))
    json.dump([c["txt"] for c in calls], open(os.path.join(out, "txt.json"), "w"), ensure_ascii=False, indent=1)
if MODE != "undo":
    n = len(api._ed.history._past); api.undo(); print("되돌리기 한 번 뒤 남은 처리:", sum(1 for s in api._ed.timeline.seams if s.kind == "nfc"), f"({n}→{len(api._ed.history._past)})")
api._close()

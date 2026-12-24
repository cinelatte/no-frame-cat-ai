"""중간본 51: 컷 두 개를 불러와 체크리스트를 T초 보고 '이대로 작업'을 누르면 얼마나 기다리는지, 결과가 같은지.
    python lab/102_pretrial.py "앞.mp4|뒤.mp4" [보는 시간 T=0] [none|play|color] [자료 폴더(다시 쓰기)]
none: 그대로 · play: 보는 동안 재생 중 · color: 색 맞춤을 끄고 작업(미리 한 것과 다르게 고름)"""
import json, logging, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfcedit.api import Api  # noqa: E402
T = float(sys.argv[2]) if len(sys.argv) > 2 else 0
HOW = sys.argv[3] if len(sys.argv) > 3 else "none"
ev, lines, t0 = [], [], time.time()
api = Api(sys.argv[4] if len(sys.argv) > 4 else tempfile.mkdtemp(prefix="nfc102_"), notify=ev.append)
h = logging.Handler(); h.emit = lambda r: lines.append((time.time() - t0, r.getMessage())); api._log.addHandler(h)
r = api.import_media(sys.argv[1].split("|"))
assert r["ok"], r
while time.time() - t0 < 400 and not any(e.get("type") == "seam_table" for e in ev): time.sleep(.05)
print(f"체크리스트 뜸 {time.time() - t0:.1f}초", flush=True)
api.playing = HOW == "play"
time.sleep(T)
pre = getattr(api._seams, "pre", None)
print("미리 시험:", "하는 중" if pre else "끝남" if getattr(api._seams, "pre_done", None) else "안 함", flush=True)
rows = api.seam_table()["rows"]; t1 = time.time()
api.seam_confirm([{"left": x["left"], "right": x["right"], "kind": x["kind"], "color": bool(x["color"]) and HOW != "color", "sharp": bool(x.get("sharp")), "still": {s: "keep" for s in x["still"]}} for x in rows])
S = api._seams
while time.time() - t1 < 900 and (S.go or S.busy or S.analyzing or not api._ed.timeline.seams): time.sleep(.05)
print(f"이대로 작업 → 적용 {time.time() - t1:.1f}초", flush=True)
for s in api._ed.timeline.seams:
    print("결과", json.dumps({"method": s.p.get("method"), "a_end": s.p.get("a_end"), "b_start": s.p.get("b_start"), "pre": s.pre, "post": s.post, "opts": s.p.get("aopts")}))
for t, x in lines:
    if "분석" in x or "점수" in x or "해 둔" in x or "미리" in x: print(f"{t:6.1f} {x[:190]}")
api._close()

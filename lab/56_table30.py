"""영화 컷 31개(컷 연결 30곳)를 순서대로 불러와 새 흐름을 끝까지 돌린다:
가벼운 분석 → 컷 체크리스트 → (정답대로 고른 것으로) 확인 → 이어짐만 방법 시험 → 결과를 정답과 견줌.
python3 lab/56_table30.py [/clips 폴더] [--kinds-only]"""
import os, sys, json, time, tempfile, logging
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit.api import Api  # noqa: E402
from nfcedit import seamfit  # noqa: E402
D = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "/home/claude/nfc_set/clips"
KINDS_ONLY = "--kinds-only" in sys.argv
TRUTH = json.load(open(os.path.join(os.path.dirname(__file__), "truth30.json")))
F = 29400000
clips = [os.path.join(D, c) for c in sorted(os.listdir(D))]
ev, lines = [], []
api = Api(tempfile.mkdtemp(prefix="nfc30_"), notify=ev.append)
h = logging.Handler(); h.emit = lambda r: lines.append(r.getMessage()); api._log.addHandler(h)
t0 = time.time()
api.import_media(clips)
print(f"불러오기 {time.time() - t0:.1f}초", flush=True)
while time.time() - t0 < 1800:
    if any(e.get("type") == "seam_table" for e in ev):
        break
    time.sleep(1)
t1 = time.time()
tab = api.seam_table()["rows"]
print(f"컷 체크리스트 {len(tab)}곳 · 분석 끝까지 {t1 - t0:.0f}초", flush=True)
ok = 0; pick = []
for i, r in enumerate(tab):
    k = f"{i + 1:02d}"; want = TRUTH[k]
    good = r["kind"] == want; ok += good
    st = {s: v["sec"] for s, v in r["still"].items()}
    print(f"  {k} {r['names'][0][:-9]} → {r['names'][1][:-9]}: {r['kind']}{' ❓' if r['amb'] else ''} (정답 {want} {'맞음' if good else '다름'}) "
          f"색 {'켬' if r['color'] else '끔'} 선명도 {'켬' if r.get('sharp') else '끔'} {(r.get('sharp_info') or {}).get('by', '')} {(r.get('sharp_info') or {}).get('gain', '')} 정지 {st or '없음'}")
    pick.append({"left": r["left"], "right": r["right"], "kind": want, "color": want == "cont", "sharp": bool(r.get("sharp")),
                 "still": {s: ("cut" if k == "15" else "keep") for s in r["still"]}})
print(f"판단 맞음 {ok}/{len(tab)}", flush=True)
if KINDS_ONLY:
    api._close(); sys.exit()
api.seam_confirm(pick)
t2 = time.time()
while time.time() - t2 < 9000:
    tl = api._ed.timeline
    left = sum(1 for p in pick if not any(s.left == p["left"] and s.right == p["right"] and s.kind == "nfc" for s in tl.seams))
    if not left and not api._seams.go and not api._seams.busy and not api._seams.sharp_wait:
        break
    time.sleep(2)
print(f"작업 끝 {time.time() - t2:.0f}초 (남은 자리 {left})", flush=True)
tl = api._ed.timeline
for i, p in enumerate(pick):
    s = next((x for x in tl.seams if x.left == p["left"] and x.right == p["right"] and x.kind == "nfc"), None)
    k = f"{i + 1:02d}"
    if not s:
        print(f"  {k}: 처리 없음"); continue
    c = s.p.get("cand") or {}
    _, bc = tl.find(p["right"])
    mfx = next((x for x in bc.fx if x.id == "seammatch"), None)
    mtxt = f" 맞춤(색 {mfx.p.get('strength')} 선명도 {mfx.p.get('sharp')}{' 서서히' if mfx.p.get('ramp') else ''})" if mfx else ""
    print(f"  {k}: {s.p.get('method')} 앞 끝 {s.p['a_end'] // F}장 뒤 시작 {s.p['b_start'] // F}장 처리 {s.pre // F}/{s.post // F}"
          f" 보정 {seamfit.describe(s.p.get('fit')) or '없음'} 검사 {(s.info or {}).get('check', {}).get('ratio', '-')}"
          f"{mtxt}{' 원본대로: ' + s.p['fail'][:60] if s.p.get('fail') else ''}")
for line in lines:
    if "자동 적용 안 함" in line or "실패" in line or "못 함" in line or "선명도 맞춤 " in line:
        print("  기록:", line[:200])
api._close()

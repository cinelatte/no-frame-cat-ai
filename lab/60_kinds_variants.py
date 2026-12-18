"""가벼운 판단만 빠르게: 원본·변형본 폴더마다 컷 연결 30곳 판단을 정답과 견준다.
python3 lab/60_kinds_variants.py base lowcon letterbox ..."""
import os, sys, json, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit import seamkind as sk  # noqa: E402
from nfcedit.media import tools  # noqa: E402
ff, fp = tools()
T = json.load(open(os.path.join(os.path.dirname(__file__), "truth30.json")))


def dur(p):
    return float(subprocess.run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                                capture_output=True, text=True).stdout)


for s in sys.argv[1:]:
    D = "/home/claude/nfc_set/clips" if s == "base" else f"/home/claude/nfc_var/{s}"
    C = sorted(os.listdir(D)); bad, amb = [], []
    for i in range(30):
        pa, pb = os.path.join(D, C[i]), os.path.join(D, C[i + 1]); k = f"{i + 1:02d}"
        r = sk.survey(ff, pa, dur(pa), pb, 0.0)
        if r["kind"] != T[k]:
            bad.append(f"{k}:{r['kind']}({r.get('match')})")
        if r.get("amb"):
            amb.append(f"{k}({r.get('match')})")
    print(f"[{s}] 맞음 {30 - len(bad)}/30 · 다름 {bad or '없음'} · 애매 {amb or '없음'}", flush=True)

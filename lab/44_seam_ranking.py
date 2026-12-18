"""컷 연결 하나를 편집기와 똑같이 분석·시험해서 방법별 점수 순위를 보여 준다.
python3 lab/44_seam_ranking.py A.mp4 B.mp4"""
import logging, os, sys, tempfile, time, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from nfcedit import seamwork as sw
from nfcedit.seams import SeamDesk
from nfc import io as nio
from nfcore.time import TPS
sw.setup(ffmpeg="ffmpeg", ffprobe="ffprobe")
logging.basicConfig(level=logging.INFO, format="%(message)s")
api = types.SimpleNamespace(_cache=tempfile.mkdtemp(), _log=logging.getLogger("x"))
desk = SeamDesk.__new__(SeamDesk)
desk.api, desk.rife = api, False
ctx = types.SimpleNamespace(progress=lambda *a, **k: None, check=lambda: None)
a, b = sys.argv[1:3]
ia, ib = nio.probe(a), nio.probe(b)
ra = [0, sw.conform_frames(a) * sw.FRAME]; rb = [0, sw.conform_frames(b) * sw.FRAME]
t = time.time()
sj = sw.SeamJob(a, ra, b, rb)
res = sj.analyze()
t1 = time.time()
data = {"cands": res["cands"], "kind": res["kind"], "raw": [sw._clean(c) for c in sj._raw]}
vs = desk._trials(sj, data, ra, rb, ctx)
print(f"== {os.path.basename(a)} + {os.path.basename(b)}: 분석 {t1 - t:.1f}초, 시험 {time.time() - t1:.1f}초")
print("   후보:", [(c["kind"], c.get("a"), c.get("b"), c.get("grade")) for c in res["cands"]], "종류:", res["kind"].get("hardcut"))
for m in SeamDesk._ranking(vs, res['kind']):
    print(f"   {'추천' if m['best'] else '    '} {m['label']:<18} 점수 {m['score']:6.2f}  {m['why']}")

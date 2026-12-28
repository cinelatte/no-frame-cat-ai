"""연결 컷 생성가 꺼낸 첨부 파일이 타임라인 화면과 같은지, 여러 컷에서 (중간본 53). 화면 없이 Api만 쓴다.
    python lab/105_order_files.py <컷 폴더> [몇 컷마다]"""
import glob, os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from nfcedit.api import Api
from nfcore.time import TPS
fs, step = sorted(glob.glob(os.path.join(sys.argv[1], "*.mp4"))), int(sys.argv[2]) if len(sys.argv) > 2 else 1
os.environ["NFC_SEAM_AUTO"] = "0"
w = tempfile.mkdtemp(); src = os.path.join(w, "컷"); os.makedirs(src)
for f in fs:
    os.symlink(os.path.realpath(f), os.path.join(src, os.path.basename(f)))
api = Api(os.path.join(w, "data")); api.import_media([os.path.join(src, os.path.basename(f)) for f in fs])
tr = lambda: next(t for t in api._ed.timeline.tracks if t.kind == "video").clips           # noqa: E731
bad, n, t0 = [], 0, time.time()
cs = list(tr())
for i, c in enumerate(cs):
    if i % step:
        continue
    r = api.order_open("redo", [c.id]); assert r["ok"], r
    for vals in ({"model": "seedance"}, {"model": "kling", "after": "cont"}):
        v = api.order_set(vals); assert v["ok"], v
        api.order_base(); m = api.order_make(); assert m["ok"], m
        for x in m["files"]:
            n += 1
            if not x["ok"]:
                bad.append((i + 1, vals["model"], x))
    o = api._order.view()
    print(f"{i + 1:02d} 앞 {o['before']:5s} 뒤 {o['auto'][1]:5s} 장면 바뀜 {api._order.o['cuts']} · {o['sec']}초", flush=True)
    shutil.rmtree(m["folder"], ignore_errors=True)
print(f"첨부 {n}개 · 다름 {len(bad)} · {time.time() - t0:.0f}초", *bad, sep="\n")
api._close(); shutil.rmtree(w, ignore_errors=True); sys.exit(bool(bad))

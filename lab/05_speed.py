import sys, time
sys.path.insert(0, "app")
from nfc.io import FrameSource
from nfc import candidates as C
a = FrameSource(sys.argv[1]); b = FrameSource(sys.argv[2])
t = time.time(); A = [C._small(a.get(n)) for n in range(240, 300)]; B = [C._small(b.get(n)) for n in range(0, 61)]
print("read %.1fs" % (time.time() - t))
for keep in (None, C.KEEP):
    t = time.time(); pos, res, mot = C.cost_matrix(A, B, keep=keep); cands, _ = C.pick(pos, res, mot)
    print(f"keep={keep}: {time.time()-t:.1f}s", [(240 + c['i'], c['j'], c['score'], c['grade']) for c in cands])
t = time.time(); print(C.find(a, b, 241, 299, 59)[:2], "%.1fs" % (time.time() - t))

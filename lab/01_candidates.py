import sys, time, numpy as np
sys.path.insert(0, "app")
from nfc.io import read_frames
from nfc.candidates import cost_matrix, pick, SMALL
A_PATH, B_PATH = sys.argv[1], sys.argv[2]
TAIL, HEAD = 60, 61
t=time.time()
A = read_frames(A_PATH, 300-TAIL, TAIL, SMALL)
B = read_frames(B_PATH, 0, HEAD, SMALL)
pos,res,mot = cost_matrix(A,B)
print("time %.1fs"%(time.time()-t))
np.savez("/home/claude/work/cost.npz",pos=pos,res=res,mot=mot)
cands,total = pick(pos,res,mot)
for c in cands:
    print(f"A cut at {300-TAIL+c['i']}, B starts {c['j']+1} | {c}")
np.set_printoptions(precision=1, linewidth=250, suppress=True)
print("A=299 row pos:", pos[-1, ::3]); print("A=299 row mot:", mot[-1, ::3]); print("A=299 row res:", res[-1, ::3])
print("B=0 col pos:", pos[1::3, 0]); print("B=0 col mot:", mot[1::3,0])

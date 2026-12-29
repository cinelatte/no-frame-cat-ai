import sys,json,numpy as np,cv2,glob
"""정답 자와 다른 방법으로 다시 보기: 이음 근처에서 움직임이 앞뒤와 달라지는 크기 (1080p 픽셀)."""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import combine as C
m=json.load(open(''+HERE+'/mix.json')); u=[C.NAMES.index(x) for x in m['use']]; w=np.array(m['w'])
def fl(a,b): return cv2.calcOpticalFlowFarneback(a,b,None,.5,4,25,3,7,1.5,0)
crops=[]
for n in "12_2_0 12_2_1 13_2_1 14_2_1 16_2_1 17_2_0 17_2_1 17_2_2 18_2_0 20_2_0 22_2_2 11_2_2".split():
    j=json.load(open(f'/home/claude/bt/duelF/{n}.json')); R=j['rows']; Z=np.load(f'/home/claude/bt/duelF/{n}.npz')
    for v in R: v['f']=C.feat(v)
    out=[]
    for lab,v in (('57',C.pick57(R)),('새',C.by(w,u)(R))):
        f=Z[str(v['id'])]; c=v['cut']; F={i:fl(f[i-1],f[i]) for i in range(max(1,c-16),min(len(f),c+12))}; g=[]
        for i in F:
            if i-1 in F and i+1 in F: g.append((float(np.percentile(np.linalg.norm(F[i]-(F[i-1]+F[i+1])/2,axis=2),90)),i-c))
        g.sort(reverse=True); med=np.median([x for x,_ in g]); out.append(f"{lab} {v['key']:8} 갑작스런 움직임 {g[0][0]*4:.1f}px@{g[0][1]:+d} (평소 {med*4:.1f}) 두겹 {(v['ghost'] or {}).get('area')} E{v['awk_e']} J{v['awk_j']}")
    print(n,' | '.join(out))

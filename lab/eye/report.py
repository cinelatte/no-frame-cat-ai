import sys,json,numpy as np,glob,time
"""B 시험 마지막 비교: 57 · 눈 모델 · 새 식 · 두 겹 막기 · 확실할 때만. 자료 자리는 작업 공간의 /home/claude/bt (저장소에는 없음)."""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import combine as C
from duel_eye import load,eye
m=json.load(open(''+HERE+'/mix.json')); u=[C.NAMES.index(x) for x in m['use']]; w=np.array(m['w']); mix=C.by(w,u)
gone=lambda v:(v.get('ghost') or {}).get('area',0)>=4
def guard(R): q=[v for v in R if not gone(v)]; return mix(q or R)
def safe(R):                                     # 57이 고른 것을 지키되, 새 식이 훨씬 낫다고 할 때만 바꾼다
    a=C.pick57(R); b=guard(R); s=lambda v: float(np.array(v['f'])[u]@w); return b if s(a)-s(b)>1.0 else a
ey=lambda R:min(R,key=lambda v:v['eye'])
for D in ('duelT','duel','duelF'):
    K=[]
    for p in sorted(glob.glob(f'/home/claude/bt/{D}/*.json')):
        j=json.load(open(p)); R=j['rows']
        if j['hard'] or len(R)<2: continue
        for v in R: v['f']=C.feat(v); v['cost']=max(.5,v['awk'])
        K.append(j)
    a=C.score(K,C.pick57); r=np.random.default_rng(0)
    for n,f in (('57',C.pick57),('눈',ey),('새 식',mix),('새 식+두 겹 막기',guard),('확실할 때만',safe)):
        x=C.score(K,f); d=a-x; bs=[d[r.integers(0,len(d),len(d))].mean() for _ in range(3000)]; gh=sum(gone(f(j['rows'])) for j in K); print(D,len(K),n,round(x.mean(),3),'눈에 띔',int((x>1).sum()),'나음',int((d>.1).sum()),'나쁨',int((d<-.1).sum()),'95%',np.round(np.percentile(bs,[2.5,97.5]),2),'두 겹',gh)
RL='/home/claude/bt/real'; R=json.load(open(RL+'/real.json')); L=json.load(open(RL+'/labels.json')); net=load('/home/claude/bt/eyeB-1.pt'); A=[]; t=0;nn=0
for s in sorted(map(int,L)):
    if s<3: continue
    q=[x for x in R if x['seam']==s]
    for x in q:
        f=np.load(f"{RL}/{s:02d}_{x['id']}.npy"); z=(x['cut']-x['pre'],x['cut']+x['post']); x['eye']=eye(net,f,x['cut'],*z); t0=time.time(); x['local']=C.local(f,x['cut'],*z); t+=time.time()-t0; nn+=1; x['lab']=L[str(s)][x['id']]; x['f']=C.feat(x)
    a=min(q,key=lambda x:x['rank57']); S=lambda v: float(np.array(v['f'])[u]@w); g=min([x for x in q if not gone(x)] or q,key=S); sf=g if S(a)-S(g)>1 else a
    A.append((a['lab'],min(q,key=lambda x:x['eye'])['lab'],min(q,key=S)['lab'],g['lab'],sf['lab'],min(x['lab'] for x in q)))
print('진짜 10곳: 57 눈 새식 막기 확실할때만 최선',np.mean(A,0)); print('국소 튐 재는 시간/후보',round(t/nn,2),'초')

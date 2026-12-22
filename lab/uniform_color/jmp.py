import cv2,numpy as np,glob
O="/home/claude/nfc_set/clips/"; N="/home/claude/군복 카키 보정/"
def rd(p):
    c=cv2.VideoCapture(p); r=[]
    while True:
        k,f=c.read()
        if not k: return r
        r.append(cv2.resize(f,(960,540),interpolation=cv2.INTER_AREA))
rows=[]
for nn,s in (("12",27),("13",31),("11",59),("23",33)):
    a=glob.glob(O+nn+"_*.mp4")[0]; b=N+a.split("/")[-1][3:-4]+"_khaki.mp4"
    A,B=rd(a),rd(b)
    # 보정량(결과-원본)의 장면간 변화: 원본 움직임을 뺀 보정만의 깜빡임
    D=[(y.astype(np.int16)-x).astype(np.float32) for x,y in zip(A,B)]
    m=[np.abs(d).max(2)>4 for d in D]
    oj=[]; dj=[]; ar=[q.mean()*100 for q in m]
    for i in range(1,len(D)):
        q=m[i]&m[i-1]
        oj.append(np.linalg.norm(A[i][q].mean(0)-A[i-1][q].mean(0)) if q.sum()>50 else 0)
        dj.append(np.linalg.norm(D[i][q].mean(0)-D[i-1][q].mean(0)) if q.sum()>50 else 0)
    t=np.argsort(dj)[::-1][:4]
    print(nn,"보정량 튐 상위",[(int(i)+1,round(float(dj[i]),2),"원본",round(float(oj[i]),2),"면적%% %.1f→%.1f"%(ar[i],ar[i+1])) for i in t],"가운데값 %.2f"%np.median(dj))
    for X in (A,B): rows.append(np.hstack([cv2.resize(X[i],(480,270)) for i in (s-2,s-1,s,s+1,s+2)]))
a=rd(N+"scene10_cut2-1_1080_khaki.mp4")[-1]; b=rd(N+"scene10_Cut2-2_1080_khaki.mp4")[0]
c=rd(O+"23_scene10_cut2-1_1080.mp4")[-1]; d=rd(O+"24_scene10_Cut2-2_1080.mp4")[0]
cv2.imwrite("J.jpg",np.vstack(rows)); cv2.imwrite("K.png",np.vstack([np.hstack([c,d]),np.hstack([a,b])]))

import sys,glob,os,pickle,subprocess,json,cv2,numpy as np
from scipy.ndimage import median_filter,gaussian_filter1d
cv2.setNumThreads(1)
CL="/home/claude/nfc_set/clips/"; W,H=1920,1080
FF="/tmp/ff91/ffmpeg-n9.1-latest-linux64-gpl-9.1/bin/ffmpeg"
OV=[10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109]
BROW=[70,63,105,66,107,336,296,334,293,300]
JAW=[132,58,172,136,150,149,176,148,152,377,400,378,379,365,397,288,361]
path=lambda nn:glob.glob(CL+nn+"_*")[0]
ten=lambda nn:int(nn)>=22
ss=lambda x,a,b:(lambda t:t*t*(3-2*t))(np.clip((x-a)/(b-a),0,1))
def frames(nn,start=0,n=None):
    t=ten(nn); pf="yuv420p10le" if t else "yuv420p"; dt=np.uint16 if t else np.uint8; sz=W*H*3//2
    p=subprocess.Popen([FF,"-v","error","-i",path(nn),"-vf",f"select=gte(n\\,{start})","-fps_mode","passthrough","-pix_fmt",pf,"-f","rawvideo","-"],stdout=subprocess.PIPE)
    k=0
    while n is None or k<n:
        b=p.stdout.read(sz*(2 if t else 1))
        if len(b)<sz: break
        a=np.frombuffer(b,dt); k+=1
        yield a[:W*H].reshape(H,W),a[W*H:W*H*5//4].reshape(H//2,W//2),a[W*H*5//4:].reshape(H//2,W//2)
    p.kill()
KR,KB=.2126,.0722; KG=1-KR-KB
def to_rgb(y,u,v,t):
    s=1023. if t else 255.; m=4. if t else 1.
    Y=(y.astype(np.float32)-16*m)/(219*m); U=(u.astype(np.float32)-128*m)/(224*m); V=(v.astype(np.float32)-128*m)/(224*m)
    U,V=[cv2.resize(c,(W,H),interpolation=cv2.INTER_LINEAR) for c in (U,V)]
    R=Y+2*(1-KR)*V; B=Y+2*(1-KB)*U; G=(Y-KR*R-KB*B)/KG
    return np.clip(cv2.merge([R,G,B]),0,1)
def gf(I,p,r,e):
    m=lambda x:cv2.boxFilter(x,-1,(2*r+1,)*2); mi,mp=m(I),m(p); a=(m(I*p)-mi*mp)/(m(I*I)-mi*mi+e); return np.clip(m(a)*I+m(mp-a*mi),0,1)
def load_faces(nn,N):
    """얼굴마다 이어 붙이고 빠진 프레임은 채우고 흔들림을 줄인다 → [(처음,끝,점들[n,468,2])]"""
    F=pickle.load(open(f"/tmp/ol/f{nn}.pkl","rb")); tr=[]
    for i,fs in enumerate(F):
        for L in fs:
            c,s=L.mean(0),np.ptp(L,0).max()
            best=next((t for t in tr if i-t["i"][-1]<=6 and np.hypot(*(t["L"][-1].mean(0)-c))<.5*s),None)
            if best is None: best={"i":[],"L":[]}; tr.append(best)
            best["i"].append(i); best["L"].append(L)
    out=[]
    for t in tr:
        if len(t["i"])<5: continue
        i=np.array(t["i"]); L=np.stack(t["L"]).reshape(len(i),-1); a=np.arange(i[0],i[-1]+1)
        X=np.stack([np.interp(a,i,L[:,k]) for k in range(L.shape[1])],1); X=median_filter(X,size=(5,1),mode="nearest"); X=gaussian_filter1d(X,1.2,axis=0,mode="nearest")
        lo,hi=(0 if i[0]<=6 else i[0]),(N-1 if N-1-i[-1]<=6 else i[-1])
        tail=[]
        if hi==i[-1] and hi<N-1 and X[-1][::2].max()>W-60:        # 화면 옆으로 나가는 얼굴: 끝 움직임을 이어서
            fr=[f[0] for f in frames(nn,int(i[-1]),70)]; G=[np.clip((f/(4 if ten(nn) else 1)).astype(np.float32)*2.2,0,255).astype(np.uint8) for f in fr]; P=X[-1].reshape(468,2).copy()
            for e in range(1,len(G)):
                x0,y0=P.min(0); fw_,fh_=np.ptp(P,0); a0,b0,b1=int(max(0,x0-.45*fw_)),int(max(0,y0-.6*fh_)),int(min(H,y0+1.3*fh_))
                if x0>W-2 or hi+1>N-1: break
                mk=np.zeros((H,W),np.uint8); mk[b0:b1,a0:]=255; g=cv2.goodFeaturesToTrack(G[e-1],200,.01,6,mask=mk)
                if g is not None and len(g)>8:
                    n,st_,_=cv2.calcOpticalFlowPyrLK(G[e-1],G[e],g,None,winSize=(31,31),maxLevel=4); ok=st_[:,0]==1; M,_=cv2.estimateAffinePartial2D(g[ok],n[ok],ransacReprojThreshold=2)
                    if M is not None: P=(P@M[:,:2].T+M[:,2]).astype(np.float32)
                tail.append(P.reshape(-1).copy()); hi+=1
            i=np.append(i,hi) if tail else i
        if tail: X=np.concatenate([X,np.stack(tail)])
        X=np.concatenate([np.repeat(X[:1],i[0]-lo,0),X,np.repeat(X[-1:],hi-i[-1],0)]); out.append((lo,hi,X.reshape(len(X),468,2)))
    return out
NS=48
def brim(Ls,L):
    """모자챙 아래선: 얼굴 위쪽(윤곽 꼭대기 ~ 눈썹)에서 밝은 챙 → 어두운 그늘로 바뀌는 선 (0=윤곽 위 여유, 1=눈썹)"""
    br=L[BROW]; x0,x1=L[OV][:,0].min(),L[OV][:,0].max(); top=L[OV][:,1].min(); fh=np.ptp(L[OV][:,1])
    xs=np.linspace(x0,x1,NS); o=np.argsort(br[:,0]); by=np.interp(xs,br[o,0],br[o,1])-.015*fh; ty=np.full(NS,top-.05*fh)
    T=40; ys=ty+(by-ty)*np.linspace(0,1,T)[:,None]
    P=cv2.remap(Ls,np.repeat(xs[None],T,0).astype(np.float32),ys.astype(np.float32),cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    P=cv2.GaussianBlur(P,(3,3),0); g=np.zeros_like(P); g[2:-2]=P[:-4]-P[4:]                     # 위가 밝고 아래가 어두움
    c=-g/(P.mean()+2); D=c.copy(); bk=np.zeros(c.shape,int)
    for j in range(1,NS):
        for i in range(T):
            a,b=max(0,i-2),min(T,i+3); k=a+int(np.argmin(D[a:b,j-1]+.06*abs(np.arange(a,b)-i))); D[i,j]+=D[k,j-1]+.06*abs(k-i); bk[i,j]=k
    i=int(np.argmin(D[:,-1])); r=[i]
    for j in range(NS-1,0,-1): i=bk[i,j]; r.append(i)
    return np.array(r[::-1])/(T-1)
def face_zone(L,bl):
    """얼굴·목 자리 (1 = 바꾸지 않음), 부드러운 둘레"""
    ov=L[OV]; x0,x1=ov[:,0].min(),ov[:,0].max(); top=ov[:,1].min(); fh,fw=np.ptp(ov[:,1]),x1-x0
    br=L[BROW]; xs=np.linspace(x0,x1,NS); o=np.argsort(br[:,0]); by=np.interp(xs,br[o,0],br[o,1])-.015*fh; ty=top-.05*fh
    line=np.stack([xs,ty+(by-ty)*bl+.024*fh],1)
    k=8; Z=np.zeros((H,W),np.uint8); q=lambda p:np.round(p*k).astype(np.int32)
    c=ov.mean(0); cv2.fillPoly(Z,[q(c+(ov-c)*[1.02,1.0])],255,cv2.LINE_AA,3)
    cut=np.concatenate([line,[[x1+fw,line[-1,1]],[x1+fw,-4000],[x0-fw,-4000],[x0-fw,line[0,1]]]]); cv2.fillPoly(Z,[q(cut)],0,cv2.LINE_AA,3)
    jw=L[JAW]; cx=jw[:,0].mean(); lo=jw.copy(); r=(L[1,0]-L[234,0])/max(1,L[454,0]-L[234,0])        # 고개를 돌린 쪽은 귀덮개가 턱에 붙고, 반대쪽은 목이 보인다
    kl,kr=np.clip(.95+2*(r-.5),.76,1.0),np.clip(.95-2*(r-.5),.76,1.0); wd=np.where(jw[:,0]<cx,kl,kr)
    lo[:,0]=cx+(jw[:,0]-cx)*wd; lo[:,1]+=.24*fh; a=jw.copy(); a[:,0]=cx+(jw[:,0]-cx)*np.where(wd>.93,1.03,.99); a[:,1]-=2
    cv2.fillPoly(Z,[q(np.concatenate([a[1:-1],lo[1:-1][::-1]]))],255,cv2.LINE_AA,3)
    return cv2.GaussianBlur(Z.astype(np.float32)/255,(0,0),max(.6,fw*.006))
def feats(rgb,sig):
    lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB); s=cv2.GaussianBlur(lab,(0,0),sig); l,a,b=cv2.split(s)
    return lab,np.degrees(np.arctan2(b,a)),np.hypot(a,b)/np.maximum(l,3),l
def weight(hue,rat,l,hm,rm):
    return ss(hue,hm-17,hm-9)*(1-ss(hue,hm+26,hm+42))*ss(rat,rm*.30,rm*.55)*ss(l,2,5)
def stats(nn):
    rows=[]
    F=None
    for i,(y,u,v) in enumerate(frames(nn)):
        rgb=cv2.resize(to_rgb(y,u,v,ten(nn)),(W//2,H//2),interpolation=cv2.INTER_AREA) if nn not in("23","24") else to_rgb(y,u,v,True)
        lab,hue,rat,l=feats(rgb,1.0); q=(hue>42)&(hue<85)&(rat>.3)&(l>8); n=int(q.sum())
        rows.append((np.median(hue[q]),np.median(rat[q]),np.median(l[q]),n) if n>150 else (np.nan,)*3+(n,))
    return np.array(rows,np.float64)
TH,TR=77.0,.42                 # 목표: 사용자가 보낸 장면 1 화면의 군복 (누런 카키) — 처음엔 7-3(79, .21)로 했다가 색을 너무 뺐음
class Clip:
    def __init__(s,nn):
        s.nn,s.t=nn,ten(nn); st=np.load(f"/tmp/ol/st{nn}.npy"); s.N=len(st); ok=np.isfinite(st[:,0])
        ix=np.arange(s.N); fill=lambda c:np.interp(ix,ix[ok],st[ok,c])
        s.hm=gaussian_filter1d(median_filter(fill(0),9,mode="nearest"),1.5,mode="nearest")
        rr=fill(1); s.rm=gaussian_filter1d(median_filter(rr,9,mode="nearest"),1.5,mode="nearest"); s.sc=TR/float(np.median(rr[ok][:max(1,int(ok.sum()*.35))]))
        s.area=np.maximum(st[:,3],1)*(1 if nn in("23","24") else 4)
        s.sig=np.clip(gaussian_filter1d(np.sqrt(s.area),2,mode="nearest")/200,.7,2.2)
        s.faces=load_faces(nn,s.N); s.br=None
    def brims(s):
        """챙 선을 전체 프레임에서 먼저 재고 앞뒤로 고르게 (경계가 떨리지 않게)"""
        R=[np.zeros((len(X),NS)) for _,_,X in s.faces]
        for i,(y,u,v) in enumerate(frames(s.nn)):
            for k,(a,b,X) in enumerate(s.faces):
                if a<=i<=b:
                    fh=np.ptp(X[i-a][OV][:,1]); Ls=cv2.GaussianBlur(y.astype(np.float32)/(4 if s.t else 1),(0,0),max(.8,fh*.006)); R[k][i-a]=brim(Ls,X[i-a])
        s.br=[gaussian_filter1d(gaussian_filter1d(median_filter(r,size=(9,5),mode="nearest"),1.5,axis=0,mode="nearest"),1.0,axis=1,mode="nearest") for r in R]
    def zone(s,i,cl=None):
        z=None
        for k,(a,b,X) in enumerate(s.faces):
            if a<=i<=b:
                L=X[i-a]; q=face_zone(L,s.br[k][i-a]); ov=L[OV]; x0,x1=ov[:,0].min(),ov[:,0].max()
                if (x1-x0<300 or L[:,0].max()>W) and cl is not None:              # 작은 옆얼굴: 윤곽이 귀덮개까지 덮으므로 양옆에서는 천 색이면 군복으로
                    xx=(np.arange(W,dtype=np.float32)-x0)/(x1-x0); cl=cv2.morphologyEx(cl.astype(np.float32),cv2.MORPH_CLOSE,np.ones((17,17))) if L[:,0].max()>W else cl; yy=(np.arange(H,dtype=np.float32)-L[BROW][:,1].mean())/np.ptp(ov[:,1]); q=q*(1-cl*np.maximum(np.maximum(1-ss(xx,.2,.32),ss(xx,.68,.8))[None],(1-ss(yy,.08,.16))[:,None]))
                z=q if z is None else np.maximum(z,q)
        return z
    def mask(s,i,rgb):
        sg=s.sig[i]; lab,hue,rat,l=feats(rgb,sg); w=weight(hue,rat,l,s.hm[i],s.rm[i]).astype(np.float32)
        if sg>1.2:
            w=cv2.morphologyEx(w,cv2.MORPH_OPEN,np.ones((5,5))); w=cv2.morphologyEx(w,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(15,15)))
        w=cv2.dilate(w,np.ones((3,3))); w=gf(lab[...,0]/100,w,max(2,int(sg*3)),1e-4)
        z=s.zone(i,cv2.GaussianBlur(ss(hue,s.hm[i]-9,s.hm[i]-3)*ss(rat,s.rm[i]*.72,s.rm[i]*.86),(0,0),.8))
        if z is not None: w=w*(1-z)
        return lab,w,z
    def run(s,i,y,u,v):
        rgb=to_rgb(y,u,v,s.t)
        if s.nn=="24":                       # 고정 화면에서 아주 작은 인물이 안개로 사라짐: 인물이 없는 배경과의 차이로 (안개에 묻힌 만큼만) 바꾼다
            if not hasattr(s,"bg"): s.bg=np.median([cv2.cvtColor(to_rgb(*f,True),cv2.COLOR_RGB2LAB) for f in frames("24",62,15)],0).astype(np.float32)
            lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB); B=np.float32([6.7,10.7]); O=np.float32([2.2,9.5]); d=cv2.GaussianBlur(lab[...,1:]-s.bg[...,1:],(0,0),1.0); D=B-s.bg[...,1:]; n=np.linalg.norm(D,axis=2)
            al=(d*D).sum(2)/(n*n+1e-3); cs=(d*D).sum(2)/(np.linalg.norm(d,axis=2)*n+1e-3); w=np.clip(al,0,1.3)*ss(al,.06,.16)*ss(cs,.6,.8)
            box=np.zeros((H,W),np.float32); box[500:760,880:1240]=1; w=(w*cv2.GaussianBlur(box,(0,0),8)).astype(np.float32); z=None; o=lab.copy(); o[...,1:]+=w[...,None]*(O-B)
            return s.out(i,y,u,v,lab,o,w,z,rgb)
        lab,w,z=s.mask(i,rgb)
        th=np.radians(TH-s.hm[i]); a,b=lab[...,1],lab[...,2]; o=lab.copy()
        o[...,1]=a+((a*np.cos(th)-b*np.sin(th))*s.sc-a)*w; o[...,2]=b+((a*np.sin(th)+b*np.cos(th))*s.sc-b)*w
        return s.out(i,y,u,v,lab,o,w,z,rgb)
    def out(s,i,y,u,v,lab,o,w,z,rgb):
        d=cv2.cvtColor(o,cv2.COLOR_LAB2RGB)-cv2.cvtColor(lab,cv2.COLOR_LAB2RGB); d[w<.004]=0
        m=4. if s.t else 1.; dY=KR*d[...,0]+KG*d[...,1]+KB*d[...,2]; dU=(d[...,2]-dY)/(2*(1-KB)); dV=(d[...,0]-dY)/(2*(1-KR))
        h=lambda c:cv2.resize(c,(W//2,H//2),interpolation=cv2.INTER_AREA)
        rng=np.random.default_rng(i); dt=y.dtype; hi=940*1.0 if s.t else 255
        def add(p,e,g):
            on=np.abs(e)>1e-5; q=p.astype(np.float32); q=np.where(on,np.floor(q+e*g+rng.random(q.shape,np.float32)),q); return np.clip(q,0,1023 if s.t else 255).astype(dt)
        return add(y,dY,219*m),add(u,h(dU),224*m),add(v,h(dV),224*m),w,z,rgb

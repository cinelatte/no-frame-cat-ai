from olive import *
from multiprocessing import Pool
import glob
O="/home/claude/군복 올리브 보정/"
def rd(p,t):
    pf="yuv420p10le" if t else "yuv420p"; dt=np.uint16 if t else np.uint8; sz=W*H*3//2; q=subprocess.Popen([FF,"-v","quiet","-i",p,"-fps_mode","passthrough","-pix_fmt",pf,"-f","rawvideo","-"],stdout=subprocess.PIPE)
    while True:
        b=q.stdout.read(sz*(2 if t else 1))
        if len(b)<sz: return
        a=np.frombuffer(b,dt); yield a[:W*H].reshape(H,W),a[W*H:W*H*5//4].reshape(H//2,W//2),a[W*H*5//4:].reshape(H//2,W//2)
def f(nn):
    c=Clip(nn); t=c.t; out=O+os.path.basename(path(nn))[3:-4]+"_olive.mp4"; w=np.load(f"w{nn}.npy").astype(np.float32)/255; R=[]; pa=None
    for i,((y,u,v),(Y,U,V)) in enumerate(zip(frames(nn),rd(out,t))):
        k=4. if t else 1.; bg=cv2.resize(cv2.dilate(w[i],np.ones((5,5))),(W//2,H//2))<.01
        e=max(np.abs(U.astype(float)-u)[bg].mean(),np.abs(V.astype(float)-v)[bg].mean(),np.abs(Y.astype(float)-y)[::2,::2][bg].mean())/k
        g=cv2.resize(to_rgb(Y,U,V,t),(960,540),interpolation=cv2.INTER_AREA); lab,hue,rat,l=feats(g,1.0)
        left=(hue>c.hm[i]-7)&(hue<c.hm[i]+20)&(rat>.36)&(l>9); left=cv2.morphologyEx(left.astype(np.uint8),cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        q=cv2.resize(w[i],(960,540))>.95; mh=(np.median(lab[...,1][q]),np.median(lab[...,2][q]),np.median(l[q])) if q.sum()>60 else (np.nan,)*3
        sm=cv2.GaussianBlur(np.stack([lab[...,1],lab[...,2]],2),(0,0),3); o=cv2.resize(to_rgb(y,u,v,t),(960,540),interpolation=cv2.INTER_AREA); so=cv2.GaussianBlur(cv2.cvtColor(o,cv2.COLOR_RGB2LAB)[...,1:],(0,0),3)
        fl=0 if pa is None else float(np.percentile(np.abs(sm-pa[0]).max(2)-np.abs(so-pa[1]).max(2),99.9)); pa=(sm,so)
        R.append((e,int(left.sum()),*mh,fl))
    return nn,np.array(R)
if __name__=="__main__":
    with Pool(2) as p:
        for nn,r in p.imap_unordered(f,["11","12","13","14","22","23","24"]):
            np.save(f"qc{nn}.npy",r); b=np.argsort(-r[:,1])[:4]; g=np.argsort(-r[:,5])[:4]
            print(nn,len(r),"배경오차 %.2f"%r[:,0].mean(),"남은갈색 최대",[(int(i),int(r[i,1])) for i in b],"군복 a,b,L 가운데",np.round(np.nanmedian(r[:,2:5],0),1),"처음/끝",np.round(np.nanmedian(r[:12,2:5],0),1),np.round(np.nanmedian(r[-12:,2:5],0),1),"튐",[(int(i),round(float(r[i,5]),1)) for i in g])

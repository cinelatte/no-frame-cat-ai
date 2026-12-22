from olive import *
from multiprocessing import Pool
def f(nn): r=stats(nn); np.save(f"/tmp/ol/st{nn}.npy",r); return nn,r
if __name__=="__main__":
    # 목표: 7-3 군복 (모자·상의) — 같은 계산으로
    acc=[]
    for i,(y,u,v) in enumerate(frames("09")):
        if i%30: continue
        lab,hue,rat,l=feats(to_rgb(y,u,v,False),1.5); q=np.zeros((H,W),bool); q[:140,700:1200]=1; q&=(hue>40)&(hue<120)&(l>10); q2=np.zeros((H,W),bool); q2[850:,480:680]=1; q2&=(hue>40)&(hue<130)&(l>10)
        acc.append([np.median(x[k]) for k in (q,q2) for x in (hue,rat,l)])
    print("7-3 모자(색상,비,밝기) 상의",np.round(np.median(acc,0),2))
    with Pool(2) as p:
        for nn,r in p.imap_unordered(f,["11","12","13","14","22","23","24"]):
            k=np.linspace(0,len(r)-1,9).astype(int); print(nn,[tuple(np.round(r[j],2)) for j in k])

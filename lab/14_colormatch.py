"""시험: 색감만 맞추기 — 다른 각도(원근 변형)·다른 색감으로 만든 컷을 원래 색으로 되돌리는지 ΔE 로 확인."""
import sys, time, cv2, numpy as np
sys.path.insert(0, '/home/claude/no-frame-cat/app')
from nfc.io import FrameSource
from nfc import colormatch as CM, grade as G
U='/mnt/user-data/uploads/'
for name in ['0ef57f38-scene1_1080.mp4','5f08d6d0-scene8_720.mp4']:
    R=FrameSource(U+name)
    H=np.float32([[1.15,0.08,-120],[-0.05,1.2,-60],[0.00005,0.0001,1]])
    def geo(f):
        h,w=f.shape[:2]; s=w/1920
        Hs=H.copy(); Hs[0,2]*=s; Hs[1,2]*=s; Hs[2,0]/=s; Hs[2,1]/=s
        return cv2.warpPerspective(f,Hs,(w,h),borderMode=cv2.BORDER_REFLECT)
    def col(f):
        x=f.astype(np.float32)/255
        x=x**np.float32([0.85,1.0,1.2])   # B,G,R gamma -> 다른 색감
        x=x*np.float32([1.08,0.97,0.9])+0.02
        return np.clip(x*255,0,255).astype(np.uint8)
    ref=CM.sample(R)
    idx=np.linspace(int(R.n*.05),int(R.n*.95)-1,8).round().astype(int)
    # 맞출 컷: 시간도 반 칸씩 어긋나게
    tgt_true=[CM._small(geo(R.get(min(R.last,i+5)))) for i in idx]
    tgt=[col(f) for f in tgt_true]
    t=time.time(); cm=CM.ColorMatch(ref,tgt); dt=time.time()-t
    de0=np.mean([G.delta_e(a.reshape(-1,3),b.reshape(-1,3)) for a,b in zip(tgt,tgt_true)])
    de1=np.mean([G.delta_e(cm.apply(a).reshape(-1,3),b.reshape(-1,3)) for a,b in zip(tgt,tgt_true)])
    de5=np.mean([G.delta_e(cm.apply(a,0.5).reshape(-1,3),b.reshape(-1,3)) for a,b in zip(tgt,tgt_true)])
    print(name, cm.info, f'{dt:.1f}s', 'truth dE before', round(de0,2),'after',round(de1,2),'50%',round(de5,2))
    # 분포 방식만 썼을 때 비교
    d=CM._dist_curves(tgt,ref); lut=np.clip(np.round(d),0,255).astype(np.uint8)
    de2=np.mean([G.delta_e(cv2.merge([cv2.LUT(c,lut[i]) for i,c in enumerate(cv2.split(a))]).reshape(-1,3),b.reshape(-1,3)) for a,b in zip(tgt,tgt_true)])
    print('  distribution-only', round(de2,2))
    cv2.imwrite(f'/home/claude/work/cm/{name[:6]}.jpg', np.vstack([np.hstack([tgt[3],cm.apply(tgt[3])]),np.hstack([tgt_true[3],ref[3]])]))

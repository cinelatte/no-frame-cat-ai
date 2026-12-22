from olive import *
from multiprocessing import Pool
OUT="/home/claude/군복 올리브 보정"; os.makedirs(OUT,exist_ok=True)
def f(nn):
    c=Clip(nn); c.brims(); src=path(nn); o=f"{OUT}/{os.path.basename(src)[3:-4]}_olive.mp4"; pf="yuv420p10le" if c.t else "yuv420p"
    enc=["-c:v","libx265","-preset","medium","-crf","14","-x265-params","log-level=error:colorprim=bt709:transfer=bt709:colormatrix=bt709","-tag:v","hvc1","-color_primaries","bt709","-color_trc","bt709","-colorspace","bt709","-color_range","tv"] if c.t else ["-c:v","libx264","-preset","slow","-crf","13"]
    p=subprocess.Popen([FF,"-v","error","-y","-f","rawvideo","-pix_fmt",pf,*(["-color_range","tv","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709"] if c.t else []),"-s",f"{W}x{H}","-r","24" if c.t else "30","-i","-","-i",src,"-map","0:v","-map","1:a?","-c:a","copy",*enc,"-pix_fmt",pf,"-movflags","+faststart",o],stdin=subprocess.PIPE)
    n=0; A=[]
    for i,(y,u,v) in enumerate(frames(nn)):
        Y,U,V,w,z,rgb=c.run(i,y,u,v); [p.stdin.write(np.ascontiguousarray(x).tobytes()) for x in (Y,U,V)]; n+=1; A.append(cv2.resize((w*255).astype(np.uint8),(480,270),interpolation=cv2.INTER_AREA))
    p.stdin.close(); r=p.wait(); np.save(f"/tmp/ol/w{nn}.npy",np.stack(A)); return nn,n,r,os.path.getsize(o)>>20
if __name__=="__main__":
    with Pool(2) as q:
        for r in q.imap_unordered(f,sys.argv[1:] or ["13","14","22","12","11","23","24"]): print(r,flush=True)

# 프레임마다 얼굴 윤곽점 (최대 2명). 작은 얼굴은 이전 자리 둘레를 확대해 다시 찾음
import sys,glob,cv2,numpy as np,mediapipe as mp
nn=sys.argv[1]; p=glob.glob(f"/home/claude/nfc_set/clips/{nn}_*")[0]
FM=mp.solutions.face_mesh; FD=mp.solutions.face_detection
mesh=FM.FaceMesh(static_image_mode=True,max_num_faces=1,refine_landmarks=False,min_detection_confidence=.3)
det=FD.FaceDetection(model_selection=1,min_detection_confidence=.35)
c=cv2.VideoCapture(p); out=[]; tracks=[]
while True:
    ok,f=c.read()
    if not ok: break
    H,W=f.shape[:2]; g=np.clip(f.astype(np.float32)*1.9+8,0,255).astype(np.uint8)[...,::-1].copy()     # 어두운 장면이라 찾을 때만 밝게
    boxes=[]
    r=det.process(g)
    for d in (r.detections or []):
        b=d.location_data.relative_bounding_box; boxes.append((b.xmin*W+b.width*W/2,b.ymin*H+b.height*H/2,max(b.width*W,b.height*H)))
    for t in tracks:                                       # 놓친 프레임은 앞 자리에서
        x,y,s=t
        if all(np.hypot(x-a,y-b)>.6*s for a,b,_ in boxes): boxes.append(t)
    faces=[]
    for x,y,s in boxes:
        h=int(max(48,s*1.1)); x0,y0=int(x-h),int(y-h); q=cv2.copyMakeBorder(g,h,h,h,h,cv2.BORDER_REPLICATE)[y0+h:y0+3*h,x0+h:x0+3*h]
        if q.shape[0]<2*h or q.shape[1]<2*h: continue
        k=512/(2*h); m=mesh.process(cv2.resize(q,(512,512),interpolation=cv2.INTER_CUBIC))
        if m.multi_face_landmarks:
            L=np.array([(l.x,l.y) for l in m.multi_face_landmarks[0].landmark[:468]],np.float32)*2*h+[x0,y0]
            if all(np.hypot(*(L.mean(0)-o.mean(0)))>.4*s for o in faces): faces.append(L)
    tracks=[(*(L.min(0)+L.max(0))/2,float((L.max(0)-L.min(0)).max())) for L in faces]
    out.append(faces)
import pickle; pickle.dump(out,open(f"f{nn}.pkl","wb"))
print(nn,len(out),"얼굴 수",np.bincount([len(x) for x in out]))

"""시험: scene9 세 컷 — 이음매 1 멈춘 구간 겹치기(보간 1초), 이음매 2 하드컷(그대로 잇기 + 색감) 을 RIFE 로 저장."""
import sys, time; sys.path.insert(0,'/home/claude/no-frame-cat/app')
from nfc.engine import Job
from nfc import morph
R='/home/claude/dl_rife/rife-ncnn-vulkan-20221029-ubuntu'; morph.set_rife(R+'/rife-ncnn-vulkan', R+'/rife-v4.6')
U='/mnt/user-data/uploads/'
t=time.time()
job=Job([U+'88d3a89a-scene9_cut1_1080.mp4', U+'158aed07-scene9_cut2_1080.mp4', U+'a50806fa-scene9_cut3_1080.mp4'])
seams=job.analyze()
out,info=job.render([seams[0][0], seams[1][0]], out_path='/home/claude/work/s9/scene9_3컷_NoFrameCat_0.1.6.mp4',
                    progress=lambda l,f: None)
print('render', round(time.time()-t), info)

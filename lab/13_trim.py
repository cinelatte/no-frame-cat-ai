"""시험: 자르기(앞·끝·중간 여러 구간)로 이어 붙인 결과의 프레임 수와 소리 길이 확인."""
import sys, time, json, subprocess
sys.path.insert(0, '/home/claude/no-frame-cat/app')
from nfc.engine import Job
from nfc import trim as T
U='/mnt/user-data/uploads/'
p=[U+'0ef57f38-scene1_1080.mp4', U+'d595d05e-scene2_1080.mp4']
tr=[{"start":0.5,"cuts":[[2.0,2.5],[3.0,3.25]]},{"end":4.0,"cuts":[[1.0,1.2]]}]
t=time.time(); job=Job(p, tr)
print([ (s.src.n, s.n, s.ranges) for s in job.sources])
seams=job.analyze()
c=seams[0][0]; print('cand', c['a'], c['b'], c['score'], c['grade'])
out,info=job.render([c], method='opencv', out_path='/home/claude/work/trim/out.mp4')
print('render', time.time()-t)
r=subprocess.run(['ffprobe','-v','error','-count_frames','-show_entries','stream=codec_type,nb_read_frames,duration','-of','compact',out],capture_output=True,text=True).stdout
print(r)
exp=(c['a']+1)+(job.sources[1].n-(c['b']+1)); print('expected frames', exp)

"""시험: 공통 물체가 없는 하드컷(앞 영상 끝 얼굴 클로즈업 -> 어둠 속 달리는 다리)에서 색감을 바꾸지 않는지.
앞 영상은 사용자가 보낸 결과의 앞 585프레임으로 재현한 것. 뒤 영상 부분이 원본과 같아야 한다."""
import sys, numpy as np
sys.path.insert(0, '/home/claude/no-frame-cat/app')
from nfc.engine import Job
from nfc.io import FrameSource
S = '/mnt/user-data/uploads/eacdd815-scene3_1080.mp4'
job = Job(['/home/claude/work/c3/앞영상_재현.mp4', S]); seams = job.analyze()
c = seams[0][0]; print(job.kinds[0].get('hardcut'), {k: c.get(k) for k in ('kind', 'color_ok', 'color_info')})
out, info = job.render([c], [{"color": True, "align": True, "morph": True}], out_path='/home/claude/work/c3/수정후.mp4', method='opencv')
O, R = FrameSource(out), FrameSource(S)
print(info, [round(float(np.abs(O.get(585 + i).astype(float) - R.get(i)).mean()), 2) for i in (0, 60, 137)])

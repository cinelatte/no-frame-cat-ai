"""시험: scene8 cut3 -> cut4 를 선명도 맞춤 + 디졸브 / 모핑으로 RIFE 저장하고, 이음매 앞뒤 프레임 변화와 선명도를 잰다."""
import sys, time, numpy as np, cv2
sys.path.insert(0, '/home/claude/no-frame-cat/app')
from nfc.engine import Job
from nfc import morph, texture as X
from nfc.io import FrameSource
R = '/home/claude/dl_rife/rife-ncnn-vulkan-20221029-ubuntu'; morph.set_rife(R + '/rife-ncnn-vulkan', R + '/rife-v4.6')
U = '/mnt/user-data/uploads/'
job = Job([U + '1734a2b3-scene8_cut3_1080.mp4', U + '3021a0d3-scene_cut4_1080.mp4']); c = job.analyze()[0][0]
for blend in ('dissolve', 'morph'):
    out, info = job.render([c], [{"color": True, "align": True, "morph": True, "sharp": True, "blend": blend}],
                           out_path=f'/home/claude/work/s9/scene8_34_{blend}.mp4')
    O = FrameSource(out); a = c['a']
    fr = [cv2.resize(O.get(n), (480, 270)).astype(np.float32) for n in range(a - 8, a + 13)]
    print(blend, info[0].get('sharp'), 'max change', max(float(np.abs(fr[i] - fr[i + 1]).mean()) for i in range(len(fr) - 1)),
          'detail', [round(X.energy([O.get(n)]), 2) for n in (a - 3, a + 3, a + 60)])

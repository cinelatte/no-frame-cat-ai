"""시험: 프레임 흐름 검사(24fps 로 되돌리기)와 속도 맞춤.
- 복사 프레임형(scene6), 간격 불규칙형(scene1), 진짜 30fps(가짜로 만든 패닝), 24fps(scene9) 를 맞게 알아보는지
- 되돌린 뒤 움직임이 고르게 되는지 (프레임 사이 움직임의 들쭉날쭉함)
- scene5(재현) -> scene6 를 이었을 때 뒤 영상 출발이 서서히 빨라지는지"""
import sys, numpy as np
sys.path.insert(0, '/home/claude/no-frame-cat/app')
from nfc import cadence
from nfc.io import FrameSource
from nfc.cutkind import motion
U = '/mnt/user-data/uploads/'
for f in ['b0e097b6-scene6_1080.mp4', 'c61b0f61-scene1_1080.mp4', '88d3a89a-scene9_cut1_1080.mp4']:
    p = cadence.analyze(U + f); S = FrameSource(U + f); R = cadence.Retimed(S, p, 'opencv')
    a = motion(S.get, range(0, 31)); b = motion(R.get, range(0, 25))
    print(f, p['type'], p['n_in'], '->', p['n_out'], 'interp', p.get('interpolated'),
          'unevenness %.2f -> %.2f' % (np.std(np.diff(a)) / np.mean(a), np.std(np.diff(b)) / np.mean(b)))

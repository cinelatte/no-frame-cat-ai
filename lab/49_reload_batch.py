"""재생 목록 다시 넣기 시험: 뒤 작업이 끝날 때마다가 아니라 모아서, 재생 중에는 화면 다시 넣기를 멈출 때로 미루는지 센다.
python3 lab/49_reload_batch.py [컷 연결 자동 0|1] [업로드 파일 이름들(쉼표)]"""
import os, sys, time, tempfile, shutil
sys.path.insert(0, "/home/claude/no-frame-cat-ai/app"); os.environ["NFC_SEAM_AUTO"] = sys.argv[1] if len(sys.argv) > 1 else "0"
from nfcedit.api import Api
from nfcedit.player import NullViewer
from nfcore.time import TPS
class V(NullViewer):
    def __init__(s, *a): super().__init__(*a); s.loads = []; s.audios = []; s._loaded = False
    def load(s, end, video, audio=None, keep=None): s.loads.append(time.time()); s._loaded = True; super().load(end, video, audio, keep)
    def set_audio(s, audio): s.audios.append(time.time()); return s._loaded
api = Api(tempfile.mkdtemp(), notify=lambda e: None)
api._viewer = V(lambda e: None, TPS // 24)
w = tempfile.mkdtemp(); ps = []
for i, f in enumerate((['0ef57f38-scene1_1080', 'd595d05e-scene2_1080', '8ff172fa-scene9_cut3_1080'] if len(sys.argv) < 3 else sys.argv[2].split(','))):
    q = os.path.join(w, f'c{i}.mp4'); shutil.copy('/mnt/user-data/uploads/' + f + '.mp4', q); ps.append(q)
t0 = time.time(); api.import_media(ps); ti = time.time() - t0
time.sleep(2); api._on_view_event({"type": "play", "playing": True}); tp = time.time()
while time.time() - tp < (40 if len(sys.argv) < 3 else 400) and api._q.pending(): time.sleep(0.2)
nl = len([t for t in api._viewer.loads if t > tp]); na = len([t for t in api._viewer.audios if t > tp])
api._on_view_event({"type": "play", "playing": False}); time.sleep(1)
after = len([t for t in api._viewer.loads if t > tp])
print(f"불러오기 {ti:.1f}초 · 재생하는 동안 화면 다시 넣기 {nl}번, 소리만 바꾸기 {na}번 · 멈춘 뒤 다시 넣기 {after - nl}번 · 전체 다시 넣기 {len(api._viewer.loads)}번")
api._close()

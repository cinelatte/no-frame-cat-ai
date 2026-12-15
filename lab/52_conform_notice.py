"""불러올 때 프레임 정리 결과 알림 시험: scene4(변환 흔적 없는 30fps)·scene5(복사 프레임 30fps)를 불러와
알림 글, 미디어 목록·속성 창 설명, 타임라인 길이를 확인한다. 30fps 편집 화면이면 경고만 나오는지도 본다.
python3 lab/52_conform_notice.py"""
import os, sys, time, tempfile, shutil
sys.path.insert(0, "/home/claude/no-frame-cat-ai/app"); os.environ["NFC_SEAM_AUTO"] = "0"
from nfcedit.api import Api
from nfcedit.player import NullViewer
from nfcore.time import TPS
from nfcore.model import new_project
from nfcore.editor import Editor
for fps in ((24, 1), (30, 1)):
    got = []
    api = Api(tempfile.mkdtemp(), notify=got.append)
    api._viewer = NullViewer(lambda e: None, TPS * fps[1] // fps[0])
    if fps != (24, 1):
        api._ed = Editor(new_project("시험", fps=fps))
    w = tempfile.mkdtemp(); ps = []
    for f in ("8387aec9-scene4_1080", "6256a993-scene5_1080"):
        q = os.path.join(w, f.split("-", 1)[1] + ".mp4"); shutil.copy("/mnt/user-data/uploads/" + f + ".mp4", q); ps.append(q)
    api.import_media(ps)
    v = api._view()
    print(f"== 편집 화면 {fps[0]}fps")
    for e in got:
        if e.get("type") == "notice": print("  알림:", e["text"])
    for m in v["media"]:
        print(f"  {m['name']}: 길이 {m['dur'] / TPS:.3f}초 · 목록: {m['conform_short']!r}\n     속성 창: {m['conform']}")
    api._close()

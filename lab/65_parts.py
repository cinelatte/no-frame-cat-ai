"""부품 받기 시험 (분리 엔진 없이): 64_make_parts.py 로 만든 /tmp/fp 를 8790 에서 띄워 두고 실행.
받기·풀기·설치 → 다시 하면 받지 않음 → 지문값이 틀리면 멈춤 → 멈추기(취소) 뒤 이어 받기 → 일꾼 경로에 부품 폴더."""
import json
import os
import shutil
import sys
import threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
os.environ["NFC_PARTS_MANIFEST"] = "/tmp/fp/manifest.json"
from nfsound import parts, runner  # noqa: E402
fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


R = "/tmp/fpr2/NoFrameCat_parts"
shutil.rmtree("/tmp/fpr2", ignore_errors=True)
check("폴더 이름 맞추기", parts.normalize("/tmp/fpr2") == R and parts.normalize(R) == R)
parts.install(R)
st = parts.status(R)
check("받고 나면 준비됨", st["ok"] and st["missing"] == 0, str(st))
check("numpy·FFmpeg·창 부품은 받지 않음", not os.path.exists(os.path.join(R, "site", "numpy.whl")) and "wheel:numpy" not in json.load(open(R + "/installed.json"))["items"])
check("받은 설치 파일은 지움", not os.path.exists(os.path.join(R, "downloads")))
msgs = []
parts.install(R, lambda f, m: msgs.append(m))
check("다시 하면 받지 않음", msgs == ["부품이 모두 있습니다"], str(msgs))
check("일꾼이 부품 폴더를 봄", runner._code_paths(R)[-1] == os.path.join(R, "site"))
# 지문값이 틀린 파일
m = json.load(open("/tmp/fp/manifest.json"))
bad = dict(m, items=[dict(i, sha256="0" * 64) if i["id"] == "tiger" else i for i in m["items"]])
json.dump(bad, open("/tmp/fp/manifest_bad.json", "w"))
os.environ["NFC_PARTS_MANIFEST"] = "/tmp/fp/manifest_bad.json"
R2 = "/tmp/fpr3/NoFrameCat_parts"
shutil.rmtree("/tmp/fpr3", ignore_errors=True)
try:
    parts.install(R2)
    check("지문값이 틀리면 멈춤", False)
except parts.PartsError as e:
    check("지문값이 틀리면 멈춤", "지문값" in str(e), str(e)[:80])
# 취소 → 이어서
os.environ["NFC_PARTS_MANIFEST"] = "/tmp/fp/manifest.json"
shutil.rmtree("/tmp/fpr3", ignore_errors=True)
stop = threading.Event()
try:
    parts.install(R2, lambda f, m: stop.set() if f > 0.05 else None, stop.is_set)
    check("멈추기", False)
except parts.Cancel:
    check("멈추기", True)
check("멈춘 뒤에는 아직 준비 안 됨", not parts.status(R2)["ok"])
parts.install(R2)
check("다시 받으면 마저 받음", parts.status(R2)["ok"])
print("실패: " + (", ".join(fails) if fails else "없음"))

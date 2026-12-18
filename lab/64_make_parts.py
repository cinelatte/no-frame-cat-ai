"""시험용 부품 목록 만들기: 작은 파일들과 manifest.json (진짜와 같은 꼴, 주소는 http://127.0.0.1:PORT/).
    python lab/64_make_parts.py 폴더 PORT  → 폴더/manifest.json · 폴더 안에서 http.server 를 띄워 쓴다.
진짜 wheel(pip·typing_extensions·six)은 /tmp/pw 에 있어야 한다 (pip download pip typing_extensions six --no-deps -d /tmp/pw)."""
import hashlib
import json
import os
import shutil
import sys
import zipfile

out, port = sys.argv[1], int(sys.argv[2])
os.makedirs(out, exist_ok=True)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def item(i, label, fname, dest, **kw):
    p = os.path.join(out, fname)
    return dict(id=i, label=label, url=f"http://127.0.0.1:{port}/{fname}", sha256=sha(p), size=os.path.getsize(p), dest=dest, **kw)


for f in os.listdir("/tmp/pw"):
    shutil.copy(os.path.join("/tmp/pw", f), out)
with open(os.path.join(out, "bandit.ckpt"), "wb") as f:
    f.write(os.urandom(3_000_000))
with open(os.path.join(out, "tiger.st"), "wb") as f:
    f.write(os.urandom(300_000))
with open(os.path.join(out, "tiger.json"), "w") as f:
    f.write("{}")
with zipfile.ZipFile(os.path.join(out, "df.zip"), "w") as z:
    z.writestr("DeepFilterNet3/config.ini", "[x]\n")
    z.writestr("DeepFilterNet3/checkpoints/model_120.ckpt.best", "w" * 1000)
pw = {f.split("-")[0]: f for f in os.listdir("/tmp/pw")}
items = [
    item("wheel:pip", "pip", pw["pip"], "downloads/wheels/" + pw["pip"], wheel=True),
    item("wheel:typing_extensions", "typing_extensions", pw["typing_extensions"], "downloads/wheels/" + pw["typing_extensions"], wheel=True),
    item("wheel:numpy", "numpy (받지 않아야 함)", pw["six"], "downloads/wheels/numpy.whl", wheel=True),
    item("dfnet3", "잡음 제거 모델", "df.zip", "downloads/DeepFilterNet3.zip",
         unpack={"to": "models/DeepFilterNet3", "members": {"DeepFilterNet3/config.ini": "config.ini",
                                                           "DeepFilterNet3/checkpoints/model_120.ckpt.best": "checkpoints/model_120.ckpt.best"}}),
    item("tiger-config", "TIGER 설정", "tiger.json", "models/tiger-dnr-config.json"),
    item("tiger", "TIGER 모델", "tiger.st", "models/tiger-dnr.safetensors"),
    item("bandit", "BandIt 모델", "bandit.ckpt", "models/bandit-v2-multi.ckpt"),
    item("torch", "PyTorch (시험: six)", pw["six"], "downloads/wheels/" + pw["six"], wheel=True),
]
m = {"app": "NO BGM CAT", "version": "test", "python": "3.14", "items": items,
     "variants": {"cu130": {"installed_gb": 0.01}}, "torch_variant": "cu130"}
json.dump(m, open(os.path.join(out, "manifest.json"), "w"), ensure_ascii=False, indent=1)
print(os.path.join(out, "manifest.json"))

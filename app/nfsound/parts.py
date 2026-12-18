"""배경음악 없애기 부품 받기 — PyTorch·분리 모델 (NO BGM CAT 설치 도우미의 받기 부분을 옮김).

부품은 사용자가 고른 한 폴더(<드라이브>\\NoFrameCat_parts)에 두고, 판이 바뀌어도 계속 쓴다 (설정 parts_root):
  site/      PyTorch와 딸린 라이브러리 (pip --target)
  models/    bandit-v2-multi.ckpt · tiger-dnr.safetensors · tiger-dnr-config.json · DeepFilterNet3/
  installed.json  마친 부품의 지문값 → 같은 판은 다시 받지 않는다 (업데이트 때 바뀐 것만)
받을 목록은 NO BGM CAT과 같은 manifest.json 한 곳 (묶음: app/bgm/manifest.json, 저장소: bgm/build/installer/manifest.json).
파이썬·numpy·FFmpeg는 NO FRAME CAT 것을 쓰므로 받지 않고, 창 프로그램용 부품(pywebview 등)도 받지 않는다.
정식 설치 파일을 만들면 이 과정을 설치 단계로 옮긴다.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = "NoFrameCat_parts"
CHUNK = 1 << 20 if not os.environ.get("NFC_PARTS_TEST_DELAY") else 1 << 18
SKIP = {"python", "ffmpeg", "wheel:numpy", "wheel:pywebview", "wheel:bottle", "wheel:pythonnet", "wheel:clr_loader",
        "wheel:cffi", "wheel:pycparser"}
UA = "NoFrameCat-parts/1"
PIP_FROM_WHEEL = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "from pip._internal.cli.main import main; sys.exit(main())")
NOWIN = 0x08000000 if os.name == "nt" else 0


class PartsError(Exception):
    pass


class Cancel(Exception):
    pass


def manifest_path():
    for p in (os.path.join(APP, "bgm", "manifest.json"),
              os.path.join(os.path.dirname(APP), "bgm", "build", "installer", "manifest.json")):
        if os.path.exists(p):
            return p
    return ""


def load_manifest():
    p = os.environ.get("NFC_PARTS_MANIFEST") or manifest_path()
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def items(m=None):
    m = m or load_manifest()
    out = [i for i in m["items"] if i["id"] not in SKIP]
    return sorted(out, key=lambda i: (i["id"] == "torch", i.get("size", 0)))     # 작은 것부터, PyTorch는 마지막


def gb(n):
    return f"{n / 1e9:.1f}GB" if n >= 1e8 else f"{n / 1e6:.0f}MB"


def default_root():
    """빈 공간이 가장 많은 드라이브의 NoFrameCat_parts (윈도우가 아니면 집 폴더)."""
    if os.name != "nt":
        return os.path.join(os.path.expanduser("~"), FOLDER)
    best, free = "C:\\", -1
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if not mask >> i & 1:
                continue
            d = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(d) != 3:        # 고정 드라이브만
                continue
            try:
                f = shutil.disk_usage(d).free
            except OSError:
                continue
            if f > free:
                best, free = d, f
    except Exception:      # noqa: BLE001
        pass
    return os.path.join(best, FOLDER)


def normalize(root):
    root = os.path.abspath(root)
    return root if os.path.basename(root).lower() == FOLDER.lower() else os.path.join(root, FOLDER)


def _installed(root):
    try:
        with open(os.path.join(root, "installed.json"), encoding="utf-8") as f:
            return json.load(f).get("items", {})
    except (OSError, ValueError):
        return {}


def _save(root, done, m):
    tmp = os.path.join(root, "installed.json.part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": m.get("version"), "items": done}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(root, "installed.json"))


def _have(root, i, done):
    if done.get(i["id"]) != i["sha256"]:
        return False
    if i.get("wheel"):
        return i["id"] == "wheel:pip" or os.path.isdir(os.path.join(root, "site"))
    if i.get("unpack"):
        u = i["unpack"]
        return all(os.path.exists(os.path.join(root, u["to"], d)) for d in u["members"].values())
    return os.path.exists(os.path.join(root, i["dest"]))


def pending(root, m=None):
    m = m or load_manifest()
    done = _installed(root) if root else {}
    return [i for i in items(m) if not root or not _have(root, i, done)]


def status(root):
    """→ {"ok", "root", "need": 받을 바이트, "missing": 개수}"""
    try:
        m = load_manifest()
    except (OSError, ValueError):
        return {"ok": False, "root": root or "", "need": 0, "missing": -1}
    p = pending(root, m) if root else items(m)
    need = sum(i.get("size", 0) for i in p if i["id"] != "wheel:pip" or len(p) > 1)
    return {"ok": bool(root) and not p, "root": root or "", "need": need, "missing": len(p),
            "installed_gb": m.get("variants", {}).get(m.get("torch_variant", ""), {}).get("installed_gb", 3.9)}


def models_dir(root):
    return os.path.join(root, "models")


def site_dir(root):
    return os.path.join(root, "site")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def _download(i, dest, progress, cancelled, base, total, tries=6):
    if os.path.exists(dest):
        if _sha(dest) == i["sha256"]:
            return
        os.remove(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part, size = dest + ".part", int(i.get("size") or 0)
    err = None
    for attempt in range(1, tries + 1):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if size and have > size:
            os.remove(part)
            have = 0
        req = urllib.request.Request(i["url"], headers={"User-Agent": UA})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:
                    have = 0
                done, t0, last = have, time.time(), 0.0
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        if cancelled():
                            raise Cancel()
                        b = r.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        done += len(b)
                        if os.environ.get("NFC_PARTS_TEST_DELAY"):          # 시험: 천천히 받기
                            time.sleep(float(os.environ["NFC_PARTS_TEST_DELAY"]))
                        if time.time() - last > 0.5:
                            last = time.time()
                            rate = (done - have) / max(1e-3, last - t0)
                            progress((base + done) / max(1, total),
                                     f"받는 중: {i['label']} · {gb(base + done)} / {gb(total)} · {rate / 1e6:.1f}MB/s")
            if size and os.path.getsize(part) < size:
                raise OSError(f"받다가 끊김 ({os.path.getsize(part)}/{size})")
            break
        except Cancel:
            raise
        except (urllib.error.URLError, OSError) as e:
            err = e
            if getattr(e, "code", None) in (404, 410):
                break
            if getattr(e, "code", None) == 416 and os.path.exists(part):
                os.remove(part)
            if attempt < tries:
                progress(base / max(1, total), f"연결이 끊겨 다시 받습니다 ({attempt}/{tries - 1})")
                for _ in range(min(30, 3 * attempt) * 5):
                    if cancelled():
                        raise Cancel()
                    time.sleep(0.2)
    if not os.path.exists(part) or (size and os.path.getsize(part) != size):
        raise PartsError(f"{i['label']}을(를) 받지 못했습니다. 인터넷 연결을 확인하고 다시 받아 주세요. 받은 부분부터 이어 받습니다. ({err})")
    if _sha(part) != i["sha256"]:
        os.remove(part)
        raise PartsError(f"{i['label']} 파일의 지문값이 맞지 않아 멈췄습니다. 받는 도중 손상됐을 수 있습니다. 다시 받아 주세요.")
    os.replace(part, dest)


def _unpack(root, i):
    u = i["unpack"]
    with zipfile.ZipFile(os.path.join(root, i["dest"])) as z:
        names = set(z.namelist())
        for src, dst in u["members"].items():
            if src not in names:
                raise PartsError(f"{i['label']}을(를) 풀지 못했습니다.")
            out = os.path.join(root, u["to"], dst)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(src) as a, open(out + ".part", "wb") as b:
                shutil.copyfileobj(a, b, CHUNK)
            os.replace(out + ".part", out)


def console_python():
    """창 없는 pythonw.exe 대신 같은 폴더의 python.exe (일꾼·pip은 표준 입출력을 쓴다)."""
    py = sys.executable
    if os.name == "nt" and py.lower().endswith("pythonw.exe") and os.path.exists(py[:-5] + ".exe"):
        return py[:-5] + ".exe"
    return py


def _pip(root, wheels, pipwhl, log):
    site = site_dir(root)
    cmd = [console_python(), "-c", PIP_FROM_WHEEL, pipwhl, "install", "--no-index", "--no-deps", "--upgrade",
           "--no-warn-script-location", "--disable-pip-version-check", "--no-input", "--target", site, *wheels]
    if os.environ.get("NFC_PARTS_TEST_PLATFORM"):          # 시험: 윈도우용 파일을 다른 곳에서 풀기
        cmd[cmd.index("--target"):cmd.index("--target")] = ["--platform", "win_amd64", "--python-version", "3.14",
                                                            "--only-binary=:all:", "--implementation", "cp"]
    with open(os.path.join(root, "install.log"), "a", encoding="utf-8", errors="replace") as lf:
        lf.write(" ".join(cmd) + "\n")
        lf.flush()
        r = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, creationflags=NOWIN)
    if r.returncode:
        if log:
            log.warning("부품 설치 실패 — %s", os.path.join(root, "install.log"))
        raise PartsError(f"부품을 설치하지 못했습니다. 자세한 내용은 {os.path.join(root, 'install.log')}에 있습니다.")


def install(root, progress=lambda f, m: None, cancelled=lambda: False, log=None):
    """받기 → 풀기 → 설치. 중간에 멈추면 다음에 이어서 한다. 끝나면 받은 압축 파일은 지운다."""
    m = load_manifest()
    os.makedirs(root, exist_ok=True)
    done = _installed(root)
    todo = [i for i in items(m) if not _have(root, i, done)]
    if not todo:
        progress(1.0, "부품이 모두 있습니다")
        return
    need = sum(i.get("size", 0) for i in todo)
    unpacked = 0
    if any(i["id"] == "torch" for i in todo):
        vi = m.get("variants", {}).get(m.get("torch_variant", ""), {})
        unpacked = int(vi.get("installed_gb", 3.9) * 1e9)
    free = shutil.disk_usage(root).free
    if free < need + unpacked + 0.3e9:
        raise PartsError(f"저장 공간이 모자랍니다. 약 {gb(need + unpacked + 0.3e9)}가 필요한데 {gb(free)} 남아 있습니다. "
                         "다른 드라이브를 고르거나 공간을 비운 뒤 다시 받아 주세요.")
    total = need + 1
    base = 0
    for i in todo:
        _download(i, os.path.join(root, i["dest"]), lambda f, msg: progress(0.85 * f, msg), cancelled, base, total)
        base += i.get("size", 0)
        if i["dest"].startswith("models/"):
            done[i["id"]] = i["sha256"]
            _save(root, done, m)
    for i in todo:
        if i.get("unpack"):
            _unpack(root, i)
            done[i["id"]] = i["sha256"]
            _save(root, done, m)
            os.remove(os.path.join(root, i["dest"]))
    wheels = [i for i in todo if i.get("wheel") and i["id"] != "wheel:pip"]
    if wheels:
        if cancelled():
            raise Cancel()
        progress(0.87, "부품을 설치하는 중입니다" + (" (PyTorch는 몇 분 걸립니다)" if any(i["id"] == "torch" for i in wheels) else ""))
        pip = next((i for i in items(m) if i["id"] == "wheel:pip"), None)
        if not pip:
            raise PartsError("받을 목록에 pip가 없습니다.")
        pw = os.path.join(root, pip["dest"])
        if not os.path.exists(pw):
            _download(pip, pw, lambda f, msg: None, cancelled, 0, 1)
        _pip(root, [os.path.join(root, i["dest"]) for i in wheels], pw, log)
        for i in wheels + [pip]:
            done[i["id"]] = i["sha256"]
        _save(root, done, m)
        shutil.rmtree(os.path.join(root, "downloads"), ignore_errors=True)     # 받은 설치 파일은 지운다
    progress(1.0, "부품을 다 받았습니다")

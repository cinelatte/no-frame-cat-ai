"""NO FRAME CAT 설치 도우미.

setup.exe 가 먼저 Python(내장형)을 받아 풀어 놓은 뒤, 그 Python 으로 이 파일을 실행한다.

    python.exe -u install.py --dir <설치 폴더> --result <결과 파일>

하는 일
  1. Windows 구성 요소 확인 (Visual C++ 런타임, WebView2, .NET Framework)
  2. manifest.json 에 적힌 파일을 공식 주소에서 받고 지문값(SHA-256)을 확인
  3. FFmpeg·RIFE 풀기, 부품 설치(pip, 인터넷 연결 없이 받은 파일로만)
  4. RIFE 가 그래픽카드에서 실제로 돌아가는지 확인
  5. 받은 임시 파일 정리, 설치한 부품 기록(setup/installed.json)

업데이트(같은 폴더에 다시 설치)할 때는 기록과 지문값이 같은 부품을 건너뛴다.

진행 상황은 표준 출력으로 한 줄씩 보낸다(setup.exe 설치 화면에 그대로 표시된다).
자세한 기록은 logs/install.log, 최종 결과는 --result 파일(UTF-16)에 남긴다.
설치가 중간에 멈춰도 받은 파일은 남겨 두므로, 다시 실행하면 이어서 받는다.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

IS_WIN = sys.platform == "win32"
CHUNK = 1024 * 1024
USER_AGENT = "NoFrameCat-Installer/0.1"
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
VC_MIN = (14, 40)          # OpenCV·RIFE 가 쓰는 Visual C++ 런타임 (VS 2022 17.10 이상, NO BGM CAT 과 같음)
NETFX_MIN_RELEASE = 461808  # .NET Framework 4.7.2 (pywebview 창에 필요)

LOG = None
SAY_TEST = None  # 시험용: 출력을 가로챌 때


class InstallError(Exception):
    def __init__(self, message, code="E900"):
        super().__init__(message)
        self.message, self.code = message, code


# ---------------------------------------------------------------- 출력·기록
def say(msg: str):
    """설치 화면에 보이는 한 줄."""
    if SAY_TEST:
        SAY_TEST(msg)
    print(msg, flush=True)
    log(msg)


def log(msg: str):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def gb(n: float) -> str:
    if n <= 0:
        return "0KB"
    return f"{n / 1e9:.2f}GB" if n >= 1e8 else f"{n / 1e6:.0f}MB" if n >= 1e6 else f"{max(1, round(n / 1e3))}KB"


def write_result(path, ok: bool, message: str, code: str = ""):
    if not path:
        return
    text = ("OK" if ok else "ERROR") + "\r\n" + message.replace("\r", " ").replace("\n", " ") + "\r\n" + code + "\r\n"
    with open(path, "w", encoding="utf-16-le", newline="") as f:  # NSIS FileReadUTF16LE 로 읽음
        f.write(text)


# ---------------------------------------------------------------- 받기
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def download(item: dict, dest: Path, tries: int = 6, stall_s: int = 60, opener=None):
    """이어받기와 재시도를 하며 받고, 크기와 지문값이 맞을 때만 dest 로 옮긴다."""
    if dest.exists():
        if sha256_of(dest) == item["sha256"]:
            say(f"  이미 받아 둠: {item['label']}")
            return
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    size = int(item.get("size") or 0)
    opener = opener or urllib.request.build_opener()
    say(f"받는 중: {item['label']} ({gb(size)})" if size else f"받는 중: {item['label']}")
    last_err = None
    for attempt in range(1, tries + 1):
        have = part.stat().st_size if part.exists() else 0
        if size and have > size:
            part.unlink()
            have = 0
        req = urllib.request.Request(item["url"], headers={"User-Agent": USER_AGENT})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with opener.open(req, timeout=stall_s) as r:
                if have and r.status != 206:      # 이어받기를 지원하지 않으면 처음부터
                    have = 0
                mode = "ab" if have else "wb"
                total = size or (have + int(r.headers.get("Content-Length") or 0))
                done, t0, shown = have, time.time(), -1
                with open(part, mode) as f:
                    while True:
                        b = r.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        done += len(b)
                        if total >= 50e6:
                            pct = int(done * 100 / total)
                            step = pct // 10
                            if step != shown and pct < 100:
                                shown = step
                                rate = (done - have) / max(1e-3, time.time() - t0)
                                say(f"  {pct}% · {gb(done)} / {gb(total)} · {rate / 1e6:.1f}MB/s")
            if size and part.stat().st_size < size:
                raise IOError(f"받다가 끊김 ({part.stat().st_size}/{size})")
            break
        except (urllib.error.URLError, OSError, IOError) as e:
            last_err = e
            code = getattr(e, "code", None)
            log(f"  받기 실패 {attempt}/{tries}: {item['url']} {e!r}")
            if code in (404, 410):
                break
            if code == 416:                       # 범위 오류: 처음부터
                part.unlink(missing_ok=True)
            if attempt < tries:
                say(f"  연결이 끊겨서 다시 시도해요 ({attempt}/{tries - 1})")
                time.sleep(min(30, 3 * attempt))
    if not part.exists() or (size and part.stat().st_size != size):
        raise InstallError(
            f"{item['label']} 파일을 받지 못했어요. 인터넷 연결을 확인한 뒤 설치 파일을 다시 실행해 주세요. "
            f"받은 부분부터 이어서 받아요. ({last_err})", "E301")
    got = sha256_of(part)
    if got != item["sha256"]:
        part.unlink(missing_ok=True)
        log(f"  지문값 불일치 {item['id']}: {got} != {item['sha256']}")
        raise InstallError(
            f"{item['label']} 파일의 지문값이 맞지 않아서 설치를 멈췄어요. 받는 도중 파일이 손상됐거나 바뀐 파일일 수 있어요. "
            "설치 파일을 다시 실행해 주세요.", "E302")
    os.replace(part, dest)


# ---------------------------------------------------------------- Windows 구성 요소
def _reg_get(root, key, name, views=(0,)):
    import winreg
    for v in views:
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | v) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            continue
    return None


def vc_runtime_ok() -> bool:
    import winreg
    views = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)
    key = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64"
    if _reg_get(winreg.HKEY_LOCAL_MACHINE, key, "Installed", views) != 1:
        return False
    major = _reg_get(winreg.HKEY_LOCAL_MACHINE, key, "Major", views) or 0
    minor = _reg_get(winreg.HKEY_LOCAL_MACHINE, key, "Minor", views) or 0
    log(f"  Visual C++ 런타임 {major}.{minor}")
    return (major, minor) >= VC_MIN


def webview2_ok() -> bool:
    import winreg
    sub = "Microsoft\\EdgeUpdate\\Clients\\" + WEBVIEW2_GUID
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + sub),
                      (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + sub),
                      (winreg.HKEY_CURRENT_USER, "Software\\" + sub)):
        pv = _reg_get(root, key, "pv")
        if pv and pv != "0.0.0.0":
            log(f"  WebView2 {pv}")
            return True
    return False


def netfx_ok() -> bool:
    import winreg
    rel = _reg_get(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release")
    log(f"  .NET Framework release {rel}")
    return bool(rel) and rel >= NETFX_MIN_RELEASE


def microsoft_signed(path: Path) -> bool:
    """Microsoft 서명이 유효한 파일인지 Windows 에 물어본다 (지문값이 바뀌는 Microsoft 배포 파일용)."""
    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:NFC_FILE; "
          "if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -like '*O=Microsoft Corporation*') { 'OK' } else { 'NO ' + $s.Status }")
    env = dict(os.environ, NFC_FILE=str(path))
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, env=env, creationflags=0x08000000)
    log(f"  서명 확인 {path.name}: {r.stdout.strip()} {r.stderr.strip()}")
    return r.stdout.strip() == "OK"


def run_elevated(exe: Path, args: str) -> int:
    """관리자 승인 창을 띄워 실행하고 끝날 때까지 기다린다."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb, sei.lpFile, sei.lpParameters, sei.nShow = "runas", str(exe), args, 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        return -1  # 승인하지 않음
    ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    return code.value


def ensure_windows_parts(dl: Path):
    say("[1/5] Windows 구성 요소 확인")
    if not netfx_ok():
        raise InstallError(".NET Framework 4.7.2 이상이 필요해요. Windows 업데이트를 마친 뒤 다시 설치해 주세요.", "E401")
    if not vc_runtime_ok():
        say("  Visual C++ 런타임 설치가 필요해요. 관리자 승인 창이 뜨면 '예'를 눌러 주세요.")
        exe = dl / "vc_redist.x64.exe"
        _download_unpinned("Microsoft Visual C++ 런타임", VC_REDIST_URL, exe)
        if not microsoft_signed(exe):
            raise InstallError("받은 Visual C++ 런타임 설치 파일의 Microsoft 서명을 확인하지 못해서 멈췄어요.", "E402")
        code = run_elevated(exe, "/install /quiet /norestart")
        log(f"  vc_redist 종료 코드 {code}")
        if code == -1:
            raise InstallError("Visual C++ 런타임 설치를 승인하지 않아서 멈췄어요. 설치 파일을 다시 실행하고 승인 창에서 '예'를 눌러 주세요.", "E403")
        if code not in (0, 1638, 3010) or not vc_runtime_ok():
            raise InstallError(f"Visual C++ 런타임을 설치하지 못했어요 (코드 {code}).", "E404")
        say("  Visual C++ 런타임 설치 완료")
    else:
        say("  Visual C++ 런타임: 있음")
    if not webview2_ok():
        say("  WebView2(창 화면 표시 부품)를 설치해요.")
        exe = dl / "MicrosoftEdgeWebview2Setup.exe"
        _download_unpinned("Microsoft WebView2", WEBVIEW2_URL, exe)
        if not microsoft_signed(exe):
            raise InstallError("받은 WebView2 설치 파일의 Microsoft 서명을 확인하지 못해서 멈췄어요.", "E405")
        r = subprocess.run([str(exe), "/silent", "/install"], creationflags=0x08000000)
        log(f"  WebView2 설치 종료 코드 {r.returncode}")
        if not webview2_ok():
            raise InstallError("WebView2를 설치하지 못했어요. Windows 업데이트를 마친 뒤 다시 설치해 주세요.", "E406")
        say("  WebView2 설치 완료")
    else:
        say("  WebView2: 있음")


def _download_unpinned(label, url, dest: Path):
    """Microsoft 배포 파일처럼 지문값이 자주 바뀌는 파일. 받은 뒤 서명으로 확인한다."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    say(f"받는 중: {label}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f, CHUNK)
            return
        except (urllib.error.URLError, OSError) as e:
            log(f"  받기 실패 {attempt}: {url} {e!r}")
            time.sleep(3 * attempt)
    raise InstallError(f"{label} 파일을 받지 못했어요. 인터넷 연결을 확인해 주세요.", "E301")


# ---------------------------------------------------------------- 설치 단계
def pick_items(manifest: dict):
    items = [i for i in manifest["items"] if i["id"] != "python"]   # Python 은 setup.exe 가 받는다
    return sorted(items, key=lambda i: i.get("size", 0))           # 작은 것부터


def load_installed(root: Path) -> dict:
    """지난번에 설치를 마친 부품 기록 (업데이트 때 같은 부품은 건너뛴다)."""
    try:
        return json.loads((root / "setup" / "installed.json").read_text(encoding="utf-8")).get("items", {})
    except (OSError, ValueError):
        return {}


def already_installed(root: Path, item: dict, installed: dict, site: Path) -> bool:
    if installed.get(item["id"]) != item["sha256"]:
        return False
    if item.get("wheel"):
        return site.exists()
    if item["id"] == "ffmpeg":
        return (root / "tools" / "ffmpeg.exe").exists() and (root / "tools" / "ffprobe.exe").exists()
    if item["id"] == "rife":
        return (root / "tools" / "rife" / "rife-ncnn-vulkan.exe").exists() and \
            (root / "tools" / "rife" / "rife-v4.6" / "flownet.bin").exists()
    dest = root / item["dest"]
    return dest.exists() and (not item.get("size") or dest.stat().st_size == item["size"])


def check_space(root: Path, pending, space):
    need = 0
    for i in pending:
        p = root / i["dest"]
        part = p.with_name(p.name + ".part")
        need += i.get("size", 0) - (part.stat().st_size if part.exists() else 0)
    if pending:                                   # 풀어서 설치되는 크기
        need += max(0, space["installed_gb"] * 1e9 - _dir_size(root / "runtime") - _dir_size(root / "tools"))
    free = shutil.disk_usage(root).free
    log(f"  남은 공간 {gb(free)}, 필요 {gb(need)}")
    if free < need + 0.3e9:
        raise InstallError(f"저장 공간이 부족해요. 약 {gb(need + 0.3e9)}가 필요한데 {gb(free)} 남아 있어요. "
                           "공간을 비우거나 다른 드라이브를 골라 다시 설치해 주세요.", "E501")


def _dir_size(p: Path) -> int:
    if not p.exists():
        return 0
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def unpack_ffmpeg(root: Path, zpath: Path):
    tools = root / "tools"
    tools.mkdir(exist_ok=True)
    want = {"bin/ffmpeg.exe": "ffmpeg.exe", "bin/ffprobe.exe": "ffprobe.exe", "LICENSE": "FFmpeg-LICENSE.txt"}
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            rel = info.filename.split("/", 1)[-1]
            if rel in want:
                tmp = tools / (want[rel] + ".partial")
                with z.open(info) as src, open(tmp, "wb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
                os.replace(tmp, tools / want[rel])
    for n in ("ffmpeg.exe", "ffprobe.exe"):
        if not (tools / n).exists():
            raise InstallError("FFmpeg 파일을 풀지 못했어요.", "E601")


def unpack_rife(root: Path, zpath: Path):
    """RIFE 배포 파일에서 실행 파일, vcomp140.dll, rife-v4.6 모델만 꺼낸다 (나머지 모델은 쓰지 않음)."""
    dst = root / "tools" / "rife"
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "rife-v4.6").mkdir(parents=True)
    want = {"rife-ncnn-vulkan.exe", "vcomp140.dll", "LICENSE", "rife-v4.6/flownet.bin", "rife-v4.6/flownet.param"}
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            rel = info.filename.split("/", 1)[-1]
            if rel in want:
                out = dst / (rel if rel != "LICENSE" else "rife-ncnn-vulkan-LICENSE.txt")
                with z.open(info) as src, open(out, "wb") as f:
                    shutil.copyfileobj(src, f, CHUNK)
    for n in ("rife-ncnn-vulkan.exe", "rife-v4.6/flownet.bin", "rife-v4.6/flownet.param"):
        if not (dst / n).exists():
            raise InstallError("RIFE 파일을 풀지 못했어요.", "E602")


# 받은 pip 파일(wheel)에서 pip 를 불러와 실행한다. "whl\pip" 를 바로 실행하면 실행 이름이 "pip" 가 되어,
# Windows 의 pip 가 자기 자신을 설치하는 것을 거부한다 (pip 의 protect_pip_from_modification_on_windows).
PIP_FROM_WHEEL = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "from pip._internal.cli.main import main; sys.exit(main())")


def pip_install(py: Path, wheels, log_path: Path, extra=()):
    pipwhl = next((w for w in wheels if w.name.startswith("pip-")), None)
    runner = [str(py), "-c", PIP_FROM_WHEEL, str(pipwhl)] if pipwhl else [str(py), "-m", "pip"]
    cmd = [*runner, "install", "--no-index", "--no-deps", "--no-warn-script-location",
           "--disable-pip-version-check", "--no-input", *extra, *map(str, wheels)]
    log("  " + " ".join(cmd))
    with open(log_path, "a", encoding="utf-8", errors="replace") as lf:
        r = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, creationflags=0x08000000 if IS_WIN else 0)
    if r.returncode != 0:
        raise InstallError("부품을 설치하지 못했어요. 자세한 내용은 설치 폴더의 logs\\install.log 에 있어요.", "E701")


VERIFY_CODE = r"""
import json, sys
out = {}
import numpy, cv2, webview
out['numpy'] = numpy.__version__
out['cv2'] = cv2.__version__
if sys.platform == 'win32':
    import pythonnet
    pythonnet.load('netfx')
    import clr
    out['clr'] = 'ok'
import nfc.engine, nfcapp.app
out['app'] = 'ok'
print('NFC_VERIFY ' + json.dumps(out))
"""


def verify(py: Path, root: Path):
    """부품을 불러올 수 있는지, FFmpeg 와 RIFE 가 실제로 돌아가는지 확인한다."""
    nw = 0x08000000 if IS_WIN else 0
    r = subprocess.run([str(py), "-c", VERIFY_CODE], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=str(root), creationflags=nw)
    log("  확인 출력:\n" + (r.stdout or "") + (r.stderr or ""))
    line = next((l for l in (r.stdout or "").splitlines() if l.startswith("NFC_VERIFY ")), None)
    if r.returncode != 0 or not line:
        raise InstallError("설치한 부품을 불러오지 못했어요. 자세한 내용은 설치 폴더의 logs\\install.log 에 있어요.", "E801")
    info = json.loads(line[len("NFC_VERIFY "):])
    ext = ".exe" if IS_WIN else ""
    f = subprocess.run([str(root / "tools" / f"ffprobe{ext}"), "-version"], capture_output=True, text=True,
                       errors="replace", creationflags=nw)
    if f.returncode != 0:
        raise InstallError("FFmpeg 를 실행하지 못했어요. 자세한 내용은 설치 폴더의 logs\\install.log 에 있어요.", "E803")
    info.update(rife_check(py, root))
    return info


RIFE_TEST = r"""
import sys, numpy as np, cv2
d = sys.argv[1]
y, x = np.mgrid[0:144, 0:256]
a = ((x * 3 + y * 2) % 256).astype(np.uint8)
for n, img in (("a.png", a), ("b.png", np.roll(a, 6, axis=1))):
    cv2.imencode(".png", cv2.merge([img, img, img]))[1].tofile(d + "/" + n)
"""


def rife_check(py: Path, root: Path):
    """작은 시험 그림 두 장으로 RIFE 를 그래픽카드에서 돌려 본다."""
    import tempfile
    nw = 0x08000000 if IS_WIN else 0
    rdir = root / "tools" / "rife"
    exe = rdir / ("rife-ncnn-vulkan.exe" if IS_WIN else "rife-ncnn-vulkan")
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([str(py), "-c", RIFE_TEST, d], check=True, creationflags=nw)
        r = subprocess.run([str(exe), "-0", f"{d}/a.png", "-1", f"{d}/b.png", "-o", f"{d}/o.png",
                            "-m", str(rdir / "rife-v4.6"), "-g", "0"],
                           capture_output=True, text=True, errors="replace", creationflags=nw)
        log("  RIFE 시험 출력:\n" + (r.stdout or "") + (r.stderr or ""))
        made = Path(d, "o.png").exists()
    # 첫 줄 예: [0 NVIDIA GeForce GTX 1660 SUPER]  queueC=2[8]  queueG=0[16]  queueT=1[2]
    dev = next((l for l in (r.stderr or "").splitlines() if l.startswith("[0 ")), "")
    name = dev[3:dev.find("]")] if "]" in dev else ""
    if r.returncode != 0 or not made:
        raise InstallError("RIFE 보간이 그래픽카드에서 돌아가지 않아요. NVIDIA 드라이버를 최신 버전으로 업데이트하고 "
                           "PC를 다시 시작한 뒤 설치 파일을 다시 실행해 주세요.", "E802")
    if "NVIDIA" not in name.upper() and not os.environ.get("NOFRAMECAT_ALLOW_ANY_GPU"):
        raise InstallError(f"RIFE 가 NVIDIA 그래픽카드가 아닌 장치({name or '알 수 없음'})에서 실행됐어요. "
                           "NVIDIA 드라이버를 최신 버전으로 업데이트한 뒤 다시 설치해 주세요.", "E804")
    return {"gpu": name}


def save_state(root: Path, manifest: dict, installed: dict, check=None):
    (root / "setup").mkdir(exist_ok=True)
    tmp = root / "setup" / "installed.json.partial"
    tmp.write_text(json.dumps(
        {"version": manifest["version"],
         "time": time.strftime("%Y-%m-%d %H:%M:%S"), "complete": check is not None, "check": check or {},
         "items": installed}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, root / "setup" / "installed.json")


def main(argv=None):
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--variant", default="vk")
    ap.add_argument("--result")
    ap.add_argument("--keep-downloads", action="store_true")
    ap.add_argument("--test-target", help="시험용: Windows 가 아닌 곳에서 pip --target 으로 설치")
    a = ap.parse_args(argv)
    if IS_WIN:
        try:
            sys.stdout.reconfigure(encoding="mbcs", errors="replace", line_buffering=True)
        except Exception:
            pass
    root = Path(a.dir).resolve()
    (root / "logs").mkdir(parents=True, exist_ok=True)
    LOG = root / "logs" / "install.log"
    log(f"===== 설치 시작 python={sys.version.split()[0]} dir={root}")
    try:
        manifest = json.loads((Path(__file__).with_name("manifest.json")).read_text(encoding="utf-8"))
        space = manifest["space"]
        items = pick_items(manifest)
        dl = root / "downloads"
        site = Path(a.test_target) if a.test_target else root / "runtime" / "python" / "Lib" / "site-packages"
        installed = load_installed(root)
        pending = [i for i in items if not already_installed(root, i, installed, site)]
        skipped = len(items) - len(pending)
        if IS_WIN:
            ensure_windows_parts(dl)
        check_space(root, pending, space)

        total = sum(i.get("size", 0) for i in pending)
        say(f"[2/5] 파일 받기 ({gb(total)})" + (f" · 같은 버전 {skipped}개는 건너뜀" if skipped else ""))
        for i in pending:
            download(i, root / i["dest"])

        for i in pending:   # 모델은 받으면서 지문값을 확인했으므로 바로 기록
            if i["dest"].startswith("models/"):
                installed[i["id"]] = i["sha256"]
        save_state(root, manifest, installed)

        say("[3/5] FFmpeg·RIFE 풀기")
        did = False
        for tid, fn in (("ffmpeg", unpack_ffmpeg), ("rife", unpack_rife)):
            it = next((i for i in pending if i["id"] == tid), None)
            if it:
                fn(root, root / it["dest"])
                installed[tid] = it["sha256"]
                save_state(root, manifest, installed)
                (root / it["dest"]).unlink(missing_ok=True)
                did = True
        if not did:
            say("  같은 버전이 있어서 건너뜀")

        say("[4/5] 부품 설치")
        wheels = [root / i["dest"] for i in pending if i.get("wheel")]
        py = Path(sys.executable)
        extra = ()
        if a.test_target:
            extra = ("--target", a.test_target, "--platform", "win_amd64", "--python-version", "3.14",
                     "--only-binary=:all:", "--implementation", "cp", "--upgrade")
        if wheels:
            pip_install(py, wheels, LOG, extra)
        else:
            say("  같은 버전이 있어서 건너뜀")
        if not a.test_target:
            shutil.copytree(Path(__file__).with_name("proxy_tools"), site / "proxy_tools", dirs_exist_ok=True)
        for i in pending:   # 설치를 마친 부품을 기록 (중간에 멈추면 다음에 이어서)
            installed[i["id"]] = i["sha256"]

        say("[5/5] 그래픽카드에서 실행 확인")
        if a.test_target:
            info = {"test": True}
        else:
            info = verify(py, root)
            say(f"  RIFE 실행 확인: {info.get('gpu', '?')} · OpenCV {info.get('cv2')}")
        if not a.keep_downloads:
            shutil.rmtree(dl, ignore_errors=True)
        save_state(root, manifest, installed, info)
        say("설치를 마쳤어요.")
        write_result(a.result, True, "설치를 마쳤어요.")
        return 0
    except InstallError as e:
        log("오류 " + e.code + ": " + e.message)
        say("오류: " + e.message)
        write_result(a.result, False, e.message, e.code)
        return 1
    except Exception as e:  # 예상하지 못한 오류
        log("예상하지 못한 오류:\n" + traceback.format_exc())
        msg = f"설치 중 예상하지 못한 문제가 생겼어요. 자세한 내용은 설치 폴더의 logs\\install.log 에 있어요. ({type(e).__name__})"
        say("오류: " + msg)
        write_result(a.result, False, msg, "E999")
        return 1


if __name__ == "__main__":
    sys.exit(main())

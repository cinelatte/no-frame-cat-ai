"""NO FRAME CAT 설정값."""
import os
import sys
from pathlib import Path

APP_NAME = "NO FRAME CAT"
APP_FOLDER_NAME = "NoFrameCat"
APP_VERSION = "0.1.11"
APP_SUB = "영상 이어 붙이기와 컬러 수정"

MAX_VIDEOS = 4
SUPPORTED_EXTENSIONS = (".mp4", ".mov", ".m4v", ".mkv", ".webm")

PREVIEW_SECONDS = 1.0          # 미리보기: 이음매 앞뒤 1초
PREVIEW_SIZE = (640, 360)      # 미리보기 화면 크기
PREVIEW_JPEG_QUALITY = 82

TRIM_WIDTH = 480              # 자르기 창 프레임 폭
TRIM_JPEG_QUALITY = 78

RIFE_MODEL = "rife-v4.6"


def app_dir() -> Path:
    """프로그램 폴더. 환경변수 NOFRAMECAT_HOME 으로 바꿀 수 있다(개발·시험용)."""
    env = os.environ.get("NOFRAMECAT_HOME")
    if env:
        return Path(env)
    return Path(sys.argv[0]).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def tools_dir() -> Path:
    return app_dir() / "tools"


def logs_dir() -> Path:
    return app_dir() / "logs"


def rife_paths():
    """RIFE 실행 파일과 모델 폴더. 환경변수 NOFRAMECAT_RIFE 로 폴더를 바꿀 수 있다."""
    base = Path(os.environ.get("NOFRAMECAT_RIFE", tools_dir() / "rife"))
    exe = base / ("rife-ncnn-vulkan.exe" if sys.platform == "win32" else "rife-ncnn-vulkan")
    return exe, base / RIFE_MODEL


def ffmpeg_paths():
    """설치 폴더 tools 안의 ffmpeg 를 쓰고, 없으면 시스템에 설치된 것을 쓴다."""
    ext = ".exe" if sys.platform == "win32" else ""
    ff, fp = tools_dir() / f"ffmpeg{ext}", tools_dir() / f"ffprobe{ext}"
    if ff.exists() and fp.exists():
        return str(ff), str(fp)
    return "ffmpeg", "ffprobe"

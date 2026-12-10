"""NO BGM CAT 설정값.

분리 강도는 BandIt 비율을 섞는 정도(w)로 정한다.
  음악 비율 = (1 - w) * sqrt(BandIt 비율 * TIGER 비율) + w * BandIt 비율
  기본값(중간)  w = 0.50
  더 강하게     w = 0.75

'대사만 남기기'(배경음악 + 효과음·주변 소리 지우기)는 두 모델의 대사 판별 비율을 섞어 대사만 남긴다.
  대사 비율 = (1 - w) * (BandIt + TIGER)/2 + w * sqrt(BandIt * TIGER)   (w 가 클수록 엄격)
"""
import os
import sys
from pathlib import Path

APP_NAME = "NO BGM CAT"
APP_FOLDER_NAME = "NoBgmCat"
APP_VERSION = "0.4.1"

OUTPUT_SUFFIX = "_NoBgmCat"
STRONG_SUFFIX = "_strong"
VOICE_SUFFIX = "_voice"
CLEAN_SUFFIX = "_clean"
LOUD_SUFFIX = "_loud"
AUDIO_FORMATS = ("mp3", "wav")

STRENGTH_DEFAULT = 0.50
STRENGTH_STRONG = 0.75

# 원래 음량으로 키우기: 원본 음량(LUFS)까지 키우되 최대 +12dB, 최고점은 약 -1.5dBFS 로 제한
LOUD_MAX_GAIN_DB = 12.0
LOUD_LIMIT = 0.8414

VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
AUDIO_EXTENSIONS = (".mp3", ".wav")
SUPPORTED_EXTENSIONS = VIDEO_EXTENSIONS + AUDIO_EXTENSIONS

# 파일 선택 창의 형식 목록. pywebview 는 설명에 글자·숫자·띄어쓰기만 허용한다 (가운뎃점 '·' 같은 기호를 넣으면
# 창이 아예 열리지 않음). build/check_app.py 가 설치 파일을 만들기 전에 검사한다.
FILE_DIALOG_TYPES = ("영상과 소리 파일 (" + ";".join("*" + e for e in SUPPORTED_EXTENSIONS) + ")", "모든 파일 (*.*)")

# 편집 탭: MP3·WAV 는 자르고 이어 붙여 원본이름_edit, 영상은 구간 채우기만 해서 원본이름_fill (같은 이름이 있으면 _2, _3 …)
EDIT_DIALOG_TYPES = ("소리와 영상 파일 (" + ";".join("*" + e for e in AUDIO_EXTENSIONS + VIDEO_EXTENSIONS) + ")", "모든 파일 (*.*)")
EDIT_SUFFIX = "_edit"
EDIT_CROSSFADES = (0.0, 0.01, 0.1, 0.5, 1.0)   # 이음매 겹침(초) 고르기
EDIT_DEFAULT_CROSSFADE = 0.01

# 처리 설정 (창의 '처리 설정'에서 바꿈, 처음엔 모두 꺼짐)
DEFAULT_SETTINGS = {"voice": False, "denoise": False, "loud": False}

# 모델 처리 단위
BANDIT_SR = 48000
BANDIT_CHUNK_S = 8.0
BANDIT_HOP_S = 4.0
TIGER_SR = 44100
TIGER_CHUNK_S = 12.0
TIGER_HOP_S = 4.0

# 음악 비율 계산(STFT)
MASK_NFFT = 2048
MASK_HOP = 512
MASK_BLOCK_S = 30.0          # 긴 영상은 30초 단위로 나눠 계산
MASK_MARGIN = 4 * MASK_NFFT  # 블록 경계 앞뒤 여유

# 공식 가중치 출처 (설치 단계에서 이 주소에서 받는다)
BANDIT_WEIGHTS_FILE = "bandit-v2-multi.ckpt"
BANDIT_WEIGHTS_URL = "https://zenodo.org/records/12701995/files/checkpoint-multi.ckpt?download=1"
BANDIT_WEIGHTS_SHA256 = "abcfccf65446752a057f4a302c941479a54b7560ebf8d7bca039d2ea98e64cfc"
TIGER_WEIGHTS_FILE = "tiger-dnr.safetensors"
TIGER_WEIGHTS_URL = "https://huggingface.co/JusperLee/TIGER-DnR/resolve/main/model.safetensors"
TIGER_CONFIG_FILE = "tiger-dnr-config.json"
TIGER_CONFIG_URL = "https://huggingface.co/JusperLee/TIGER-DnR/resolve/main/config.json"
DF_DIR = "DeepFilterNet3"   # 잡음 제거 모델 (MIT / Apache 2.0)


def app_dir() -> Path:
    """프로그램 폴더. 환경변수 NOBGMCAT_HOME 으로 바꿀 수 있다(개발·테스트용)."""
    env = os.environ.get("NOBGMCAT_HOME")
    if env:
        return Path(env)
    return Path(sys.argv[0]).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def models_dir() -> Path:
    return Path(os.environ.get("NOBGMCAT_MODELS", app_dir() / "models"))


def cache_dir() -> Path:
    return app_dir() / "cache"


def logs_dir() -> Path:
    return app_dir() / "logs"


def tools_dir() -> Path:
    return app_dir() / "tools"

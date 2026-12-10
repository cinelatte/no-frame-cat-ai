"""설치 파일을 만들기 전 검사 (build_installer.sh 가 실행).
- 파일 선택 창 형식 목록이 pywebview 규칙에 맞는지 (맞지 않으면 파일 선택 창이 열리지 않음)
- 프로그램 코드가 문법 오류 없이 컴파일되는지"""
import compileall
import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from nobgmcat import config  # noqa: E402  (config 는 다른 부품 없이 불러올 수 있다)

# pywebview 6.x webview/util.py parse_file_type 과 같은 규칙
VALID = r"^([\w ]+)\((\*(?:\.(?:\w+|\*))*(?:;\*(?:\.(?:\w+|\*))*)*)\)$"
bad = [t for t in config.FILE_DIALOG_TYPES + config.EDIT_DIALOG_TYPES if not re.search(VALID, t)]
if bad:
    sys.exit(f"파일 선택 창 형식이 잘못됨: {bad}")
if not compileall.compile_dir(str(APP / "nobgmcat"), quiet=1, force=True, legacy=False):
    sys.exit("프로그램 코드 컴파일 실패")
print("check ok:", config.APP_VERSION, config.FILE_DIALOG_TYPES[0])

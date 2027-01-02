#!/bin/sh
# 편집 미리보기 묶음:  sh lab/editor_preview/make_zip.sh  → dist/NoFrameCat_편집미리보기.zip
# 다른 사용자에게 줄 묶음:  sh lab/editor_preview/make_zip.sh 배포 팩열쇠.key 사전팩.nfcdict  → dist/NoFrameCat_배포.zip
#   사전 폴더 읽기와 팩 만들기를 빼고, 팩을 여는 열쇠와 기본 사전 팩을 넣는다. 열쇠와 팩은 저장소에 두지 않는다
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
W=$(mktemp -d)
for p in "mpv==1.0.8" "py7zr==1.1.4" texttable "pycryptodomex>=3.20.0" "brotli>=1.2.0" psutil \
         "pyppmd>=1.3.1" "pybcj>=1.0.6" "multivolumefile>=0.2.3" "inflate64>=1.0.4"; do
  pip download "$p" --no-deps --platform win_amd64 --python-version 3.14 --implementation cp \
      --abi cp314 --abi abi3 --abi none --only-binary=:all: -d "$W" -q
done
NO=$(sed -n 's/^BUILD = "\([^"]*\)".*/\1/p' "$ROOT/app/nfcedit/__init__.py"); [ -n "$NO" ] || { echo "판 번호를 읽지 못했습니다"; exit 1; }
F="NoFrameCat 편집미리보기 중간본$NO"            # 판마다 폴더 이름이 달라 옛 판과 섞이지 않게 (중간본 61-2)
S=$(mktemp -d)/"$F"
mkdir -p "$S/app/lib" "$S/app/ui"
for w in "$W"/*.whl; do python3 -m zipfile -e "$w" "$S/app/lib/"; done
rm -rf "$S/app/lib/"*.dist-info "$W"
cp -r "$ROOT/app/nfc" "$ROOT/app/nfcore" "$ROOT/app/nfcedit" "$ROOT/app/nfsound" "$ROOT/app/ui2" "$ROOT/app/run_editor.py" "$S/app/"
mkdir -p "$S/app/bgm" && cp -r "$ROOT/bgm/app/nobgmcat" "$S/app/bgm/"     # 배경음악 없애기 코드
cp "$ROOT/bgm/build/installer/manifest.json" "$S/app/bgm/manifest.json"   # 부품 받을 목록 (NO BGM CAT과 한 곳)
cp -r "$ROOT/app/ui/fonts" "$S/app/ui/"
[ -d "$ROOT/app/assets/icon" ] && mkdir -p "$S/app/assets" && cp -r "$ROOT/app/assets/icon" "$S/app/assets/"
mkdir -p "$S/app/assets" && cp -r "$ROOT/app/assets/models" "$S/app/assets/"          # 얼굴 찾기 (옷 색만 맞추기)
cp "$HERE/편집 미리보기 시작.bat" "$HERE/읽어보기.txt" "$S/"
NAME=NoFrameCat_편집미리보기
rm -f "$S/app/nfcedit/packkey.py"
if [ "$1" = "배포" ]; then
  [ -f "$2" ] && [ -f "$3" ] || { echo "쓰는 법: make_zip.sh 배포 팩열쇠.key 사전팩.nfcdict"; exit 1; }
  NAME=NoFrameCat_배포
  rm -f "$S/app/nfcedit/dictmake.py"
  python3 - "$2" "$S/app/nfcedit/packkey.py" <<'PY'
import sys
k = open(sys.argv[1], encoding="ascii").read().strip()
assert len(bytes.fromhex(k)) == 32, "열쇠 파일이 올바르지 않습니다"
open(sys.argv[2], "w", encoding="ascii").write(f'KEY = "{k}"\n')
PY
  mkdir -p "$S/app/assets/dict" && cp "$3" "$S/app/assets/dict/기본.nfcdict"
fi
find "$S" -name __pycache__ -type d -prune -exec rm -rf {} +
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/$NAME.zip"
rm -f "$OUT"
(cd "$(dirname "$S")" && python3 -c "
import os, sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    for b, _, fs in os.walk(sys.argv[2]):
        for f in fs:
            p = os.path.join(b, f); z.write(p, p)
" "$OUT" "$F")
ls -la "$OUT"

#!/bin/sh
# 재생 시험 묶음 만들기:  sh lab/playtest/make_zip.sh  → dist/NoFrameCat_재생시험.zip
# Windows Python 3.14용 부품(mpv 연결, 7z 풀기, CPU 측정)을 받아 app/lib 에 풀어 넣는다.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
W=$(mktemp -d)
for p in "mpv==1.0.8" "py7zr==1.1.4" texttable "pycryptodomex>=3.20.0" "brotli>=1.2.0" psutil \
         "pyppmd>=1.3.1" "pybcj>=1.0.6" "multivolumefile>=0.2.3" "inflate64>=1.0.4"; do
  pip download "$p" --no-deps --platform win_amd64 --python-version 3.14 --implementation cp \
      --abi cp314 --abi abi3 --abi none --only-binary=:all: -d "$W" -q
done
rm -rf "$HERE/app/lib" && mkdir -p "$HERE/app/lib"
for w in "$W"/*.whl; do python3 -m zipfile -e "$w" "$HERE/app/lib/"; done
mv "$HERE/app/lib/mpv.py" "$HERE/app/mpv.py"
rm -rf "$HERE/app/lib/mpv-"*.dist-info "$W"
S=$(mktemp -d)/"NoFrameCat 재생시험"
mkdir -p "$S"
cp -r "$HERE/app" "$HERE/재생시험 시작.bat" "$HERE/읽어보기.txt" "$S/"
rm -rf "$S/app/libmpv"
find "$S" -name __pycache__ -type d -prune -exec rm -rf {} +
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/NoFrameCat_재생시험.zip"
rm -f "$OUT"
(cd "$(dirname "$S")" && python3 -c "
import os, sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    for b, _, fs in os.walk(sys.argv[2]):
        for f in fs:
            p = os.path.join(b, f); z.write(p, p)
" "$OUT" "NoFrameCat 재생시험")
ls -la "$OUT"

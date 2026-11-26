#!/bin/sh
# NO FRAME CAT setup.exe 만들기 (Linux/Windows 의 makensis 3.x)
#   sh build/build_installer.sh   → dist/NoFrameCat_Setup_<버전>.exe
set -e
export LANG=C.UTF-8 LC_ALL=C.UTF-8
ROOT=$(cd "$(dirname "$0")/.." && pwd)
INS="$ROOT/build/installer"
STAGE="$INS/stage"
OUT="$ROOT/dist"
rm -rf "$STAGE" && mkdir -p "$STAGE/setup" "$OUT"
cd "$ROOT/app"
cp -r nfcapp nfc ui assets third_party_licenses THIRD_PARTY_NOTICES.md "$STAGE/"
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$INS/install.py" "$INS/manifest.json" "$STAGE/setup/"
cp -r "$INS/proxy_tools" "$STAGE/setup/"
cd "$INS"
VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$ROOT/app/nfcapp/config.py")
makensis -V2 -DSTAGE="$STAGE" -DVERSION="$VERSION" shortcut.nsi
makensis -V2 -DSTAGE="$STAGE" -DVERSION="$VERSION" -DOUTFILE="$OUT/NoFrameCat_Setup_$VERSION.exe" installer.nsi
sha256sum "$OUT/NoFrameCat_Setup_$VERSION.exe"

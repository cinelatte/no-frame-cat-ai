#!/bin/sh
# NO BGM CAT setup.exe 만들기 (Linux/Windows 의 makensis 3.x)
#   sh build/build_installer.sh   → dist/NoBgmCat_Setup_<버전>.exe
set -e
export LANG=C.UTF-8 LC_ALL=C.UTF-8
ROOT=$(cd "$(dirname "$0")/.." && pwd)
INS="$ROOT/build/installer"
STAGE="$INS/stage"
OUT="$ROOT/dist"
rm -rf "$STAGE" && mkdir -p "$STAGE/setup" "$OUT"
python3 "$ROOT/build/check_app.py"
cd "$ROOT/app"
cp -r nobgmcat ui assets third_party_licenses THIRD_PARTY_NOTICES.md "$STAGE/"
find "$STAGE" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$INS/install.py" "$INS/manifest.json" "$STAGE/setup/"
cp -r "$INS/proxy_tools" "$STAGE/setup/"
cd "$INS"
VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$ROOT/app/nobgmcat/config.py")
makensis -V2 -DSTAGE="$STAGE" -DVERSION="$VERSION" shortcut.nsi
makensis -V2 -DSTAGE="$STAGE" -DVERSION="$VERSION" -DOUTFILE="$OUT/NoBgmCat_Setup_$VERSION.exe" installer.nsi
sha256sum "$OUT/NoBgmCat_Setup_$VERSION.exe"

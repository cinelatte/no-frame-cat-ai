#!/bin/sh
# 새 작업 공간에서 시험 환경을 한 번에 준비한다 (docs/HANDOFF.md 3장).
#   sh lab/setup_env.sh <컷모음 폴더> [작업 폴더=/home/claude] [long]
#   컷모음 폴더: 사용자 PC 'E:\Cinematic Movie\침투조 무비\컷모음'의 mp4를 받아 둔 곳 (예: /mnt/user-data/uploads/컷모음)
#   long: 관문(lab/gate.sh)에 쓰는 긴 시험 영상까지 만든다 (약 2.2GB, 몇 분)
# FFmpeg 9.1은 받지 않는다 (받은 실행 파일을 쓰려면 사용자 허락이 필요). 있으면 PATH에 넣는 줄을, 없으면 받는 방법을 보여 준다.
set -e
SRC=${1:?컷모음 폴더}; W=${2:-/home/claude}; HERE=$(cd "$(dirname "$0")" && pwd)
[ -d "$SRC" ] || { echo "컷모음 폴더가 없습니다: $SRC"; exit 1; }
SRC=$(cd "$SRC" && pwd)
# 1) 파이썬 (프로그램이 쓰는 것과 같은 꾸러미만 — 창 라이브러리 없이)
[ -x "$W/pcenv/bin/python" ] || python3 -m venv "$W/pcenv"
"$W/pcenv/bin/pip" install -q numpy opencv-python-headless pillow scipy pyflakes
# 2) 컷 31개를 영화 순서의 번호 이름으로 (파일이 아니라 바로가기)
mkdir -p "$W/nfc_set/clips"; n=0; miss=""
for f in scene1 scene2 scene3 scene4 scene5 scene6 scene7_cut1 scene7_cut2 scene7_cut3 scene_cut4:scene7_cut4 scene8_cut1 scene8_cut2 scene8_cut3 scene8_cut4 \
         scene9_cut1 scene9_cut2 scene9_cut3 scene9_cut4 scene9cut5_cut1 scene9cut5_cut2 scene9cut5_cut3 Scene10_Cut1 scene10_cut2-1 scene10_Cut2-2 \
         S11_cut1_A:scene11_cut1_A scene11_cut1_b scene11_cut1_c S11_cut2_a:scene11_cut2_a scene11_cut2_b scene11_cut2_c scene11_cut2_d; do
  n=$((n + 1)); a=${f%%:*}; b=${f##*:}
  if [ -f "$SRC/${a}_1080.mp4" ]; then ln -sf "$SRC/${a}_1080.mp4" "$W/nfc_set/clips/$(printf %02d $n)_${b}_1080.mp4"; else miss="$miss ${a}_1080.mp4"; fi
done
echo "컷 $(ls "$W/nfc_set/clips" | wc -l) / 31"; [ -z "$miss" ] || echo "없는 컷:$miss"
# 3) FFmpeg: 사용자 PC와 같은 9.1
FF=$(ls -d /tmp/ff91/*/bin 2>/dev/null | head -1)
if [ -n "$FF" ]; then echo "모든 명령 앞에:  export PATH=$FF:\$PATH"; PATH=$FF:$PATH; export PATH
else echo "FFmpeg 9.1이 없습니다 (지금: $(ffmpeg -version 2>/dev/null | head -1 | cut -c1-40))."
     echo "사용자 허락을 받은 뒤:  mkdir -p /tmp/ff91 && curl -L https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-linux64-gpl-9.1.tar.xz | tar xJ -C /tmp/ff91"; fi
# 4) 화면 시험 도구
python3 -c "import playwright, PIL, numpy" 2>/dev/null && echo "화면 시험: 준비됨 (system python3 + playwright)" || echo "화면 시험: python3에 playwright·pillow·numpy가 필요합니다"
[ "$3" = long ] && { bash "$HERE/make_long.sh" "$W/nfc_set/clips" "$W/nfc_long"; echo "긴 시험 영상: $(du -sh "$W/nfc_long" | cut -f1)"; }
echo "단위 시험:  cd app && $W/pcenv/bin/python -m unittest tests.test_core"

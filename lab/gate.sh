#!/bin/sh
# 판을 보내기 전마다: 단위 시험 → 긴 영상·여러 fps·4K·50개 시간 기준 → 긴 타임라인 화면. 하나라도 넘으면 보내지 않는다.
#   sh lab/gate.sh <시험 영상 폴더> [파이썬]      (시험 영상은 lab/make_long.sh로 만든다)
set -e
L=${1:?시험 영상 폴더}; PY=${2:-python3}; cd "$(dirname "$0")/.."
(cd app && $PY -m unittest tests.test_core 2>&1 | tail -3 | tee /tmp/gate1.txt); grep -q "^OK" /tmp/gate1.txt
$PY lab/90_check_all.py "$L" "2분30,2분30b,2분24,10분30,들쭉날쭉,60,4K,세로,50개" quick 2>/dev/null | grep "──\|누름:\|기준\|넘음\|/" | tee /tmp/gate2.txt; grep -q "모두 기준 안" /tmp/gate2.txt
D=$(mktemp -d); NFC_DEV_FILES="$L/L10_24.mp4|$L/L10_30.mp4|$(ls "$L"/fifty/*.mp4 | tr '\n' '|')" $PY lab/devserver2.py 8783 "$D" >/dev/null 2>&1 & S=$!
sleep 4; python3 lab/92_long_ui.py http://127.0.0.1:8783 | tee /tmp/gate3.txt; pkill -P $S; kill $S; grep -q "모두 통과" /tmp/gate3.txt
echo "보내도 됨"

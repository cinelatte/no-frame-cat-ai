#!/bin/bash
# 전체 점검용 긴 영상 만들기 (중간본 45): make_long.sh <컷 폴더> <만들 폴더>
set -e
F="ffmpeg -v error -y"; X="-c:v libx264 -preset ultrafast -crf 20 -pix_fmt yuv420p"
mkdir -p "$2"; C=$(cd "$1" && pwd); cd "$2"
# 서로 다른 컷 20개를 1080p24로 이어 2분 원본 (소리는 물결 소리)
i=0; L=""; for f in $(ls $C/*.mp4 | head -24); do i=$((i+1)); [ -f p$i.mp4 ] || $F -i "$f" -an -vf "scale=1920:1080,fps=24,setpts=PTS-STARTPTS" $X p$i.mp4; echo "file 'p$i.mp4'"; done > l.txt
$F -f concat -safe 0 -i l.txt -f lavfi -i "sine=frequency=220:sample_rate=48000,tremolo=f=0.7:d=0.8" -t 120 -map 0:v -map 1:a $X -c:a aac m24.mp4
$F -i m24.mp4 -vf fps=30 $X -c:a copy m30.mp4                      # 복사 프레임형
$F -i m24.mp4 -vf "minterpolate=fps=30:mi_mode=blend" $X -c:a copy m30b.mp4
$F -stream_loop 4 -i m30.mp4 -c copy L10_30.mp4; $F -stream_loop 4 -i m24.mp4 -c copy L10_24.mp4
$F -i m24.mp4 -t 30 -vf "scale=3840:2160,fps=30" $X -c:a copy K4_30.mp4
$F -i m24.mp4 -t 60 -vf "crop=608:1080,scale=1080:1920,fps=30" $X -c:a copy V_30.mp4
$F -i m24.mp4 -t 20 -an -c:v copy S_24.mp4
$F -i m24.mp4 -t 60 -vf fps=60 $X -c:a copy F60.mp4; $F -i m24.mp4 -t 60 -vf fps=25 $X -c:a copy F25.mp4
$F -i m24.mp4 -t 30 -vf "fps=30,select='not(eq(mod(n,7),3))'" -fps_mode vfr $X -c:a copy VFR.mp4
$F -i m24.mp4 -t 20 -vf fps=30000/1001 -c:v libx265 -preset ultrafast -x265-params log-level=error -tag:v hvc1 -c:a copy H265_2997.mp4
$F -i m24.mp4 -t 20 -c:v libx264 -preset ultrafast -c:a pcm_s16le MOV.mov
mkdir -p fifty; for n in $(seq 1 50); do $F -ss $((n*2)) -i m30.mp4 -t 5 $X -c:a aac fifty/c$(printf %02d $n).mp4; done
$F -i m30b.mp4 -t 25 -c copy LS.mp4; for x in "V_30 VS" "K4_30 KS" "F25 FS"; do set -- $x; $F -i $1.mp4 -t 8 $X -c:a aac $2.mp4; done

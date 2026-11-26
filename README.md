# NO FRAME CAT

Seedance 등으로 이어서 생성한 영상 2~4개를 이음매가 자연스럽게 잘라 붙이는 프로그램.

## 진행 상태

- 1단계 (핵심 기술 시험): 완료
- 2단계 (처리 로직): 완료
- 3단계 (창 프로그램): 완료 — 노캣 그림(`app/ui/img/nocat-frame.png`)과 아이콘(`app/assets/icon/NoFrameCat.ico`) 적용
- 4단계 (설치 파일): 다음

## 구성

| 파일 | 하는 일 |
|---|---|
| `app/nfcapp/app.py` | 창 프로그램 (pywebview, NO BGM CAT 과 같은 구조) |
| `app/nfcapp/session.py` | 창과 엔진 사이의 상태 관리 (목록, 후보 찾기, 미리보기, 이어 붙이기, 중지) |
| `app/nfcapp/config.py` | 설정 (최대 4개, 미리보기 크기, RIFE·FFmpeg 위치) |
| `app/ui/` | 창 화면 (HTML·CSS·JS, Pretendard 글꼴) |
| `app/nfc/engine.py` | 창 프로그램이 쓰는 입구. `Job(영상 목록)` → `analyze()` 후보 찾기 → `preview()` 미리보기 → `render()` 저장 |
| `app/nfc/extras.py` | 마지막 프레임 PNG(`_lastframe`), 마지막 2초 영상(`_tail`) 저장 |
| `app/nfc/candidates.py` | 이음매 후보 찾기 (1차 거르기 → 정밀 점수 → 한 프레임 단위 다듬기) |
| `app/nfc/seam.py` | 이음매 하나의 처리 계획 (색 맞춤, 위치 맞춤, 보간 구간) |
| `app/nfc/color.py` | 색·밝기 맞춤 |
| `app/nfc/align.py` | 위치 맞춤 (화면 밀기 + 확대, 확대 한도 5%) |
| `app/nfc/morph.py` | 보간 (RIFE, 없으면 OpenCV 대체) |
| `app/nfc/io.py` | 영상 읽기·쓰기, 규격 변환, 파일 이름 |
| `lab/` | 시험 스크립트 |

## 정한 규칙

- 결과 파일: 첫 번째 영상과 같은 폴더에 `첫영상이름_NoFrameCat.mp4`
- 마지막 프레임: `원본이름_lastframe.png` (원본 해상도), 끝부분: `원본이름_tail.mp4` (2초, 소리 포함)
- 같은 이름이 있으면 `이름 (2)`, `이름 (3)` … 으로 새로 저장
- 화질: x264 CRF 16, 비트레이트는 원본의 2배 이하. 색 변환은 정밀 설정 (잡음 없이)
- 규격이 다른 영상은 첫 영상의 해상도·초당 프레임 수로 변환. 화면 비율이 다르면 오류
- 색·위치는 이음매마다 바로 앞 영상(보정까지 반영된 결과)에 맞춘다
- 위치 맞춤·보간은 기본으로 켜고 이음매마다 끌 수 있다
- 시간 값은 초당 프레임 수에 맞춰 바뀐다: 탐색 2초, 보정 풀기 1초, 보간 0.2초, 소리 겹침 0.03초

## 2단계 시험 결과

- 정답을 아는 4개 연결 시험(같은 원본을 잘라 색·위치를 일부러 바꾼 영상): 후보 18개 모두 정답 짝
- 후보 찾기 속도: 이음매 하나에 17.5초 → 약 4초 (클라우드 CPU 기준, 결과 동일)
- 저장 화질: 원본 대비 PSNR 41.1dB → 46.8dB (색 변환 정밀 설정 후, 원본을 직접 다시 압축한 것과 같은 수준)
- 마지막 프레임: 원본 마지막 프레임과 픽셀 차이 0
- 끝부분: 정확히 60프레임(2초), 원본 마지막 60프레임과 일치

## 개발용 실행

```sh
cd app
pip install numpy opencv-python-headless pywebview
NOFRAMECAT_RIFE=/rife/폴더 python -m nfcapp.app      # 창 (RIFE 폴더에 rife-ncnn-vulkan 과 rife-v4.6)
python ../lab/devserver.py 8765                       # 창 없이 브라우저로 화면 시험: http://127.0.0.1:8765/index.html?dev
```

RIFE 를 찾지 못하면 보간은 OpenCV 대체 방식으로 처리된다.

## 아이콘

```sh
pip install cairosvg pillow
python build/build_icons.py app/assets/icon build/art/nocat-slate-source.png
```

- 16~48: `build/icon_small.py` 에서 다시 그린 슬레이트 (48·40 은 "NO CAT" 글자, 32 이하는 글자 없이 하늘색 판)
- 64 이상: 원본 NOCAT 슬레이트 그림(`build/art/nocat-slate-source.png`) 축소
- 작업창 그림 원본: `build/art/nocat-frame-source.png` (투명 여백만 잘라 높이 432px 로 `app/ui/img/nocat-frame.png`)

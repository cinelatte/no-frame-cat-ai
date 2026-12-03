# NO BGM CAT

Seedance 등으로 만든 영상(MP4·MOV·M4V·MKV·WebM)과 소리 파일(MP3·WAV)에서 **배경음악을 지우는** Windows 프로그램입니다. (Mac용은 준비 중)
Cinelatte studio / NOCAT production · 비공개 원본 저장소

- 결과: 처리 후 '저장 전'으로 남아 목록에서 원본/결과를 비교해 들어본 뒤 저장 → 원본 옆에 `원본이름_NoBgmCat[_strong][_voice][_clean][_loud].확장자`, 화면은 다시 압축하지 않음, 소리 파일은 원본과 같은 형식
- 분리: BandIt v2 + TIGER-DnR 의 음악 판별 결과를 섞은 비율 마스크 (기본 w=0.50, 더 강하게 w=0.75)
- 처리 설정: 대사만 남기기(`_voice`, 두 모델의 대사 판별 결과), 녹음 잡음 제거(`_clean`, DeepFilterNet3), 원래 음량으로 키우기(`_loud`)
- 편집 탭: MP3·WAV 자르기·이어 붙이기 (지우기·남기기·조각 순서·이음매 겹침·되돌리기·파형 확대), MP3 320kbps 또는 WAV로 `원본이름_edit` 저장 — 원본은 그대로
- 편집 탭(영상): 구간 여러 개를 골라 같은 영상의 비슷한 배경 소리로 채우기 또는 무음으로 비우기, 화면 그대로 `원본이름_fill` 저장
- 필요 사양: NVIDIA GTX 16 시리즈 / RTX 20 시리즈 이상, 드라이버 580 이상, Windows 10 (1803) 이상 64비트

## 폴더

| 경로 | 내용 |
|---|---|
| `app/nobgmcat/` | 프로그램 코드 (`app.py` 창, `jobs.py` 목록·작업, `editor.py` 편집 탭, `separator.py` 분리, `denoise.py` 잡음 제거, `media.py` FFmpeg) |
| `app/nobgmcat/models/` | BandIt(Apache 2.0)·TIGER(MIT)·DeepFilterNet3(MIT/Apache 2.0) 모델 코드 — 바꾼 부분은 각 파일 머리말과 `THIRD_PARTY_NOTICES.md` |
| `app/ui/` | 창 화면 (HTML·CSS·JS — `edit.js` 편집 탭, `player.js` 듣기 막대, Pretendard 글꼴) |
| `app/assets/icon/` | 아이콘 (`NoBgmCat.ico`, Mac용 원본 `icon_1024.png`) |
| `build/build_icons.py` | 아이콘 만들기 (`build/art/nocat-face-source.png` 사용) |
| `build/installer/` | 설치 파일 (NSIS 스크립트, 설치 도우미 `install.py`, 받을 목록 `manifest.json`) |

모델 가중치·PyTorch·FFmpeg 는 저장소에 넣지 않습니다. 설치할 때 `manifest.json` 의 공식 주소에서 받고 SHA-256 지문값을 확인합니다.

## 설치 파일 만들기

NSIS 3 (`makensis`) 가 필요합니다. Linux: `apt install nsis`, Windows: https://nsis.sourceforge.io

```sh
sh build/build_installer.sh      # → dist/NoBgmCat_Setup_<버전>.exe 와 SHA-256 출력
```

설치 흐름: 그래픽카드·드라이버 확인 → 폴더 선택(기본 `%LOCALAPPDATA%\NoBgmCat`) → Python 내장형 받기(curl, certutil 로 지문값 확인)
→ `install.py` 가 나머지를 받아 설치·그래픽카드 실행 확인 → 바탕화면 바로가기, `제거.exe`, Windows '앱' 목록 등록. 시작 메뉴에는 넣지 않습니다.

## 새 버전 내기

1. 코드 수정
2. 버전 올리기: `app/nobgmcat/config.py` 의 `APP_VERSION` 과 `build/installer/manifest.json` 의 `version`
   (설치 파일의 버전 정보와 파일 이름은 `build_installer.sh` 가 `APP_VERSION` 에서 가져옴)
3. `sh build/build_installer.sh` 로 새 설치 파일을 만들고, 출력된 SHA-256 을 배포 페이지에 함께 적기
4. 사용자는 새 설치 파일을 같은 폴더에 다시 설치. `setup/installed.json` 기록과 지문값이 같은 부품·모델은 건너뛰므로 코드만 바뀐 업데이트는 금방 끝남

받을 파일(PyTorch, 부품, FFmpeg, 모델)을 바꿀 때는 `manifest.json` 의 `url`·`sha256`·`size` 를 고칩니다.
Python 버전을 바꿀 때는 `installer.nsi` 의 `PY_URL`·`PY_SHA256` 과 `python314._pth` 이름을 함께 고칩니다 (이 경우 부품도 모두 다시 설치됨).

## 개발용 실행

```sh
cd app
pip install torch numpy safetensors pywebview
NOBGMCAT_MODELS=/모델/폴더 python -m nobgmcat.app          # 창
NOBGMCAT_MODELS=/모델/폴더 python -m nobgmcat.cli 영상.mp4  # 명령줄
```

`NOBGMCAT_ALLOW_CPU=1` 을 주면 그래픽카드 없이(아주 느리게) 시험할 수 있습니다.
모델 폴더에는 `bandit-v2-multi.ckpt`, `tiger-dnr.safetensors`, `tiger-dnr-config.json`, `DeepFilterNet3/config.ini`, `DeepFilterNet3/checkpoints/model_120.ckpt.best` 가 있어야 합니다 (`manifest.json` 주소에서 받기).

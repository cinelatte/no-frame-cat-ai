# NO FRAME CAT — 사용한 모델과 도구

NO FRAME CAT은 아래의 공개 모델과 도구를 사용합니다. 각 저작권자와 사용 조건은 다음과 같습니다.

## 보간 모델

### RIFE v4.6
- 저자: Zhewei Huang, Tianyuan Zhang, Wen Heng, Boxin Shi, Shuchang Zhou (ECCV 2022, https://arxiv.org/abs/2011.06294)
- 코드·가중치: https://github.com/hzwer/Practical-RIFE — MIT License (`third_party_licenses/RIFE-LICENSE-MIT.txt`)

### rife-ncnn-vulkan 20221029
- 저자: nihui, https://github.com/nihui/rife-ncnn-vulkan — MIT License (`third_party_licenses/rife-ncnn-vulkan-LICENSE-MIT.txt`)
- RIFE v4.6 을 Vulkan 으로 돌리는 실행 파일과 변환된 모델(rife-v4.6). 설치할 때 공식 배포 파일을 받아 그중 실행 파일, vcomp140.dll, rife-v4.6 모델만 수정 없이 넣습니다.

## 얼굴 찾기 (옷 색만 맞추기)

### MediaPipe 0.10.21 — face_detection_short_range, face_landmark
- 저자: The MediaPipe Authors (Google), https://github.com/google-ai-edge/mediapipe — Apache License 2.0 (`assets/models/LICENSE-MediaPipe-Apache-2.0.txt`)
- 모델 파일 두 개(1.4MB)를 수정하지 않고 넣었습니다 (`assets/models/`). OpenCV로 PC 안에서만 돌리며 영상이나 사진을 밖으로 보내지 않습니다.

## 글꼴

### Pretendard 1.3.9
- 저자: 길형진 (Kil Hyung-jin), https://github.com/orioncactus/pretendard
- SIL Open Font License 1.1 (`third_party_licenses/Pretendard-LICENSE-OFL-1.1.txt`)
- 원본 파일(Regular, SemiBold, Bold)을 수정하지 않고 창 화면에 그대로 넣었습니다 (`ui/fonts/`).

## 도구 (설치할 때 공식 주소에서 받음 — 버전과 지문값은 `setup/manifest.json`)
- Python 3.14 (Windows 내장형) — Python Software Foundation License, https://www.python.org
- FFmpeg 9.1 (gyan.dev essentials 빌드) — GPL v3, https://ffmpeg.org · https://www.gyan.dev/ffmpeg/builds/ (설치 폴더 `tools/FFmpeg-LICENSE.txt`)
- OpenCV (opencv-python-headless 5.1) — Apache License 2.0
- NumPy — BSD License
- pywebview — BSD License; pythonnet, clr_loader — MIT License; bottle — MIT License; cffi, pycparser — MIT/BSD License; typing_extensions — PSF License
- proxy_tools 0.1.0 — MIT License, Jonathan Tushman (PyPI 에는 소스만 있어 설치 파일에 원본 그대로 포함)
- Microsoft Visual C++ 재배포 패키지, Microsoft Edge WebView2 런타임 — PC에 없을 때만 Microsoft 공식 주소에서 받아 설치
- 각 부품의 라이선스 전문은 설치 폴더 `runtime/python/Lib/site-packages/*.dist-info` 에 함께 설치됩니다.

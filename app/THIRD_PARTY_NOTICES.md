# NO BGM CAT — 사용한 모델과 도구

NO BGM CAT은 아래의 공개 모델과 도구를 사용합니다. 각 저작권자와 사용 조건은 다음과 같습니다.

## 분리 모델

### BandIt v2
- 저자: Karn N. Watcharasupat, Chih-Wei Wu, Iroro Orife
- 논문: https://arxiv.org/abs/2407.07275
- 코드: https://github.com/kwatcharasupat/bandit-v2 — Apache License 2.0 (`third_party_licenses/BandIt-v2-LICENSE-Apache-2.0.txt`)
- 가중치: checkpoint-multi.ckpt, https://zenodo.org/records/12701995 (DOI 10.5281/zenodo.12701995) — Creative Commons Attribution-ShareAlike 4.0 International (https://creativecommons.org/licenses/by-sa/4.0/)
- NO BGM CAT은 가중치를 수정하지 않고 공식 출처에서 받은 파일을 그대로 사용하며, 그중 음악 판별 부분만 불러옵니다.
- 코드 변경: 기반 클래스를 pytorch_lightning.LightningModule 에서 torch.nn.Module 로 바꿈, librosa 의 음높이 변환 함수를 같은 수식으로 대체, torchaudio 의 Spectrogram/InverseSpectrogram 을 같은 계산의 torch.stft/istft 로 대체 (`nobgmcat/models/bandit/`).

### TIGER (TIGER-DnR)
- 저자: Mohan Xu, Kai Li, Guo Chen, Xiaolin Hu (ICLR 2025, https://arxiv.org/abs/2410.01469)
- 코드: https://github.com/JusperLee/TIGER — MIT License (`third_party_licenses/TIGER-LICENSE-MIT.txt`)
- 가중치: https://huggingface.co/JusperLee/TIGER-DnR — Apache License 2.0
- NO BGM CAT은 가중치를 수정하지 않고 공식 출처에서 받은 파일을 그대로 사용하며, 그중 음악 네트워크만 불러옵니다.
- 코드 변경: DnR 묶음 클래스와 Hugging Face 기반 클래스를 빼고 단일 네트워크만 남김, 디버그 출력 제거 (`nobgmcat/models/tiger/`).

### DeepFilterNet3 (녹음 잡음 제거)
- 저자: Hendrik Schröter et al., https://github.com/Rikorose/DeepFilterNet
- 코드·가중치: MIT License 또는 Apache License 2.0 (둘 중 선택, `third_party_licenses/DeepFilterNet-LICENSE-MIT.txt`) — 가중치 DeepFilterNet3.zip (commit 7b14b89)은 설치할 때 받음
- 코드 변경: df 패키지의 deepfilternet3.py, modules.py, multiframe.py, config.py 를 옮기고 가져오기 경로와 로그만 바꿈.
  Rust 로 된 신호 처리(libDF)는 Python 3.14 Windows 판이 없어 같은 계산을 PyTorch 로 다시 씀 (`nobgmcat/models/dfnet/`, NO VOICE CAT 과 같은 코드).

## 글꼴

### Pretendard 1.3.9
- 저자: 길형진 (Kil Hyung-jin), https://github.com/orioncactus/pretendard
- SIL Open Font License 1.1 (`third_party_licenses/Pretendard-LICENSE-OFL-1.1.txt`)
- 원본 파일(Regular, SemiBold, Bold)을 수정하지 않고 창 화면에 그대로 넣었습니다 (`ui/fonts/`).

## 도구 (설치할 때 공식 주소에서 받음 — 버전과 지문값은 `setup/manifest.json`)
- Python 3.14 (Windows 내장형) — Python Software Foundation License, https://www.python.org
- PyTorch 2.14.1 (CUDA 13.0 또는 12.6 빌드) — BSD-style License, https://pytorch.org
- FFmpeg 9.1 (gyan.dev essentials 빌드) — GPL v3, https://ffmpeg.org · https://www.gyan.dev/ffmpeg/builds/ (설치 폴더 `tools/FFmpeg-LICENSE.txt`)
- NumPy — BSD License
- safetensors — Apache License 2.0
- pywebview — BSD License; pythonnet, clr_loader — MIT License; bottle — MIT License; cffi, pycparser — MIT/BSD License
- PyTorch 가 쓰는 부품: filelock (Unlicense), typing_extensions (PSF), setuptools (MIT), sympy, mpmath, networkx, jinja2, MarkupSafe (BSD), fsspec (BSD)
- proxy_tools 0.1.0 — MIT License, Jonathan Tushman (PyPI 에는 소스만 있어 설치 파일에 원본 그대로 포함)
- Microsoft Visual C++ 재배포 패키지, Microsoft Edge WebView2 런타임 — PC에 없을 때만 Microsoft 공식 주소에서 받아 설치
- 각 부품의 라이선스 전문은 설치 폴더 `runtime/python/Lib/site-packages/*.dist-info` 에 함께 설치됩니다.

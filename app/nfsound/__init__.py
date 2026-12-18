"""소리 엔진: NO BGM CAT(배경음악 없애기)과 구간 채우기.

- fill.py   : 구간 채우기 (같은 소리의 비슷한 배경 소리 / 무음) — numpy만 쓴다. 편집기 안에서 바로 돈다.
- nbc.py    : 설치된 NO BGM CAT 찾기, 일꾼 프로세스(그 설치의 PyTorch·모델로 분리) 다루기
- worker.py : NO BGM CAT의 파이썬으로 도는 일꾼. 분리 코드는 저장소의 bgm/app/nobgmcat 를 쓴다 (한 곳에서만 고친다)
- clean.py  : 소리 손질 결과 파일 만들기 (분리 → 시간 맞추기 → 구간 채우기)
NO FRAME CAT 본체에는 PyTorch를 넣지 않는다 (가볍게). 분리는 일꾼 프로세스에서만 한다.
"""

"""설치 화면 왼쪽 그림 (빨간 판 + NO FRAME CAT 글자 + 노캣).

    python build/make_installer_art.py build/installer/art build/art/nocat-frame-source.png Pretendard-Bold.ttf

설치 화면의 그림 칸 높이는 글꼴과 화면 배율에 따라 달라지므로, NO BGM CAT 과 같은 21가지 크기를 만들어 두고
설치 파일이 칸에 맞는 것을 골라 늘리지 않고 그대로 쓴다 (installer.nsi 의 PickWizardImage).
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT, SRC, FONT = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
RED = (238, 43, 63)
HEIGHTS = (280, 300, 321, 343, 367, 393, 420, 450, 481, 515, 551, 589, 631, 675, 722, 773, 827, 884, 946, 1013, 1084)

cat = Image.open(SRC).convert("RGBA")
cat = cat.crop(cat.getchannel("A").point(lambda v: 255 if v >= 8 else 0).getbbox())
OUT.mkdir(parents=True, exist_ok=True)
for h in HEIGHTS:
    w = round(h * 0.5305)
    im = Image.new("RGB", (w, h), RED)
    d = ImageDraw.Draw(im)
    fs = round(h * 0.083)
    font = ImageFont.truetype(FONT, fs)
    x, y = round(w * 0.13), round(h * 0.09)
    for line in ("NO", "FRAME", "CAT"):
        d.text((x, y), line, font=font, fill="white")
        y += round(fs * 1.0)
    top = y + round(h * 0.04)
    ch = min(round(h * 0.56), h - top - round(h * 0.03))
    cw = round(cat.width * ch / cat.height)
    c = cat.resize((cw, ch), Image.LANCZOS)
    # 발밑 그림자
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    fx = (w - cw) // 2 + round(cw * 0.42)
    by = h - round(h * 0.03)
    sd.ellipse((fx - round(cw * 0.33), by - round(h * 0.012), fx + round(cw * 0.33), by + round(h * 0.012)), fill=(0, 0, 0, 51))
    im.paste(sh, (0, 0), sh)
    im.paste(c, ((w - cw) // 2, by - ch), c)
    im.save(OUT / f"welcome_{h}.bmp")
print("만든 크기", len(HEIGHTS))

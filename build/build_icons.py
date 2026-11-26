"""NO FRAME CAT 아이콘 만들기.

    python build/build_icons.py app/assets/icon build/art/nocat-slate-source.png

- 16·20·24·32·40·48: 작은 크기용으로 다시 그린 SVG (build/icon_small.py)
- 64·96·128·256: 원본 NOCAT 슬레이트 그림 그대로 축소
- 모든 크기에서 그림을 정사각형 칸 아래쪽에 붙여, 바탕화면에서 이름과의 간격이 벌어지지 않게 함 (NO BGM CAT 과 같음)
"""
import io
import struct
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from icon_small import SPEC, render  # noqa: E402

OUT = Path(sys.argv[1]); SRC = sys.argv[2]
OUT.mkdir(parents=True, exist_ok=True)


def big(t):
    im = Image.open(SRC).convert("RGBA")
    im = im.crop(im.getchannel("A").point(lambda v: 255 if v >= 8 else 0).getbbox())
    side = t - 2
    r = side / max(im.width, im.height)
    w, h = round(im.width * r), round(im.height * r)
    im = im.resize((w, h), Image.LANCZOS)
    c = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    c.paste(im, ((t - w) // 2, t - h - 1), im)
    return c


from icon_small import svg  # noqa: E402
imgs = {}
for t in SPEC:
    (OUT / f"small_{t}.svg").write_text(svg(t))
    imgs[t] = render(t)
for t in (64, 96, 128, 256):
    imgs[t] = big(t)
big(1024).save(OUT / "icon_1024.png")            # Mac 아이콘·설치 화면용
for t, im in imgs.items():
    im.save(OUT / f"icon_{t}.png")

# ICO: 각 크기를 PNG 그대로 담는다 (Windows Vista 이후 지원)
sizes = sorted(imgs)
blobs = []
for t in sizes:
    b = io.BytesIO(); imgs[t].save(b, "PNG", optimize=True); blobs.append(b.getvalue())
hdr = struct.pack("<HHH", 0, 1, len(sizes)); off = 6 + 16 * len(sizes); ents = b""
for t, b in zip(sizes, blobs):
    ents += struct.pack("<BBBBHHII", t % 256, t % 256, 0, 0, 1, 32, len(b), off); off += len(b)
(OUT / "NoFrameCat.ico").write_bytes(hdr + ents + b"".join(blobs))
print("ico sizes", sizes, (OUT / "NoFrameCat.ico").stat().st_size, "bytes")
for t in sizes:
    a = imgs[t].getchannel("A").getbbox(); print(f"  {t}px 그림 영역 {a} → 아래 여백 {t - a[3]}px")

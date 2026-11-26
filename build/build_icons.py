"""NO BGM CAT 아이콘 만들기.
- 16·20·24·32·40·48: 작은 크기용으로 다시 그린 SVG (선 굵기·세부를 크기별로 조정)
- 64·96·128·256: 원본 노캣 얼굴 그림(@이미지 2) 그대로 축소
- 모든 크기에서 얼굴을 정사각형 칸 아래쪽에 붙여, 바탕화면에서 이름과의 간격이 벌어지지 않게 함
"""
import io, struct, sys
from pathlib import Path
import cairosvg
from PIL import Image

OUT = Path(sys.argv[1]); SRC_FACE = sys.argv[2]
OUT.mkdir(parents=True, exist_ok=True)
D = '#1a1a1a'
SIL = "M 25 14 Q 33 12.5 41 14.5 L 54.5 9.5 Q 55.5 18 56 24 Q 58 28 58.5 32.5 L 56 33 C 57.5 47 47 58 32 58 C 17 58 6.5 47 8 33 L 5.5 32 Q 6.5 27 9.5 24 L 14 5.5 Z"
# 크기별 (선 굵기 px, 넣을 세부)
#   shadow 오른쪽 그림자, stripes 마스크 줄무늬, no NO 글자, eyes 눈, band 반창고(테두리 포함), patch 반창고 흔적(주황 조각만)
FULL = {"shadow", "stripes", "no", "eyes", "band"}
SPEC = {48: (2.0, FULL), 40: (1.8, FULL - {"stripes"}), 32: (1.6, FULL - {"stripes"}),
        24: (1.4, {"eyes", "patch"}), 20: (1.3, {"eyes"}), 16: (1.15, {"eyes"})}

def svg(t):
    px, f = SPEC[t]
    s = 64 / t; ow = px * s
    dy = 64 - 0.6 - (58 + ow / 2)           # 아래쪽 여백을 거의 0으로 (윤곽선이 잘리지 않는 만큼만 남김)
    p = [f'<defs><clipPath id="c"><path d="{SIL}"/></clipPath></defs><g transform="translate(0 {dy:.3f})">',
         f'<path d="{SIL}" fill="#fff"/><g clip-path="url(#c)">']
    if "shadow" in f: p.append('<path d="M 52.5 34 C 53.5 46 47.5 54 40 57 C 49.5 55.5 56.5 46 55.8 34 Z" fill="#dcdcdc"/>')
    p.append('<rect x="13" y="33" width="33" height="22" rx="3" fill="#cdeefb"/>')
    if "stripes" in f:
        for y in (37.5, 42.5, 47.5): p.append(f'<rect x="13" y="{y}" width="33" height="2.2" fill="#fff"/>')
    if "no" in f:
        nw = 2.3 if t >= 48 else 2.8
        p.append(f'<path d="M 18.5 49.5 L 18.5 38.5 L 25.5 49.5 L 25.5 38.5 M 35.5 38.5 C 30.5 38.5 30.5 49.5 35.5 49.5 C 40.5 49.5 40.5 38.5 35.5 38.5 Z" fill="none" stroke="#45bfe0" stroke-width="{nw}" stroke-linecap="round" stroke-linejoin="round"/>')
    p.append('</g>')
    p.append(f'<path d="M 6 32.2 Q 32 35.2 58 32.7" fill="none" stroke="{D}" stroke-width="{ow*0.85:.3f}" stroke-linecap="round"/>')
    p.append(f'<path d="{SIL}" fill="none" stroke="{D}" stroke-width="{ow:.3f}" stroke-linejoin="round"/>')
    if "eyes" in f and t <= 16:
        # 16에서는 곡선이 뭉개지므로 점 격자에 딱 맞춘 짧은 가로선(2픽셀)으로 그린다
        y = 6.5 * s - dy
        p.append(f'<path d="M {4*s} {y:.3f} L {6*s} {y:.3f} M {9*s} {y:.3f} L {11*s} {y:.3f}" fill="none" stroke="{D}" stroke-width="{1.0*s:.3f}" stroke-linecap="butt"/>')
    elif "eyes" in f:
        ew = max(ow * 0.9, 1.0 * s)
        p.append(f'<path d="M 14.5 25 Q 17.8 28.4 21.2 25.4 M 37 25.8 Q 40.5 29.2 44 26" fill="none" stroke="{D}" stroke-width="{ew:.3f}" stroke-linecap="round"/>')
    if "band" in f:
        p.append(f'<rect x="16.5" y="14.5" width="9.5" height="4.2" rx="2.1" transform="rotate(-32 21.2 16.6)" fill="#f5c98f" stroke="{D}" stroke-width="{ow*0.55:.3f}"/>')
    if "patch" in f:   # 테두리 없이 주황 조각만: 작은 크기에서 반창고 자리를 알 수 있게
        p.append('<rect x="15.2" y="13.6" width="12" height="5.4" rx="2.4" transform="rotate(-32 21.2 16.3)" fill="#f0a95a"/>')
    p.append('</g>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{t}" height="{t}">' + ''.join(p) + '</svg>'

def face(t):
    im = Image.open(SRC_FACE).convert('RGBA')
    box = im.getchannel('A').point(lambda v: 255 if v >= 8 else 0).getbbox()
    im = im.crop(box)
    side = t - 2                                    # 좌우 1px 여유
    r = side / max(im.width, im.height)
    w, h = round(im.width * r), round(im.height * r)
    im = im.resize((w, h), Image.LANCZOS)
    c = Image.new('RGBA', (t, t), (0, 0, 0, 0))
    c.paste(im, ((t - w) // 2, t - h - 1), im)     # 아래쪽 1px만 남기고 붙임
    return c

imgs = {}
for t in SPEC:
    s = svg(t); (OUT / f'small_{t}.svg').write_text(s)
    imgs[t] = Image.open(io.BytesIO(cairosvg.svg2png(bytestring=s.encode(), output_width=t, output_height=t))).convert('RGBA')
for t in (64, 96, 128, 256):
    imgs[t] = face(t)
face(1024).save(OUT / 'icon_1024.png')            # Mac 아이콘(8단계)·설치 화면용 원본
for t, im in imgs.items():
    im.save(OUT / f'icon_{t}.png')

# ICO: 각 크기를 PNG 그대로 담는다 (Windows Vista 이후 지원)
sizes = sorted(imgs)
blobs = []
for t in sizes:
    b = io.BytesIO(); imgs[t].save(b, 'PNG', optimize=True); blobs.append(b.getvalue())
hdr = struct.pack('<HHH', 0, 1, len(sizes)); off = 6 + 16 * len(sizes); ents = b''
for t, b in zip(sizes, blobs):
    ents += struct.pack('<BBBBHHII', t % 256, t % 256, 0, 0, 1, 32, len(b), off); off += len(b)
(OUT / 'NoBgmCat.ico').write_bytes(hdr + ents + b''.join(blobs))
print('ico sizes', sizes, (OUT / 'NoBgmCat.ico').stat().st_size, 'bytes')
for t in sizes:
    a = imgs[t].getchannel('A').getbbox(); print(f'  {t}px 그림 영역 {a} → 아래 여백 {t - a[3]}px')

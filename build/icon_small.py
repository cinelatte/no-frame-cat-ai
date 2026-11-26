"""NO FRAME CAT 작은 아이콘(16~48): NOCAT 슬레이트 로고를 작은 크기용으로 다시 그린 SVG.
48·40 은 "NO CAT" 글자 유지, 32 이하는 글자 없이 판을 하늘색으로 채운다."""
import io, math, sys
import cairosvg
from PIL import Image, ImageDraw, ImageFont

D, BAR, BLUE = "#111111", "#24222b", "#1fb5d9"
# 크기별 (윤곽선 px, 글자 줄 수, 줄무늬 수, 경첩, 막대 각도, 띠 두께)
#   글자 줄 수 0: 글자 없이 판을 하늘색으로 채움 (32 이하)
SPEC = {48: (2.0, 2, 4, True, -12.5, 6.4), 40: (1.8, 2, 3, True, -12.5, 6.4),
        32: (1.6, 0, 3, False, -17, 8.0), 24: (1.4, 0, 2, False, -18, 9.0),
        20: (1.3, 0, 2, False, -18, 9.6), 16: (1.15, 0, 2, False, -19, 10.4)}

def letters(lines, box, sw):
    """lines: ["NO"] 또는 ["NO","CAT"]. box=(x0,y0,x1,y1) 안에 둥근 굵은 글자를 선으로 그린다."""
    x0, y0, x1, y1 = box
    out = []
    n = len(lines)
    gap = sw * 0.45
    lh = (y1 - y0 - gap * (n - 1)) / n
    for li, word in enumerate(lines):
        ty0 = y0 + li * (lh + gap) + sw / 2
        ty1 = ty0 + lh - sw
        # 글자 폭 비율 (N:1, O:1.15, C:0.95, A:1, T:0.95), 사이 간격 sw*0.7
        wr = {"N": 1.0, "O": 1.15, "C": 1.08, "A": 1.05, "T": 0.95}
        total_w = (x1 - x0)
        sp = sw * 0.3
        unit = (total_w - sp * (len(word) - 1)) / sum(wr[c] for c in word)
        cx = x0
        for c in word:
            w = unit * wr[c]
            a, b = cx + sw / 2, cx + w - sw / 2
            m = (a + b) / 2
            if c == "N":
                out.append(f"M {a:.2f} {ty1:.2f} L {a:.2f} {ty0:.2f} L {b:.2f} {ty1:.2f} L {b:.2f} {ty0:.2f}")
            elif c == "O":
                rx, ry = (b - a) / 2, (ty1 - ty0) / 2
                out.append(f"M {a:.2f} {(ty0+ty1)/2:.2f} A {rx:.2f} {ry:.2f} 0 1 0 {b:.2f} {(ty0+ty1)/2:.2f} A {rx:.2f} {ry:.2f} 0 1 0 {a:.2f} {(ty0+ty1)/2:.2f} Z")
            elif c == "C":
                rx, ry = (b - a) / 2, (ty1 - ty0) / 2
                cy = (ty0 + ty1) / 2
                ang = math.radians(58)
                sx, sy = m + rx * math.cos(ang), cy - ry * math.sin(ang)
                ex, ey = m + rx * math.cos(ang), cy + ry * math.sin(ang)
                out.append(f"M {sx:.2f} {sy:.2f} A {rx:.2f} {ry:.2f} 0 1 0 {ex:.2f} {ey:.2f}")
            elif c == "A":
                cy = ty0 + (ty1 - ty0) * 0.66
                k = 0.34
                out.append(f"M {a:.2f} {ty1:.2f} L {m:.2f} {ty0:.2f} L {b:.2f} {ty1:.2f} M {a + (m-a)*k + 0.4:.2f} {cy:.2f} L {b - (b-m)*k - 0.4:.2f} {cy:.2f}")
            elif c == "T":
                out.append(f"M {a:.2f} {ty0:.2f} L {b:.2f} {ty0:.2f} M {m:.2f} {ty0:.2f} L {m:.2f} {ty1:.2f}")
            cx += w + sp
    return " ".join(out)

def svg(t):
    px, nlines, nstripe, hinge, ang, bh = SPEC[t]
    s = 64 / t
    ow = px * s                                   # 윤곽선 굵기 (64 기준 단위)
    # 판 (흰 몸통 + 위 검은 띠)
    bx0, bx1, by1 = (9.0, 55.0, 62.0) if nlines else (7.0, 57.0, 62.0)
    by0 = 15.0 if nlines else 19.0
    bbar = by0 + (6.5 if nlines else bh * 0.95)
    SL = (bx1 - bx0) + 1.5                        # 막대 길이
    # 위로 열린 막대 끝이 칸 위로 넘치지 않게: 전체 높이가 넘치면 아래 가운데를 기준으로 줄인다
    a = math.radians(ang)
    ys = [by0 - 0.4 + (x * math.sin(a) + (y - bh) * math.cos(a)) for x, y in ((0, 0), (SL, 0), (SL, bh), (0, bh))]
    top, bottom = min(ys) - ow / 2, by1 + ow / 2
    k = min(1.0, (64 - 1.2) / (bottom - top))
    dy = 64 - 0.6 - bottom
    p = [f'<g transform="translate(32 {64 - 0.6:.3f}) scale({k:.4f}) translate(-32 {-(64 - 0.6):.3f}) translate(0 {dy:.3f})">']
    p.append(f'<defs><clipPath id="bar"><rect x="{bx0}" y="{by0}" width="{bx1-bx0}" height="{bbar-by0}"/></clipPath>'
             f'<clipPath id="stk"><rect x="0" y="0" width="{SL}" height="{bh}"/></clipPath></defs>')
    # 막대 (위로 열린 부분)
    # 막대는 왼쪽 아래 모서리(경첩)를 축으로 위로 열린 모양
    p.append(f'<g transform="translate({bx0-0.2} {by0 - 0.4}) rotate({ang}) translate(0 {-bh})">')
    p.append(f'<rect x="0" y="0" width="{SL}" height="{bh}" rx="1.6" fill="{BAR}"/>')
    p.append('<g clip-path="url(#stk)">')
    pitch = SL / (nstripe + 0.6)
    sw_ = pitch * 0.5
    sl = bh * 0.7
    for k in range(nstripe):
        x = pitch * (k + 0.5)
        p.append(f'<path d="M {x:.2f} {bh} L {x+sw_:.2f} {bh} L {x+sw_+sl:.2f} 0 L {x+sl:.2f} 0 Z" fill="#fff"/>')
    p.append('</g>')
    p.append(f'<rect x="0" y="0" width="{SL}" height="{bh}" rx="1.6" fill="none" stroke="{D}" stroke-width="{ow:.3f}"/></g>')
    # 몸통
    p.append(f'<rect x="{bx0}" y="{by0}" width="{bx1-bx0}" height="{by1-by0}" rx="2.6" fill="{"#fff" if nlines else BLUE}"/>')
    p.append(f'<rect x="{bx0}" y="{by0}" width="{bx1-bx0}" height="{bbar-by0}" fill="{BAR}"/>')
    p.append('<g clip-path="url(#bar)">')
    pitch = (bx1 - bx0) / (nstripe + 0.6)
    sw_ = pitch * 0.5
    sl = (bbar - by0) * 0.7
    for k in range(nstripe):
        x = bx0 + pitch * (k + 0.35)
        p.append(f'<path d="M {x:.2f} {bbar} L {x+sw_:.2f} {bbar} L {x+sw_+sl:.2f} {by0} L {x+sl:.2f} {by0} Z" fill="#fff"/>')
    p.append('</g>')
    p.append(f'<path d="M {bx0} {bbar} L {bx1} {bbar}" stroke="{D}" stroke-width="{ow*0.8:.3f}"/>')
    p.append(f'<rect x="{bx0}" y="{by0}" width="{bx1-bx0}" height="{by1-by0}" rx="2.6" fill="none" stroke="{D}" stroke-width="{ow:.3f}"/>')
    if hinge:
        p.append(f'<circle cx="{bx0+2.6}" cy="{by0+0.6}" r="2.5" fill="#fff" stroke="{D}" stroke-width="{ow*0.8:.3f}"/>')
    if not nlines:
        p.append('</g>')
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{t}" height="{t}">' + "".join(p) + "</svg>"
    # 글자
    pad = ow / 2 + 1.6
    box = (bx0 + pad, bbar + ow / 2 + 1.6, bx1 - pad, by1 - ow / 2 - 1.6)
    if nlines == 1:
        h = box[3] - box[1]
        box = (box[0] + 0.5, box[1] + h * 0.12, box[2] - 0.5, box[3] - h * 0.12)
        sw = {24: 6.4, 20: 7.0, 16: 7.6}[t]
        d = letters(["NO"], box, sw)
    else:
        sw = {48: 5.4, 40: 5.8, 32: 6.2}[t]
        d = letters(["NO", "CAT"], box, sw)
    p.append(f'<path d="{d}" fill="none" stroke="{BLUE}" stroke-width="{sw:.2f}" stroke-linecap="round" stroke-linejoin="round"/>')
    p.append('</g>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{t}" height="{t}">' + "".join(p) + "</svg>"

def render(t):
    return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg(t).encode(), output_width=t, output_height=t))).convert("RGBA")

def orig(t, src):
    im = Image.open(src).convert("RGBA")
    im = im.crop(im.getchannel("A").point(lambda v: 255 if v >= 8 else 0).getbbox())
    r = (t - 2) / max(im.width, im.height)
    im = im.resize((max(1, round(im.width * r)), max(1, round(im.height * r))), Image.LANCZOS)
    c = Image.new("RGBA", (t, t), (0, 0, 0, 0)); c.paste(im, ((t - im.width) // 2, t - im.height - 1), im)
    return c


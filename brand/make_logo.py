"""Zuno logotipi. Ishlatish: python brand/make_logo.py"""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent
S = 1920  # katta chizib, keyin 640 ga kichraytiramiz: chetlari silliq chiqadi
NAVY, ANOR, SAFFRON, WHITE = "#10163a", "#d3265a", "#ffb12e", "#ffffff"


def mask(draw_fn, blur=0):
    m = Image.new("L", (S, S), 0)
    draw_fn(ImageDraw.Draw(m))
    return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m


def paint(img, color, m, opacity=1.0):
    img.paste(Image.new("RGB", (S, S), color), (0, 0), m.point(lambda v: int(v * opacity)))


def blob(cx, cy, rx, ry, p1, p2, amount=0.09):
    """Xaritadagi notekis hudud shakli."""
    pts = []
    for i in range(720):
        a = i / 720 * 2 * math.pi
        k = 1 + amount * (0.6 * math.sin(2 * a + p1) + 0.4 * math.sin(3 * a + p2))
        pts.append((cx + rx * k * math.cos(a), cy + ry * k * math.sin(a)))
    return pts


def pin(cx, cy, r, tip):
    """Yumaloq boshli, pastga ingichkalashgan xarita nishoni."""
    half = math.acos(r / tip)  # urinma nuqtalari: uchi bilan boshi silliq ulanadi
    start, end = math.pi / 2 + half, math.pi / 2 - half + 2 * math.pi
    pts = [(cx, cy + tip)]
    for i in range(361):
        a = start + (end - start) * i / 360
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


img = Image.new("RGB", (S, S), "#2b2a8c")
paint(img, ANOR, mask(lambda d: d.ellipse((-500, -500, 1000, 1000), fill=255), 260), 0.9)
paint(img, "#8a3fc0", mask(lambda d: d.ellipse((1150, -300, 2350, 900), fill=255), 280), 0.8)

# Hudud: chetlari atlasdagi kabi yoyilgan
area = blob(960, 1490, 600, 215, 0.6, 2.1)
paint(img, SAFFRON, mask(lambda d: d.line(area + area[:2], fill=255, width=70, joint="curve"), 38), 0.75)
paint(img, SAFFRON, mask(lambda d: d.polygon(area, fill=255)), 0.28)
paint(img, SAFFRON, mask(lambda d: d.line(area + area[:2], fill=255, width=20, joint="curve")))

# Nishon
body = pin(960, 790, 510, 730)
paint(img, "#070a20", mask(lambda d: d.ellipse((830, 1480, 1090, 1555), fill=255), 22), 0.7)
paint(img, SAFFRON, mask(lambda d: d.polygon(body, fill=255), 70), 0.45)
body_mask = mask(lambda d: d.polygon(body, fill=255))
paint(img, SAFFRON, body_mask)
shade = mask(lambda d: d.ellipse((1020, 560, 1720, 1560), fill=255), 150)
paint(img, "#f0662f", ImageChops.multiply(body_mask, shade), 0.75)

# Atrofga qarab turgan ko'zlar
for cx in (770, 1150):
    paint(img, WHITE, mask(lambda d: d.ellipse((cx - 176, 575, cx + 176, 1000), fill=255)))
    paint(img, NAVY, mask(lambda d: d.ellipse((cx - 34, 655, cx + 152, 862), fill=255)))
    paint(img, WHITE, mask(lambda d: d.ellipse((cx + 66, 684, cx + 124, 745), fill=255)))

logo = img.resize((640, 640), Image.LANCZOS)
logo.save(OUT / "zuno-logo.png")
logo.convert("RGB").save(OUT / "zuno-logo.jpg", quality=95)

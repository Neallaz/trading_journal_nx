import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Regenerate the PWA icons (a simple candlestick glyph). Needs Pillow."""
from pathlib import Path
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / 'app' / 'dashboard' / 'static' / 'icons'
BG, UP, DOWN = (12, 16, 22), (38, 194, 129), (239, 95, 107)


def draw(size, safe=1.0, rounded=True):
    S = size * 4                                   # supersample for smooth edges
    im = Image.new('RGBA', (S, S), BG + (255,))
    d = ImageDraw.Draw(im)
    u = S * safe / 10
    o = S * (1 - safe) / 2
    # (x, wick top, body top, body bottom, wick bottom, colour)
    for x, wt, bt, bb, wb, col in ((2.2, 2.6, 3.8, 6.4, 7.6, DOWN), (5.0, 1.6, 2.8, 5.2, 6.6, UP), (7.8, 1.0, 2.0, 4.4, 5.6, UP)):
        cx = o + x * u
        d.rectangle([cx - u * .09, o + wt * u + u * 1.2, cx + u * .09, o + wb * u + u * 1.2], fill=col)
        d.rounded_rectangle([cx - u * .55, o + bt * u + u * 1.2, cx + u * .55, o + bb * u + u * 1.2], radius=u * .12, fill=col)
    im = im.resize((size, size), Image.LANCZOS)
    if rounded:
        mask = Image.new('L', (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 5, fill=255)
        out = Image.new('RGBA', (size, size), (0, 0, 0, 0)); out.paste(im, mask=mask); return out
    return im


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192).save(OUT / 'icon-192.png', optimize=True)
    draw(512).save(OUT / 'icon-512.png', optimize=True)
    draw(512, safe=0.72, rounded=False).save(OUT / 'maskable-512.png', optimize=True)   # full-bleed, glyph inside the safe zone
    draw(180, rounded=False).convert('RGB').save(OUT / 'apple-touch-icon.png', optimize=True)
    draw(32).save(OUT / 'favicon.png', optimize=True)
    print('icons written to', OUT)

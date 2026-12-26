"""Draws the M2E icon (original artwork) into m2e.ico."""
import sys
from PIL import Image, ImageDraw

def draw(size: int) -> Image.Image:
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s // 5, fill=(37, 99, 235, 255))
    w = max(1, s // 14)
    # three "notes" lines turning into a check mark
    for i, y in enumerate((0.30, 0.46, 0.62)):
        d.rounded_rectangle([s * 0.20, s * y, s * (0.62 - 0.1 * i), s * y + w], radius=w // 2, fill=(255, 255, 255, 230))
    d.line([(s * 0.52, s * 0.70), (s * 0.63, s * 0.80), (s * 0.82, s * 0.52)], fill=(134, 239, 172, 255), width=int(w * 1.3), joint="curve")
    return im.resize((size, size), Image.LANCZOS)

out = sys.argv[1] if len(sys.argv) > 1 else "m2e.ico"
big = draw(256)
big.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
big.save(out.replace(".ico", ".png"))

"""Rysuje ikonę programu: python make_icon.py <plik.png|plik.ico>"""

import sys

from PIL import Image, ImageDraw

S = 512


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, S - 8, S - 8), 80, fill="#1c2620")
    for i in range(1, 5):  # kratka minimapy
        p = i * S // 5
        d.line((p, 24, p, S - 24), fill="#34453a", width=6)
        d.line((24, p, S - 24, p), fill="#34453a", width=6)
    d.polygon([(330, 70), (440, 180), (330, 290), (220, 180)], outline="#ff3b30", width=26)  # wróg
    d.rectangle((80, 310, 280, 430), outline="#4da3ff", width=26)                            # swoi
    d.line((93, 417, 267, 323), fill="#4da3ff", width=20)
    return img


if __name__ == "__main__":
    out = sys.argv[1]
    if out.endswith(".ico"):
        draw().save(out, sizes=[(n, n) for n in (16, 32, 48, 64, 128, 256)])
    else:
        draw().resize((256, 256), Image.LANCZOS).save(out)

"""Tegner app-ikonet: avrundet kvadrat i statusfarge med en enkel høyttaler og lydbølger.

Tegnes i 4x oppløsning og skaleres ned, så kantene blir glatte.
"""

from pathlib import Path

from PIL import Image, ImageDraw

COLORS = {
    "ok": ((88, 204, 145), (39, 150, 98)),      # grønn: styrer volumet
    "warn": ((247, 196, 92), (214, 140, 30)),   # gul: bare lytter / ingen kontakt
    "bad": ((240, 110, 105), (196, 58, 52)),    # rød: feil
    "app": ((110, 168, 255), (52, 110, 230)),   # blå: app-ikon (vindu, snarvei)
}


def make_icon(kind="app", size=64):
    top, bottom = COLORS[kind]
    S = size * 4
    # Bakgrunn: vertikal gradient i et avrundet kvadrat
    grad = Image.new("RGBA", (1, S))
    for y in range(S):
        t = y / (S - 1)
        grad.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    grad = grad.resize((S, S))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.24), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    u = S / 64
    # Høyttaler
    d.rounded_rectangle((13 * u, 25 * u, 22 * u, 39 * u), radius=2 * u, fill=white)
    d.polygon([(20 * u, 25 * u), (31 * u, 16 * u), (31 * u, 48 * u), (20 * u, 39 * u)], fill=white)
    # Lydbølger
    w = int(4.2 * u)
    d.arc((24 * u, 22 * u, 44 * u, 42 * u), start=-48, end=48, fill=white, width=w)
    d.arc((24 * u, 13 * u, 54 * u, 51 * u), start=-48, end=48, fill=white, width=w)
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path: Path, kind="app"):
    big = make_icon(kind, 256)
    big.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent
    strip = Image.new("RGBA", (4 * 140, 140), (32, 32, 32, 255))
    for i, k in enumerate(COLORS):
        strip.paste(make_icon(k, 128), (i * 140 + 6, 6), make_icon(k, 128))
    strip.save(out / "ikon_forhandsvisning.png")
    print("skrev ikon_forhandsvisning.png")

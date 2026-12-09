"""Draws the one-colour cloud icons for the tray (run by hand, needs Pillow).

    python3 packaging/icons/make_tray_icons.py

panel-dark: white cloud for dark panels; panel-light: dark cloud for light
panels. The PNGs are committed, so building the package needs no Pillow.
"""

import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SIZES = (16, 22, 24, 32, 48, 64)
COLOURS = {"panel-dark": (255, 255, 255, 255), "panel-light": (46, 52, 54, 255)}
SS = 16  # supersampling


def cloud(size: int, colour) -> Image.Image:
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def circle(cx, cy, r):
        d.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s], fill=colour)

    # Shape in units of the icon size: a flat base with three bumps.
    base_top, base_bottom = 0.50, 0.80
    d.rounded_rectangle([0.08 * s, base_top * s, 0.92 * s, base_bottom * s],
                        radius=0.15 * s, fill=colour)
    circle(0.30, 0.56, 0.18)
    circle(0.54, 0.43, 0.24)
    circle(0.74, 0.58, 0.17)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    for variant, colour in COLOURS.items():
        for size in SIZES:
            folder = os.path.join(HERE, "tray", f"{size}x{size}")
            os.makedirs(folder, exist_ok=True)
            cloud(size, colour).save(os.path.join(folder, f"{variant}.png"), optimize=True)


if __name__ == "__main__":
    main()

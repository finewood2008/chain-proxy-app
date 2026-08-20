#!/usr/bin/env python3
"""Generate the Centaur-superdoor app icon (a portal/arch door).

Produces assets/icon.png (1024x1024 source) and assets/icon.icns for the
packaged macOS .app. Requires Pillow and macOS ``iconutil``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw

SIZE = 1024
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(REPO, "assets")

# Palette — dark secure navy with a warm lit doorway.
TOP = (30, 47, 66)
BOTTOM = (11, 19, 30)
DOOR = (238, 242, 246)
DOOR_INSET = (208, 218, 226)
GOLD = (232, 184, 96)


def build(size: int = SIZE) -> Image.Image:
    scale = size / SIZE

    # Vertical gradient background.
    gradient = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(gradient)
    for y in range(size):
        t = y / size
        r = round(TOP[0] * (1 - t) + BOTTOM[0] * t)
        g = round(TOP[1] * (1 - t) + BOTTOM[1] * t)
        b = round(TOP[2] * (1 - t) + BOTTOM[2] * t)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    # Rounded-square mask for the macOS icon silhouette.
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size, size], radius=round(220 * scale), fill=255
    )
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    image = Image.composite(gradient, image, mask)
    draw = ImageDraw.Draw(image)

    # Arch door (portal) — centered, slightly above middle.
    door_w = round(300 * scale)
    arch_r = door_w // 2
    body_h = round(300 * scale)
    door_x0 = (size - door_w) // 2
    door_x1 = door_x0 + door_w
    arch_top = round(300 * scale)
    body_top = arch_top + arch_r
    body_bottom = body_top + body_h

    # Body.
    draw.rectangle([door_x0, body_top, door_x1, body_bottom], fill=DOOR + (255,))
    # Arch top (semicircle).
    draw.pieslice(
        [door_x0, arch_top, door_x1, arch_top + 2 * arch_r], 180, 360, fill=DOOR + (255,)
    )
    # Inset panel for depth.
    inset = round(44 * scale)
    draw.rounded_rectangle(
        [door_x0 + inset, body_top + inset, door_x1 - inset, body_bottom - inset],
        radius=round(18 * scale),
        fill=DOOR_INSET + (255,),
    )
    # Gold handle.
    handle_r = round(20 * scale)
    handle_cx = door_x1 - round(70 * scale)
    handle_cy = body_top + body_h // 2
    draw.ellipse(
        [handle_cx - handle_r, handle_cy - handle_r, handle_cx + handle_r, handle_cy + handle_r],
        fill=GOLD + (255,),
    )

    return image


def main() -> int:
    os.makedirs(ASSETS, exist_ok=True)
    image = build()
    image.save(os.path.join(ASSETS, "icon.png"))

    iconset = os.path.join(ASSETS, "icon.iconset")
    if os.path.exists(iconset):
        shutil.rmtree(iconset)
    os.makedirs(iconset)

    specs = {
        "icon_16x16.png": 16,
        "icon_16x16@2x.png": 32,
        "icon_32x32.png": 32,
        "icon_32x32@2x.png": 64,
        "icon_128x128.png": 128,
        "icon_128x128@2x.png": 256,
        "icon_256x256.png": 256,
        "icon_256x256@2x.png": 512,
        "icon_512x512.png": 512,
        "icon_512x512@2x.png": 1024,
    }
    for filename, px in specs.items():
        build(px).save(os.path.join(iconset, filename))

    subprocess.run(
        ["iconutil", "-c", "icns", iconset, "-o", os.path.join(ASSETS, "icon.icns")],
        check=True,
    )
    shutil.rmtree(iconset)
    print(f"Wrote {os.path.join(ASSETS, 'icon.png')}")
    print(f"Wrote {os.path.join(ASSETS, 'icon.icns')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

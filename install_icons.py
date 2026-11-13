#!/usr/bin/env python3
"""Create the favicon set from an icon image.
usage: python3 install_icons.py path/to/icon.png"""
import shutil, sys
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE / "static" / "icons"


def main(src):
    src = Path(src)
    with Image.open(src) as im:
        im.load()
        if im.format != "PNG":
            sys.exit("icon must be a PNG")
        rgba = im.convert("RGBA")
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, OUT / "app-icon.png")
    side = min(rgba.size)
    sq = rgba.crop(((rgba.width - side) // 2, (rgba.height - side) // 2, (rgba.width + side) // 2, (rgba.height + side) // 2))
    fit = lambda n: sq.resize((min(n, side),) * 2, Image.LANCZOS)
    fit(16).save(OUT / "favicon-16.png"); fit(32).save(OUT / "favicon-32.png"); fit(180).save(OUT / "apple-touch-icon.png")
    sq.save(OUT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print("icons written to", OUT)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__))

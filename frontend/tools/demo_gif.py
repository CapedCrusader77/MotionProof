"""Assemble the README demo GIF from the frames of ``record-demo.mjs``.

    uv run python frontend/tools/demo_gif.py <frames folder> docs/images/demo.gif

Each frame gets its caption in a bar below the screenshot; a closing card states the result of
the separate 1000-assembly simulation. Frame times come from frames.json.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W = 960                       # output width; screenshots are 1280 x 800
BAR = 76                      # caption bar height
BG, FG, MUTED, ACCENT = (14, 14, 16), (236, 236, 236), (150, 150, 155), (232, 120, 100)


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("DejaVuSans.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def captioned(png: Path, caption: str) -> Image.Image:
    shot = Image.open(png).convert("RGB")
    shot = shot.resize((W, round(shot.height * W / shot.width)), Image.Resampling.LANCZOS)
    img = Image.new("RGB", (W, shot.height + BAR), BG)
    img.paste(shot, (0, 0))
    d = ImageDraw.Draw(img)
    d.text((18, shot.height + 10), "64-scenario demo", font=font(15), fill=ACCENT)
    for i, line in enumerate(textwrap.wrap(caption, 104)[:2]):
        d.text((18, shot.height + 30 + 20 * i), line, font=font(17), fill=FG)
    return img


def end_card(size: tuple[int, int]) -> Image.Image:
    img = Image.new("RGB", size, BG)
    d = ImageDraw.Draw(img)
    y = size[1] // 2 - 120
    d.text((60, y), "Separate 1000-assembly simulation", font=font(22), fill=ACCENT)
    for i, line in enumerate(["259 of 261 failures exceeded 2 mm of direction error",
                              "when the elbow reversed."]):
        d.text((60, y + 44 + 40 * i), line, font=font(32), fill=FG)
    d.text((60, y + 150), "Simulation result, not a hardware test.", font=font(22), fill=FG)
    d.text((60, y + 200), "github.com/CapedCrusader77/MotionProof", font=font(18), fill=MUTED)
    return img


def main(src: Path, dst: Path) -> None:
    meta = json.loads((src / "frames.json").read_text(encoding="utf-8"))
    imgs = [captioned(src / f["file"], f["caption"]) for f in meta]
    times = [int(f["ms"]) for f in meta]
    imgs.append(end_card(imgs[0].size))
    times.append(8000)
    pal = [im.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
           for im in imgs]
    dst.parent.mkdir(parents=True, exist_ok=True)
    pal[0].save(dst, save_all=True, append_images=pal[1:], duration=times, loop=0,
                optimize=True, disposal=1)
    print(f"{dst}: {len(pal)} frames, {sum(times) / 1000:.1f} s, "
          f"{dst.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

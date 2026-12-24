"""Assemble the README demo GIF from the frames of ``record-demo.mjs``.

    uv run python frontend/tools/demo_gif.py <frames folder> docs/images/demo.gif

Each frame gets its caption below the screenshot. A last card shows the separate run of 1000
assemblies, from the end of docs/images/title.gif (scripts/make_title_anim.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from place_screenshots import with_palette  # noqa: E402

FONTS = ROOT / "motionproof" / "reporting" / "fonts"
W, BAR = 960, 74  # output width, height of the caption
INK, GREY, LINE = "#16191d", "#4a525b", "#a5adb5"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONTS / f"SofiaSans-{'Bold' if bold else 'Regular'}.ttf", size)


def wrapped(d: ImageDraw.ImageDraw, text: str, face: ImageFont.FreeTypeFont, room: int
            ) -> list[str]:
    lines = [""]
    for word in text.split():
        trial = f"{lines[-1]} {word}".strip()
        if d.textlength(trial, font=face) <= room:
            lines[-1] = trial
        else:
            lines.append(word)
    return lines


def captioned(png: Path, caption: str) -> Image.Image:
    shot = Image.open(png).convert("RGB")
    shot = shot.resize((W, round(shot.height * W / shot.width)), Image.Resampling.LANCZOS)
    img = Image.new("RGB", (W, shot.height + BAR), "white")
    img.paste(shot, (0, 0))
    d = ImageDraw.Draw(img)
    d.line((0, shot.height, W, shot.height), fill=INK, width=1)
    lines = wrapped(d, caption, font(20), W - 40)
    top = shot.height + (BAR - 25 * len(lines)) // 2 + 20
    for i, line in enumerate(lines):
        d.text((20, top + 25 * i), line, font=font(20), fill=INK, anchor="ls", features=["pnum"])
    return img


def end_card(size: tuple[int, int]) -> Image.Image:
    run = Image.open(ROOT / "docs" / "images" / "title.gif")
    run.seek(run.n_frames - 1)
    run = run.convert("RGB")
    run = run.resize((W - 60, round(run.height * (W - 60) / run.width)), Image.Resampling.LANCZOS)
    img = Image.new("RGB", size, "white")
    img.paste(run, (30, 96))
    d = ImageDraw.Draw(img)
    d.text((58, 62), "The same joint, a thousand times", font=font(30, True), fill=INK, anchor="ls")
    y = 96 + run.height + 70
    d.text((58, y), "Simulated, not measured on hardware.", font=font(20), fill=GREY, anchor="ls")
    d.text((58, y + 28), "github.com/CapedCrusader77/MotionProof", font=font(20), fill=GREY,
           anchor="ls")
    return img


def main(src: Path, dst: Path) -> None:
    meta = json.loads((src / "frames.json").read_text(encoding="utf-8"))
    imgs = [captioned(src / f["file"], f["caption"]) for f in meta]
    times = [int(f["ms"]) for f in meta]
    imgs.append(end_card(imgs[0].size))
    times.append(7000)
    pal = [with_palette(im, 160) for im in imgs]
    dst.parent.mkdir(parents=True, exist_ok=True)
    pal[0].save(dst, save_all=True, append_images=pal[1:], duration=times, loop=0,
                optimize=True, disposal=1)
    print(f"{dst}: {len(pal)} frames, {sum(times) / 1000:.1f} s, "
          f"{dst.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

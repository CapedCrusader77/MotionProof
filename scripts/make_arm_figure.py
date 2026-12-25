"""docs/images/robot-loads.png: the example arm beside the table of what its move asks of the drives.

Both halves are pictures of the app, taken by frontend/tools/capture-step.mjs.

    uv run python scripts/make_arm_figure.py <folder with robot-arm.png and robot-table.png>
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops

OUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "robot-loads.png"
GROUND = (241, 243, 244)  # the ground of the 3D view


def main(folder: Path) -> None:
    table = Image.open(folder / "robot-table.png").convert("RGB")
    arm = Image.open(folder / "robot-arm.png").convert("RGB")
    # cut the arm out of its view: where the picture differs clearly from its ground
    arm = arm.crop((0, 0, arm.width, round(arm.height * 0.80)))  # without the axis cross
    far = ImageChops.difference(arm, Image.new("RGB", arm.size, GROUND)).convert("L")
    box = far.point(lambda v: 255 if v > 45 else 0).getbbox()
    pad = 40
    arm = arm.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                    min(arm.width, box[2] + pad), min(arm.height, box[3] + pad)))
    arm = arm.resize((round(arm.width * table.height / arm.height), table.height),
                     Image.Resampling.LANCZOS)
    im = Image.new("RGB", (arm.width + 56 + table.width + 28, table.height + 56), "white")
    im.paste(Image.new("RGB", (arm.width + 28, im.height), GROUND), (0, 0))
    im.paste(arm, (14, 28))
    im.paste(table, (arm.width + 56, 28))
    im.save(OUT, optimize=True)
    print("wrote", OUT, im.size)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

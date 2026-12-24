"""Put the pictures of the app where the README, the docs and the homepage look for them.

    node frontend/tools/capture-screens.mjs <server> <folder>
    node frontend/tools/capture-step.mjs <server> <project> <hinge> <arm> <folder>
    uv run python scripts/place_screenshots.py <folder>

Flat screens need few colours, so the files are stored with a palette: a third of the size, and
no difference one can see. Then rebuild the tour with scripts/make_tour.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DOCS = ["projects", "workbench", "tolerances", "virtual", "robustness", "sensitivity", "gates",
        "budget", "mechanics", "trust", "benchmarks", "hardware", "step-build", "step-variant"]
HOME = ["workbench", "tolerances", "builder", "robustness", "gates", "trust"]
RENAMED = {"parts": "parts-choice", "reports": "report-sheets"}


# colours that carry a meaning, however little of them there is: conforms, does not, attention
MEANING = [(31, 90, 166), (90, 132, 189), (209, 66, 26), (221, 113, 83), (232, 160, 140),
           (181, 53, 15), (242, 192, 174), (184, 121, 0), (22, 25, 29)]


def with_palette(im: Image.Image, colours: int = 256) -> Image.Image:
    """Stored with a palette. The commonest colours and those that mean something are kept exactly,
    so that the greys and the red of the app stay what they are; the rest is shared by the shades
    of the 3D view."""
    seen = sorted(im.getcolors(1 << 24) or [], reverse=True)
    kept = MEANING + [c for _, c in seen[:colours // 2] if c not in MEANING]
    rest = im.quantize(colours - len(kept), method=Image.Quantize.MEDIANCUT,
                       dither=Image.Dither.NONE).getpalette() or []
    table = [v for c in kept for v in c] + rest[:3 * (colours - len(kept))]
    holder = Image.new("P", (1, 1))
    holder.putpalette(table + [0] * (768 - len(table)))
    return im.quantize(palette=holder, dither=Image.Dither.NONE)


def main(folder: Path) -> None:
    targets = [(n, ROOT / "docs" / "images" / f"{n}.png") for n in DOCS]
    targets += [(n, ROOT / "docs" / "images" / f"{to}.png") for n, to in RENAMED.items()]
    targets += [(n, ROOT / "frontend" / "public" / "home" / f"{n}.png") for n in HOME]
    total = 0
    for name, to in targets:
        source = folder / f"{name}.png"
        if not source.is_file():
            print("no picture of", name)
            continue
        im = Image.open(source).convert("RGB")
        with_palette(im).save(to, optimize=True)
        total += to.stat().st_size
    print(f"{len(targets)} pictures, {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

"""Rebuild docs/images/workflow-tour.gif from the product screenshots in docs/images.

The screenshots come from frontend/tools/capture-screens.mjs and scripts/place_screenshots.py. Each
frame is shown for 2 s, in the order a project is worked: from the model over the tolerances and the
results to what would help, and the report.

    uv run python scripts/make_tour.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from place_screenshots import with_palette

IMAGES = Path(__file__).resolve().parents[1] / "docs" / "images"
ORDER = ["projects", "workbench", "tolerances", "virtual", "robustness", "sensitivity", "budget",
         "gates", "parts-choice", "report-sheets"]
SIZE = (1100, 688)

frames = []
for name in ORDER:
    im = Image.open(IMAGES / f"{name}.png").convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)
    frames.append(with_palette(im, 200))
out = IMAGES / "workflow-tour.gif"
frames[0].save(out, save_all=True, append_images=frames[1:], duration=2000, loop=0, optimize=True)
print("wrote", out, f"{out.stat().st_size / 1e6:.1f} MB, {len(frames)} frames")

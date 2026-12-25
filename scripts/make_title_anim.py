"""Animated README title from a real MotionProof experiment (no numbers made up here).

Replays an experiment's results.jsonl in order: every dot is one virtual assembly that drops onto
the pile of those with the same direction error, red beyond the limit, while the pass rate and its
95 % Wilson interval settle. Drawn like the figure on the Robustness screen.

    uv run python scripts/make_title_anim.py workspace/projects/PRJ_001/experiments/EXP_001
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images" / "title.gif"
FONTS = ROOT / "motionproof" / "reporting" / "fonts"
INK, GREY, LINE, PALE = "#16191d", "#4a525b", "#a5adb5", "#dadee2"
BLUE, RED, BAND = "#1f5aa6", "#d1421a", "#b9cbe3"
W, H, S = 1200, 420, 3  # drawn S times as large and scaled down, so that edges are smooth
STEPS, FALL, HOLD = 60, 4, 26  # frames while assemblies arrive, frames of a fall, still frames
LEFT, RIGHT, BASE, TOP = 470, 1172, 358, 44  # the figure


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def face(size: float, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONTS / f"SofiaSans-{'Bold' if bold else 'Regular'}.ttf", size * S)


def main(exp_dir: Path) -> None:
    manifest = json.loads((exp_dir / "manifest.json").read_text(encoding="utf-8"))
    lines = (exp_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [r for r in (json.loads(x) for x in lines) if r["valid"]]
    limit = 1e3 * next(c["limit"] for c in manifest["config"]["constraints"]
                       if c["metric"] == "direction_error_ee")
    ok = np.array([r["passed"] for r in rows])
    err = np.array([r["metrics"]["direction_error_ee"] for r in rows]) * 1e3
    n_all = len(rows)
    lo, hi = 0.0, 1.03 * float(err.max())

    # the widest dots whose tallest pile still fits; piles stand from the limit outwards
    for pitch in np.arange(12.0, 3.0, -0.25):
        wide = (hi - lo) / ((RIGHT - LEFT) / pitch)
        pile = np.floor((err - limit) / wide).astype(int)
        if np.bincount(pile - pile.min()).max() * pitch <= BASE - TOP - 26:
            break
    px = lambda v: LEFT + (v - lo) / (hi - lo) * (RIGHT - LEFT)
    x = px(limit + (pile + 0.5) * wide)

    # when each assembly arrives, in frames: slowly at first, then faster
    arrive = STEPS * (np.arange(1, n_all + 1) / n_all) ** (1 / 1.9)
    height, rest = {}, np.zeros(n_all)
    for i in range(n_all):  # in the order of the run, so that a pile grows from below
        height[pile[i]] = height.get(pile[i], 0) + 1
        rest[i] = BASE - (height[pile[i]] - 0.5) * pitch

    frames: list[Image.Image] = []
    for f in range(STEPS + FALL + 1):
        im = Image.new("RGB", (W * S, H * S), "white")
        d = ImageDraw.Draw(im)

        def text(at: tuple[float, float], s: str, size: float, colour: str = INK,
                 bold: bool = False, anchor: str = "ls", tabular: bool = False) -> None:
            d.text((at[0] * S, at[1] * S), s, font=face(size, bold), fill=colour, anchor=anchor,
                   features=None if tabular else ["pnum"])

        def line(x0: float, y0: float, x1: float, y1: float, colour: str, w: float) -> None:
            d.line((x0 * S, y0 * S, x1 * S, y1 * S), fill=colour, width=round(w * S))

        landed = arrive + FALL <= f
        n, k = int(landed.sum()), int(ok[landed].sum())
        text((36, 84), "MotionProof", 50, bold=True)
        text((37, 116), "What tolerances do to motion", 21, GREY)
        if n:
            a, b = wilson(k, n)
            text((36, 212), f"{k:,} of {n:,}", 44, bold=True, tabular=n < n_all)
            text((37, 242), "virtual assemblies meet every requirement", 17.5)
            at = lambda share: 37 + 340 * share
            line(at(0), 280, at(1), 280, PALE, 3)
            d.rectangle((at(a) * S, 274 * S, at(b) * S, 286 * S), fill=BAND)
            line(at(k / n), 270, at(k / n), 290, BLUE, 3)
            text((37, 316), f"{100 * k / n:.1f} %, 95 % interval {100 * a:.1f} to {100 * b:.1f} %",
                 17.5)
        text((37, 388), "A robot joint with a 33:1 gearbox, reversing.", 14.5, GREY)
        text((37, 407), "Synthetic design with assumed tolerances: simulated, not measured.", 14.5,
             GREY)

        lx = px(limit)
        r = pitch / 2 - 0.55
        for i in np.flatnonzero(arrive <= f):
            q = min(1.0, (f - arrive[i]) / FALL)
            y = TOP + 6 + (rest[i] - TOP - 6) * q * q  # falling
            box = ((x[i] - r) * S, (y - r) * S, (x[i] + r) * S, (y + r) * S)
            if err[i] <= limit and not ok[i]:  # misses one of the other requirements
                d.ellipse(box, outline=RED, width=round(1.3 * S))
            else:
                d.ellipse(box, fill=BLUE if err[i] <= limit else RED)
        # the limit, hatched on the side that is not allowed
        y = BASE
        while y - 9 >= TOP - 6:
            line(lx, y, lx + 9, y - 9, INK, 0.7)
            y -= 6
        line(lx, TOP - 12, lx, BASE, INK, 1.6)
        text((lx, TOP - 18), f"≤ {limit:g} mm", 17, bold=True, anchor="ms")
        line(LEFT, BASE, RIGHT, BASE, LINE, 1)
        for t in np.arange(0, hi, 0.5):
            line(px(t), BASE, px(t), BASE + 5, LINE, 1)
            text((px(t), BASE + 21), f"{t:.1f}", 14, GREY, anchor="ms")
        text((RIGHT, BASE + 46), "direction error at the tool, mm", 15.5, GREY, anchor="rs")
        frames.append(im.resize((W, H), Image.Resampling.LANCZOS))

    pal = frames[-1].quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    q = [fr.quantize(palette=pal, dither=Image.Dither.NONE) for fr in frames]
    q[0].save(OUT, save_all=True, append_images=q[1:],
              duration=[70] * (len(q) - 1) + [140 * HOLD], loop=0, optimize=True)
    print("wrote", OUT, f"{OUT.stat().st_size / 1e6:.2f} MB, {len(q)} frames, "
                        f"{int(ok.sum())} of {n_all}, dots {pitch} px apart")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

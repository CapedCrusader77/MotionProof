"""README result figure from a real MotionProof experiment (no numbers made up here).

Reads an experiment's results and draws three panels:
  a) every virtual assembly: output backlash against the direction error at the tool, red when it
     misses a requirement, the limit hatched on the side that is not allowed;
  b) what moves the direction error (Spearman rank correlation with its 95 % interval);
  c) how many would pass if another direction error were allowed, with the 95 % interval.

    uv run python scripts/make_result_figures.py workspace/projects/PRJ_001/experiments/EXP_001
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from motionproof.core.display import plain_name, sentence  # noqa: E402
from motionproof.experiments.runner import Experiment  # noqa: E402
from motionproof.sensitivity.analysis import analyse  # noqa: E402
from motionproof.statistics.robustness import wilson_interval  # noqa: E402

OUT = ROOT / "docs" / "images" / "results.png"
INK, GREY, LINE, PALE = "#16191d", "#4a525b", "#a5adb5", "#dadee2"
BLUE, RED, BAND = "#1f5aa6", "#d1421a", "#d3deee"
METRIC = "direction_error_ee"


def hatch(ax, x0: float, x1: float, y: float, up: float, step: float, lean: float) -> None:
    """Short strokes along a limit, on the side that is not allowed."""
    for x in np.arange(x0, x1 - lean, step):
        ax.plot([x, x + lean], [y, y + up], color=INK, lw=0.6, clip_on=True, zorder=1)


def main(exp_dir: Path) -> None:
    for f in (ROOT / "motionproof/reporting/fonts").glob("*.ttf"):
        font_manager.fontManager.addfont(str(f))
    exp = Experiment.open(exp_dir)
    rows = [r for r in exp.results() if r["valid"]]
    limits = exp.manifest["config"]["constraints"]
    name, limit = next((c["name"], 1e3 * c["limit"]) for c in limits if c["metric"] == METRIC)
    ok = np.array([r["passed"] for r in rows])
    others = np.array([all(v["passed"] for k, v in r["constraints"].items() if k != name)
                       for r in rows])
    backlash = np.array([r["metrics"]["backlash"] for r in rows]) * 1e3  # mrad
    err = np.array([r["metrics"][METRIC] for r in rows]) * 1e3  # mm
    n, k = len(rows), int(ok.sum())
    lo, hi = wilson_interval(k, n)
    x, metrics, _ = exp.metric_matrix()
    ranks = analyse(exp.names, x, metrics, METRIC)["rank_correlation"]["rows"][:8]

    with matplotlib.rc_context({
            "font.family": ["Sofia Sans", "DejaVu Sans"], "font.size": 12,
            "axes.edgecolor": LINE, "axes.labelcolor": GREY, "xtick.color": GREY,
            "ytick.color": GREY, "axes.spines.top": False, "axes.spines.right": False,
            "axes.linewidth": 0.8, "xtick.major.width": 0.8, "ytick.major.width": 0.8}):
        fig = Figure(figsize=(15, 5.1), dpi=150)

        def panel(left: float, wide: float, title: str, sub: str,  # type: ignore[no-untyped-def]
                  words: float | None = None):
            ax = fig.add_axes((left, 0.185, wide, 0.61))
            words = left if words is None else words  # where the title starts
            fig.text(words, 0.93, title, fontsize=15.5, fontweight="bold", color=INK)
            fig.text(words, 0.875, sub, fontsize=12, color=GREY)
            return ax

        a = panel(0.04, 0.30, f"{k:,} of {n:,} assemblies meet every requirement",
                  f"{100 * k / n:.1f} %, 95 % interval {100 * lo:.1f} to {100 * hi:.1f} %")
        a.scatter(backlash[ok], err[ok], s=11, c=BLUE, alpha=0.75, linewidths=0, zorder=2)
        a.scatter(backlash[~ok], err[~ok], s=11, c=RED, alpha=0.85, linewidths=0, zorder=2)
        x0, x1 = backlash.min() - 0.1, backlash.max() + 0.1
        a.set_xlim(x0, x1)
        a.set_ylim(-0.03, err.max() * 1.05)
        a.axhline(limit, color=INK, lw=1.4, zorder=3)
        hatch(a, x0, x1, limit, 0.05, 0.05, 0.05)
        a.annotate(f"≤ {limit:g} mm", (x0, limit), (4, -5), textcoords="offset points", va="top",
                   color=INK, fontweight="bold")
        a.set_xlabel("backlash of the assembly, mrad")
        a.set_ylabel("direction error at the tool, mm")

        clear = [plain_name(r["parameter"]) for r in ranks[:2]]
        b = panel(0.55, 0.15, f"{sentence(clear[0])} and {clear[1]} move it most",
                  "rank correlation with the direction error, 95 % interval", words=0.387)
        for y, r in enumerate(ranks):
            sure = r["interval"][0] * r["interval"][1] > 0
            c = BLUE if sure else LINE
            b.axhline(y, color=PALE, lw=0.7, zorder=0)
            b.plot(r["interval"], [y, y], color=c, lw=2, solid_capstyle="butt")
            b.plot(r["rho"], y, "o", ms=7, mfc=c if sure else "white", mec=c, mew=1.3)
        b.axvline(0, color=INK, lw=0.9, zorder=0)
        b.set_ylim(len(ranks) - 0.5, -0.5)
        b.set_xlim(-0.65, 0.65)
        b.set_yticks(range(len(ranks)), [sentence(plain_name(r["parameter"])) for r in ranks])
        b.tick_params(axis="y", length=0, labelcolor=INK, pad=8)
        b.spines["left"].set_visible(False)
        b.set_xlabel("lowers it          raises it")

        grid = np.linspace(0, err.max() * 1.02, 300)
        share = np.array([np.mean((err <= g) & others) for g in grid])
        band = np.array([wilson_interval(round(s * n), n) for s in share])
        most = float(np.mean(others))  # what is left when any direction error is allowed
        wide = next(g for g in np.arange(limit, grid[-1] + 0.1, 0.1)
                    if np.mean((err <= g + 1e-9) & others) >= most - 0.005)
        c = panel(0.768, 0.22, f"Allowing more helps up to {wide:.1f} mm",
                  f"then {100 * (1 - most):.0f} % still miss another requirement")
        c.fill_between(grid, 100 * band[:, 0], 100 * band[:, 1], color=BAND, lw=0)
        c.plot(grid, 100 * share, color=BLUE, lw=2)
        c.plot([limit, limit], [0, 100 * k / n], color=INK, lw=1.4)
        c.plot(limit, 100 * k / n, "o", ms=7, color=BLUE)
        c.annotate(f"{100 * k / n:.1f} % now", (limit, 100 * k / n), (-9, 4), ha="right",
                   textcoords="offset points", color=INK, fontweight="bold")
        c.set_xlim(0, grid[-1])
        c.set_ylim(0, 102)
        c.set_yticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100 %"])
        c.grid(axis="y", color=PALE, lw=0.7)
        c.set_axisbelow(True)
        c.set_xlabel("direction error allowed, mm")
        c.set_ylabel("assemblies that pass")

        fig.text(0.04, 0.02, "Reference robot joint with a two-stage 33:1 planetary gearbox, "
                 "reversing. Synthetic design with assumed tolerances: simulated, not measured.",
                 color=GREY, fontsize=11)
        fig.savefig(OUT, facecolor="white")
    print("wrote", OUT, f"pass {k}/{n}; at most {100 * most:.1f} %;",
          [(r["parameter"], round(r["rho"], 2)) for r in ranks[:4]])


if __name__ == "__main__":
    main(Path(sys.argv[1]))

"""The run that the public homepage shows, from a finished experiment. Nothing here is invented.

The published run is the one in the README: the demo experiment with 1000 assemblies, seed 42.

    uv run python scripts/export_homepage_run.py workspace/projects/PRJ_001/experiments/EXP_002

Writes frontend/public/assets/motionproof/data.json, small enough to load with the page.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from motionproof.experiments.runner import Experiment  # noqa: E402
from motionproof.sensitivity.analysis import analyse  # noqa: E402

OUT = ROOT / "frontend/public/assets/motionproof/data.json"
METRIC = "direction_error_ee"


def main(directory: Path) -> None:
    exp = Experiment.open(directory)
    m = exp.manifest
    runs = [r for r in exp.results() if r["valid"]]
    limit = next(c["limit"] for c in m["config"]["constraints"] if c["metric"] == METRIC)
    x, metrics, _ = exp.metric_matrix()
    ranks = analyse(exp.names, x, metrics, METRIC)["rank_correlation"]
    data = {
        "provenance": {
            "generated": date.today().isoformat(), "model": m["model"]["name"],
            "synthetic": m["model"]["synthetic"],
            "statement": "Synthetic reference design created by MotionProof. Tolerances, motor and "
                         "gearbox values are illustrative assumptions, not anyone's hardware.",
            "versions": {k: m["versions"][k] for k in ("motionproof", "mujoco")},
            "experiment": {"name": m["name"], "scenarios": len(m["design"]["values"]),
                           "valid": len(runs), "passed": sum(bool(r["passed"]) for r in runs),
                           "seed": m["config"]["sampling"]["seed"], "limit": limit}},
        "population": {METRIC: [round(r["metrics"][METRIC], 6) for r in runs],
                       "passed": [bool(r["passed"]) for r in runs]},
        "sensitivity": {"metric": METRIC, "method": ranks["method"], "caveat": ranks["caveat"],
                        "rows": [{"parameter": r["parameter"], "rho": round(r["rho"], 4),
                                  "interval": [round(v, 4) for v in r["interval"]]}
                                 for r in ranks["rows"][:8]]}}
    OUT.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    e = data["provenance"]["experiment"]
    print(f"{e['passed']} of {e['valid']} pass, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))

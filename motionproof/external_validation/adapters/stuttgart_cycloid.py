"""DaRUS-4454 adapter: transmission error of a cycloidal drive at many operating points.

One file per measurement. The operating point is in the file name:
``tau_load=<N*m>_theta_dot=<rad/s>_T=<degC>``. The columns are ``theta`` (input-side position,
rad, unwrapped) and ``theta_TE`` (transmission error, rad), as the publisher's ``read_data.m``
and ``plot_figures.m`` name them. The original upload is CSV; DaRUS serves a converted ``.tab``
by default, whose checksum is not the published one, so the original is requested.
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from motionproof.external_validation.adapters.base import Adapter, RemoteFile
from motionproof.external_validation.provenance.store import USER_AGENT
from motionproof.external_validation.schemas.trial import SchemaError, Signal, Trial

META = ("https://darus.uni-stuttgart.de/api/datasets/:persistentId/"
        "?persistentId=doi:10.18419/DARUS-4454")
ACCESS = "https://darus.uni-stuttgart.de/api/access/datafile/{id}?format=original"
COLUMNS = ("theta", "theta_TE")
NAME = re.compile(r"tau_load=(-?\d+\.?\d*)_theta_dot=(-?\d+\.?\d*)_T=(\d+\.?\d*)\.(?:csv|tab)$")


def operating_point(rel: str) -> tuple[float, float, float]:
    """(load torque N*m, input speed rad/s, lubricant temperature degC) from a file name."""
    m = NAME.search(rel)
    if m is None:
        raise SchemaError(f"{rel}: operating point missing from the file name")
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


class StuttgartCycloid(Adapter):
    key = "stuttgart-cycloid"

    def _metadata(self, root: Path) -> dict[str, Any]:
        cache = self.raw(root) / "_darus_metadata.json"
        if not cache.exists():
            req = urllib.request.Request(META, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(r.read())
        meta = json.loads(cache.read_text(encoding="utf-8"))
        data: dict[str, Any] = meta["data"]["latestVersion"]
        return data

    def remote_files(self, root: Path) -> list[RemoteFile]:
        out = []
        for f in self._metadata(root)["files"]:
            folder = f.get("directoryLabel")
            if folder not in ("identification", "validation"):
                continue
            df = f["dataFile"]
            name = df.get("originalFileName") or df["filename"]
            out.append(RemoteFile(f"{folder}/{name}", ACCESS.format(id=df["id"]), "md5",
                                  df["md5"], folder))
        return out

    def load(self, root: Path, rel: str) -> Trial:
        path = self.raw(root) / rel
        tau, speed, temp = operating_point(rel)
        with path.open(encoding="utf-8") as fh:
            first = fh.readline().strip()
        delim = "\t" if "\t" in first else ","
        header = [h.strip().strip('"') for h in first.split(delim)]
        if tuple(header) != COLUMNS:
            raise SchemaError(f"{rel}: columns {header}, expected {COLUMNS}")
        rows = np.loadtxt(path, delimiter=delim, skiprows=1, ndmin=2)
        if rows.shape[1] != 2:
            raise SchemaError(f"{rel}: {rows.shape[1]} columns, expected 2")
        signals = {c: Signal(c, rows[:, i], "rad", c) for i, c in enumerate(COLUMNS)}
        role = rel.split("/")[0]
        cond = {"published_role": role, "tau_load_Nm": tau, "theta_dot_rad_s": speed,
                "T_degC": temp}
        return Trial(self.key, f"{role}/tau={tau}/w={speed}/T={temp}", rel, signals, cond)

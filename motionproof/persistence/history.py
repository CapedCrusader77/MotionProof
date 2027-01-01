"""Earlier versions of a model file.

Every time an edited model is saved, the file that it replaces is kept in ``history/`` next to it,
numbered from 1. The list says what each edit changed, and an earlier version can be made the
current one again. That is an edit like any other: the version it replaces is kept too, so nothing
is lost by going back.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from motionproof.core.files import write_atomic
from motionproof.core.schema import MechanicalModelSpec
from motionproof.statistics.versus import spec_changes

KEPT = 100  # versions per model; the oldest go first


def _files(directory: Path) -> list[tuple[int, Path]]:
    found = []
    for p in (directory / "history").glob("*.yaml"):
        if p.stem.isdigit():
            found.append((int(p.stem), p))
    return sorted(found)


def keep(directory: Path, coming: MechanicalModelSpec) -> None:
    """Put the current model file aside before ``coming`` is written in its place."""
    path = directory / "model.yaml"
    if not path.is_file():
        return
    old = _files(directory)
    text = path.read_text(encoding="utf-8")
    try:
        if _plain(yaml.safe_load(text)) == coming.model_dump(mode="json", by_alias=True):
            return  # saved without a change
    except (ValueError, yaml.YAMLError):
        pass  # not readable as a model any more: all the more reason to keep it
    n = old[-1][0] + 1 if old else 1
    folder = directory / "history"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    write_atomic(folder / f"{n:04d}.yaml", f"# replaced {stamp}\n{text}")
    for _, p in old[: max(0, len(old) + 1 - KEPT)]:
        p.unlink(missing_ok=True)


def read(directory: Path, number: int) -> dict[str, Any]:
    path = directory / "history" / f"{number:04d}.yaml"
    if not path.is_file():
        raise KeyError(f"this model has no version {number}")
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return raw


def _plain(raw: dict[str, Any]) -> dict[str, Any]:
    """With every default written out, so that two versions differ only where they mean to."""
    return MechanicalModelSpec.model_validate(raw).model_dump(mode="json", by_alias=True)


def moves_alike(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two versions have the same moving parts. The inventory of the parts belongs to
    those that the model has now."""
    return all(a.get(k) == b.get(k) for k in ("source", "mechanism"))


def versions(directory: Path) -> list[dict[str, Any]]:
    """The edits of a model, the latest first: when each was made and what it changed. Restoring
    version ``number`` undoes that edit and all after it."""
    files = _files(directory)
    now = _plain(yaml.safe_load((directory / "model.yaml").read_text(encoding="utf-8")))
    out: list[dict[str, Any]] = []
    after = now
    for n, path in reversed(files):
        head, _, text = path.read_text(encoding="utf-8").partition("\n")
        try:
            before = _plain(yaml.safe_load(text))
        except (ValueError, yaml.YAMLError):
            break  # edited by hand, or written by a version of MotionProof with another schema
        found = spec_changes(before, after)
        out.append({"number": n, "at": head.removeprefix("# replaced ").strip(),
                    "changes": found[:50], "more": max(0, len(found) - 50),
                    "restorable": moves_alike(before, now)})
        after = before
    return out

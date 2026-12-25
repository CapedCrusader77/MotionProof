"""The tolerances of a model as a table: out to a spreadsheet, and back.

One row per tolerance, one column per value (``COLUMNS``). Reading a table back never deletes
anything and never guesses:

* A row whose ``id`` exists changes that tolerance; an empty cell and a missing column leave the
  value alone. A row with a new ``id`` adds a tolerance and has to be complete.
* What is simulated is the distribution, not the limits. When a row has new limits and the cells of
  its distribution were not touched, the distribution moves and stretches with the zone, and the
  preview says so. Otherwise a tighter tolerance would change nothing.
* ``plan`` only says what would happen, with every problem by line. The caller writes the result.

Spreadsheets of some countries write ``0,015`` and separate cells by semicolons; both are read.
"""

from __future__ import annotations

import copy
import csv
import io
import math
from typing import Any

from pydantic import ValidationError

from motionproof.core.schema import MechanicalModelSpec, Tolerance

TEXTS = ("component", "feature", "parameter", "characteristic", "category", "unit", "confidence",
         "source", "note")
NUMBERS = ("nominal", "upper", "lower")
SPREAD = ("mean", "std", "low", "high")
COLUMNS = ("id", "component", "feature", "parameter", "characteristic", "category", "nominal",
           "upper", "lower", "unit", "distribution", *SPREAD, "confidence", "source", "note")
PARAMETERS = {"uniform": ("low", "high"), "normal": ("mean", "std"),
              "truncated_normal": ("mean", "std", "low", "high")}
MAX_ROWS = 5000
RISKY = ("=", "+", "-", "@", "\t")  # a spreadsheet would run such a text as a formula


def _out(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float | int):
        return f"{value:.12g}"
    text = str(value)
    return "'" + text if text.startswith(RISKY) else text


def to_csv(spec: MechanicalModelSpec) -> str:
    """The table, with the mark by which a spreadsheet recognises UTF-8 at the start."""
    buffer = io.StringIO()
    w = csv.writer(buffer, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for t in spec.tolerances:
        row = t.model_dump(mode="json")
        d = row["distribution"]
        row |= {k: d.get(k) if d["type"] in PARAMETERS else None for k in SPREAD}
        row["distribution"] = d["type"]
        w.writerow([_out(row[c]) for c in COLUMNS])
    return "\ufeff" + buffer.getvalue()


def _number(text: str, comma: bool) -> float:
    s = text.replace("−", "-").replace("\u00a0", "").replace(" ", "")
    if comma and "." not in s:
        s = s.replace(",", ".")
    value = float(s)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def follow(d: dict[str, Any], old: tuple[float, float], new: tuple[float, float]
           ) -> dict[str, Any] | None:
    """The distribution moved and stretched with its zone; ``None`` where that has no meaning."""
    if d["type"] not in PARAMETERS or old[1] <= old[0]:
        return None
    k = (new[1] - new[0]) / (old[1] - old[0])
    out = dict(d)
    for key in ("mean", "low", "high"):
        if key in d:
            out[key] = float(f"{new[0] + (d[key] - old[0]) * k:.12g}")
    if "std" in d:
        out["std"] = float(f"{d['std'] * k:.12g}")
    return out


def _same(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-15)


def _said(e: ValidationError) -> list[str]:
    out = []
    for x in e.errors():
        where = ".".join(str(p) for p in x["loc"] if p not in PARAMETERS)
        what = "is missing" if x["type"] == "missing" else x["msg"].removeprefix("Value error, ")
        out.append(f"{where} {what}" if where else what)
    return out


def _distribution(old: dict[str, Any] | None, kind: str, cells: dict[str, float],
                  zone: tuple[float, float], notes: list[str]) -> dict[str, Any]:
    if old is not None and kind == old["type"]:
        if kind not in PARAMETERS:
            return old
        return old | {k: v for k, v in cells.items()
                      if k in PARAMETERS[kind] and not _same(old.get(k), v)}
    if kind not in PARAMETERS:
        raise ValueError(f"a distribution of the kind {kind!r} cannot be written in a table; "
                         f"use {', '.join(PARAMETERS)}, or set it on the Tolerances screen")
    if kind == "uniform" and not cells.keys() & {"low", "high"}:
        notes.append("spread evenly over the whole zone")
        return {"type": kind, "low": zone[0], "high": zone[1]}
    lacking = [k for k in PARAMETERS[kind] if k not in cells]
    if lacking:
        raise ValueError(f"a {kind} distribution needs {' and '.join(lacking)}")
    return {"type": kind} | {k: cells[k] for k in PARAMETERS[kind]}


def _row(cells: dict[str, str], old: Tolerance | None, comma: bool) -> tuple[Tolerance, list[str]]:
    """The tolerance that one row describes, and what there is to say about it."""
    raw: dict[str, Any] = (old.model_dump(mode="json") if old is not None
                           else {"id": cells["id"]})
    before = copy.deepcopy(raw)
    notes: list[str] = []
    numbers: dict[str, float] = {}
    for key in (*NUMBERS, *SPREAD):
        if cells.get(key):
            try:
                numbers[key] = _number(cells[key], comma)
            except ValueError:
                raise ValueError(f"{key}: {cells[key]!r} is not a number") from None
    for key in TEXTS:
        if cells.get(key):
            raw[key] = cells[key].removeprefix("'")
    for key in NUMBERS:
        if key in numbers and not _same(raw.get(key), numbers[key]):
            raw[key] = numbers[key]
    lacking = [k for k in ("component", "parameter", "category", *NUMBERS, "unit", "source",
                           "confidence") if raw.get(k) is None]
    if old is None and not cells.get("distribution"):
        lacking.append("distribution")
    if lacking:
        raise ValueError(f"a new tolerance needs {', '.join(lacking)}")
    if raw["upper"] < raw["lower"]:
        raise ValueError("the upper deviation is below the lower deviation")
    zone = (raw["nominal"] + raw["lower"], raw["nominal"] + raw["upper"])
    kind = cells.get("distribution") or before["distribution"]["type"]
    raw["distribution"] = _distribution(before.get("distribution"), kind,
                                        {k: v for k, v in numbers.items() if k in SPREAD}, zone,
                                        notes)
    if old is not None and raw["distribution"] == before["distribution"]:
        was = (old.lower_limit, old.upper_limit)
        if not (_same(was[0], zone[0]) and _same(was[1], zone[1])):
            moved = follow(before["distribution"], was, zone)
            raw["distribution"] = moved or before["distribution"]
            notes.append("the distribution follows the new limits" if moved else
                         "the distribution stays as it was: what is simulated does not change")
    return Tolerance.model_validate(raw), notes


def _changes(old: Tolerance, new: Tolerance) -> list[dict[str, Any]]:
    a, b = old.model_dump(mode="json"), new.model_dump(mode="json")
    out = []
    for key in (*NUMBERS, *TEXTS):
        if a.get(key) != b.get(key):
            out.append({"field": key, "before": a.get(key), "after": b.get(key)})
    x, y = a["distribution"], b["distribution"]
    if x["type"] != y["type"]:
        out.append({"field": "distribution", "before": x["type"], "after": y["type"]})
    for key in SPREAD:
        if x.get(key) != y.get(key):
            out.append({"field": key, "before": x.get(key), "after": y.get(key)})
    return out


def plan(spec: MechanicalModelSpec, text: str) -> dict[str, Any]:
    """What reading ``text`` back would do.

    ``rows``: every row with ``status`` new, changed or same, its ``changes`` and ``notes``;
    ``errors``: ``{line, id, message}``, and nothing may be written while there is one;
    ``untouched``: tolerances that the table does not hold; they stay as they are;
    ``tolerances``: the new list for the model, or ``None`` when there are errors."""
    text = text.removeprefix("\ufeff")
    first = next((line for line in text.splitlines() if line.strip()), "")
    mark = max(";\t,", key=first.count)
    table = list(csv.reader(io.StringIO(text), delimiter=mark))
    start = next((i for i, r in enumerate(table) if any(c.strip() for c in r)), None)
    known = {t.id: t for t in spec.tolerances}
    errors: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    result = dict(known)

    def fail(line: int, name: str, message: str) -> None:
        errors.append({"line": line, "id": name, "message": message})
    header = [] if start is None else [c.strip().lower().replace(" ", "_") for c in table[start]]
    foreign = [c for c in header if c and c not in COLUMNS]
    if start is None or "id" not in header:
        fail(1, "", "the first row must name the columns, and one of them must be 'id'")
    elif len(table) - start - 1 > MAX_ROWS:
        fail(1, "", f"more than {MAX_ROWS} rows")
    elif len(set(filter(None, header))) != len([c for c in header if c]):
        fail(start + 1, "", "a column appears twice")
    else:
        seen: set[str] = set()
        for line, cols in enumerate(table[start + 1:], start=start + 2):
            cells = {h: c.strip() for h, c in zip(header, cols, strict=False) if h in COLUMNS}
            if not any(cells.values()):
                continue
            name = cells.get("id", "").removeprefix("'")
            if not name:
                fail(line, "", "the row has no id")
                continue
            if name in seen:
                fail(line, name, "the id appears twice")
                continue
            seen.add(name)
            old = known.get(name)
            try:
                new, notes = _row(cells | {"id": name}, old, mark != ",")
            except ValidationError as e:
                for message in _said(e):
                    fail(line, name, message)
                continue
            except ValueError as e:
                fail(line, name, str(e))
                continue
            result[name] = new
            what = [] if old is None else _changes(old, new)
            rows.append({"line": line, "id": name, "changes": what, "notes": notes,
                         "status": "new" if old is None else "changed" if what else "same"})
    return {
        "rows": rows, "errors": errors, "ignored_columns": foreign,
        "untouched": [t for t in known if t not in {r["id"] for r in rows}],
        "tolerances": None if errors else [t.model_dump(mode="json", exclude_none=True)
                                           for t in result.values()],
    }

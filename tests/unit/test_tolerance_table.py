"""Tolerances out to a spreadsheet and back: nothing lost, nothing guessed, nothing half done."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from motionproof.cli.main import app
from motionproof.core.schema import MechanicalModelSpec
from motionproof.model import MechanicalModel
from motionproof.tolerances import distributions as D
from motionproof.tolerances.table import COLUMNS, follow, plan, to_csv


@pytest.fixture(scope="module")
def spec(reference_model: MechanicalModel) -> MechanicalModelSpec:
    return reference_model.spec


def table(spec: MechanicalModelSpec, **cells: dict[str, str]) -> str:
    """The table of the model with some cells changed, by id."""
    rows = list(csv.DictReader(io.StringIO(to_csv(spec).removeprefix("\ufeff"))))
    for r in rows:
        r.update(cells.get(r["id"], {}))
    out = io.StringIO()
    w = csv.DictWriter(out, COLUMNS)
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def of(p: dict[str, Any], name: str) -> dict[str, Any]:
    return next(t for t in p["tolerances"] if t["id"] == name)


def test_a_table_that_was_not_touched_changes_nothing(spec: MechanicalModelSpec) -> None:
    text = to_csv(spec)
    assert text.startswith("\ufeffid,component,feature") and len(text.splitlines()) == 28
    p = plan(spec, text)
    assert not p["errors"] and not p["untouched"] and {r["status"] for r in p["rows"]} == {"same"}
    assert p["tolerances"] == [t.model_dump(mode="json", exclude_none=True) for t in spec.tolerances]


def test_tighter_limits_take_the_distribution_along(spec: MechanicalModelSpec) -> None:
    """Half the zone about its middle: half the spread, and the same share outside the limits."""
    old = next(t for t in spec.tolerances if t.id == "s2_backlash_sp")
    p = plan(spec, table(spec, s2_backlash_sp={"upper": "0.0075", "lower": "-0.0075"}))
    new = of(p, "s2_backlash_sp")
    assert (new["lower"], new["upper"]) == (-0.0075, 0.0075)
    assert new["distribution"]["mean"] == pytest.approx(old.distribution.mean)
    assert new["distribution"]["std"] == pytest.approx(old.distribution.std / 2)
    row = next(r for r in p["rows"] if r["id"] == "s2_backlash_sp")
    assert row["status"] == "changed" and row["notes"] == ["the distribution follows the new limits"]
    assert [r["id"] for r in p["rows"] if r["status"] != "same"] == ["s2_backlash_sp"]
    # a zone that also moves: the quantiles of the distribution move with it
    moved = follow({"type": "truncated_normal", "mean": 8.0, "std": 0.01, "low": 7.98, "high": 8.03},
                   (7.98, 8.03), (10.0, 10.1))
    assert moved == {"type": "truncated_normal", "mean": 10.04, "std": 0.02, "low": 10.0, "high": 10.1}
    a = D.ppf(old.distribution, 0.9)
    b = D.ppf(type(old.distribution).model_validate(new["distribution"]), 0.9)
    assert b - 0.04 == pytest.approx((a - 0.04) / 2)


def test_a_distribution_that_was_edited_is_taken_as_written(spec: MechanicalModelSpec) -> None:
    p = plan(spec, table(spec, s2_backlash_sp={"upper": "0.01", "std": "0.002"},
                         output_friction={"distribution": "truncated_normal", "mean": "0.05", "std": "0.01"},
                         s1_backlash_sp={"distribution": "uniform", "mean": "", "std": "", "low": "", "high": ""}))
    assert not p["errors"]
    assert of(p, "s2_backlash_sp")["distribution"]["std"] == 0.002
    d = of(p, "output_friction")["distribution"]
    assert (d["type"], d["std"], d["low"], d["high"]) == ("truncated_normal", 0.01, 0.02, 0.1)
    assert of(p, "s1_backlash_sp")["distribution"] == {"type": "uniform", "low": 0.025, "high": 0.055}


def test_commas_semicolons_and_missing_columns(spec: MechanicalModelSpec) -> None:
    """What a spreadsheet of a country with decimal commas writes, with only three columns."""
    p = plan(spec, "\ufeffID;Upper;Lower\r\ns2_backlash_sp;0,0075;−0,0075\r\n;;\r\n")
    assert not p["errors"] and of(p, "s2_backlash_sp")["upper"] == 0.0075
    assert len(p["untouched"]) == 26 and len(p["tolerances"]) == 27  # nothing is deleted
    p = plan(spec, "id\tsource\tcolour\ns2_backlash_sp\tdrawing 4711\tblue\n")
    assert of(p, "s2_backlash_sp")["source"] == "drawing 4711" and p["ignored_columns"] == ["colour"]


def test_a_new_row_adds_a_tolerance_when_it_is_complete(spec: MechanicalModelSpec) -> None:
    head = "id,component,parameter,category,nominal,upper,lower,unit,distribution,mean,std,low,high,confidence,source\n"
    p = plan(spec, head + "cover_height,cover,height,dimensional,12,0.1,-0.1,mm,normal,12,0.03,,,specified,drawing 12\n")
    assert not p["errors"] and p["rows"][0]["status"] == "new" and len(p["tolerances"]) == 28
    assert of(p, "cover_height")["distribution"] == {"type": "normal", "mean": 12.0, "std": 0.03}
    p = plan(spec, head + "cover_height,cover,height,dimensional,12,0.1,-0.1,,normal,12,,,,specified,drawing 12\n")
    assert p["tolerances"] is None and p["errors"] == [
        {"line": 2, "id": "cover_height", "message": "a new tolerance needs unit"}]
    p = plan(spec, head + "cover_height,cover,height,dimensional,12,0.1,-0.1,mm,normal,12,,,,specified,drawing 12\n")
    assert p["errors"][0]["message"] == "a normal distribution needs std"  # and none is invented


@pytest.mark.parametrize(("text", "line", "message"), [
    ("name,upper\nx,1\n", 1, "must be 'id'"),
    ("", 1, "must be 'id'"),
    ("id,upper,upper\n", 1, "twice"),
    ("id,upper\ns2_backlash_sp,thin\n", 2, "upper: 'thin' is not a number"),
    ("id,upper\ns2_backlash_sp,nan\n", 2, "is not a number"),
    ("id,upper\ns2_backlash_sp,0.01\ns2_backlash_sp,0.02\n", 3, "appears twice"),
    ("id,upper\n,0.01\n", 2, "no id"),
    ("id,upper,lower\ns2_backlash_sp,-0.01,0.01\n", 2, "upper deviation is below the lower"),
    ("id,confidence\ns2_backlash_sp,guessed\n", 2, "confidence"),
    ("id,distribution\ns2_backlash_sp,empirical\n", 2, "cannot be written in a table"),
])
def test_problems_are_named_by_line_and_nothing_is_written(spec: MechanicalModelSpec, text: str,
                                                          line: int, message: str) -> None:
    p = plan(spec, text)
    assert p["tolerances"] is None
    assert p["errors"][0]["line"] == line and message in p["errors"][0]["message"]


def test_texts_cannot_run_as_formulas_in_a_spreadsheet(spec: MechanicalModelSpec) -> None:
    raw = spec.model_dump(mode="json", by_alias=True)
    raw["tolerances"][0]["note"] = "=HYPERLINK(\"http://x\")"
    risky = MechanicalModelSpec.model_validate(raw)
    text = to_csv(risky)
    assert "'=HYPERLINK" in text and "\"=HYPERLINK" not in text
    assert {r["status"] for r in plan(risky, text)["rows"]} == {"same"}  # and it comes back as it was


def test_the_table_goes_out_and_comes_back_on_the_command_line(tmp_path: Path) -> None:
    from motionproof.reference.nema17_arm import write_reference_project

    model, sheet = write_reference_project(tmp_path / "m"), tmp_path / "t.csv"
    run = CliRunner().invoke
    assert run(app, ["tolerance", "export", str(model), "-o", str(sheet)]).exit_code == 0
    text = sheet.read_text(encoding="utf-8-sig")
    assert text == run(app, ["tolerance", "export", str(model)]).output.replace("\r\n", "\n")
    assert "nothing to change" in run(app, ["tolerance", "import", str(model), str(sheet)]).output
    sheet.write_text("id,upper,lower\noutput_friction,0.02,-0.02\n", encoding="utf-8")
    tried = run(app, ["tolerance", "import", str(model), str(sheet), "--dry-run"])
    assert tried.exit_code == 0 and "1 tolerance would change" in tried.output
    assert MechanicalModel.load(model).spec.tolerances[19].upper == 0.05  # not yet
    assert run(app, ["tolerance", "import", str(model), str(sheet)]).exit_code == 0
    friction = next(t for t in MechanicalModel.load(model).spec.tolerances if t.id == "output_friction")
    assert (friction.upper, friction.distribution.high) == (0.02, pytest.approx(0.07))
    sheet.write_text("id,upper\noutput_friction,much\n", encoding="utf-8")
    refused = run(app, ["tolerance", "import", str(model), str(sheet)])
    assert refused.exit_code == 2 and "line 2" in refused.output and "nothing was written" in refused.output

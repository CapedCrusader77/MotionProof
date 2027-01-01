"""ISO tolerance classes. Every entry of the tables is checked against the formulas from which the
standard computed them (ISO 286-1, annex: with D the geometric mean of a step), which a slip in one
number does not survive; common fits are checked one by one. In the steps up to 6 mm the
published values are rounded further from the formulas, so these have a wider margin."""

from __future__ import annotations

import math

import pytest

from motionproof.tolerances.iso286 import (
    ABOVE,
    BELOW,
    FINE,
    IT,
    LETTERS,
    STEPS,
    IsoError,
    limits,
    parse,
)


def means(steps: tuple[int, ...]) -> list[float]:
    return [math.sqrt(max(lo, 1) * hi) for lo, hi in zip((0, *steps), steps, strict=False)]


@pytest.mark.parametrize(("text", "upper", "lower"), [
    ("8 g6", -5, -14), ("22 H7", 21, 0), ("25 K7", 6, -15), ("25 N7", -7, -28),
    ("25 P7", -14, -35), ("50 M7", 0, -25), ("40 P9", -26, -88), ("8 N9", 0, -36),
    ("20 js6", 6.5, -6.5), ("20 JS7", 10.5, -10.5), ("30 k6", 15, 2), ("50 m6", 25, 9),
    ("100 s6", 93, 71), ("100 f7", -36, -71), ("60 r6", 60, 41), ("280 M6", -9, -41),
    ("120 h9", 0, -87), ("45 c11", -130, -290), ("35 c11", -120, -280), ("2 K7", 0, -10), ("2 P7", -6, -16),
    ("30 e8", -40, -73), ("70 S7", -48, -78), ("10 d9", -40, -76), ("35 F8", 64, 25),
    ("3 c11", -60, -120), ("3 d9", -20, -45), ("3 e8", -14, -28), ("3 f7", -6, -16),
    ("3 g6", -2, -8), ("3 k6", 6, 0), ("3 m6", 8, 2), ("3 n6", 10, 4), ("3 p6", 12, 6),
    ("3 r6", 16, 10), ("3 s6", 20, 14)])
def test_common_classes(text: str, upper: float, lower: float) -> None:
    got = parse(text)
    assert (got.upper * 1000, got.lower * 1000) == pytest.approx((upper, lower))


def test_the_grades_follow_the_tolerance_unit() -> None:
    """i = 0.45 D^(1/3) + 0.001 D; IT5 is 7 i, and five grades on the width is ten times as large."""
    factor = {5: 7, 6: 10, 7: 16, 8: 25, 9: 40, 10: 64, 11: 100, 12: 160, 13: 250, 14: 400,
              15: 640, 16: 1000}
    for d, column in zip(means(STEPS), range(13), strict=True):
        i = 0.45 * d ** (1 / 3) + 0.001 * d
        for grade, k in factor.items():
            assert IT[str(grade)][column] == pytest.approx(k * i, rel=0.09 if d > 6 else 0.2,
                                                           abs=0.6), (grade, d)
        # IT1 = 0.8 + 0.02 D, IT01 = 0.3 + 0.008 D, IT0 = 0.5 + 0.012 D
        for grade, a, b in (("1", 0.8, 0.02), ("01", 0.3, 0.008), ("0", 0.5, 0.012)):
            assert IT[grade][column] == pytest.approx(a + b * d, rel=0.2, abs=0.3), (grade, d)
        # IT2 to IT4 lie between IT1 and IT5 in a geometric series
        ratio = (IT["5"][column] / IT["1"][column]) ** 0.25
        for n in (2, 3, 4):
            assert IT[str(n)][column] == pytest.approx(IT["1"][column] * ratio ** (n - 1),
                                                       rel=0.17, abs=0.8), (n, d)


def test_the_deviations_follow_their_formulas() -> None:
    """To about a micrometre from 3 mm on. The first step is irregular; it is checked value by value
    above. So is the letter c below 40 mm, by up to 14 %."""
    coarse, fine = means(STEPS), means(FINE)
    for letter, formula in {"d": lambda d: 16 * d**0.44, "e": lambda d: 11 * d**0.41,
                            "f": lambda d: 5.5 * d**0.41, "g": lambda d: 2.5 * d**0.34}.items():
        for value, d in list(zip(BELOW[letter], coarse, strict=True))[1:]:
            assert value == pytest.approx(formula(d), rel=0.05, abs=0.7), (letter, d)
    for value, d in zip(BELOW["c"], fine, strict=True):
        assert value == pytest.approx(52 * d**0.2 if d <= 40 else 95 + 0.8 * d,
                                      rel=0.15 if d <= 40 else 0.03), d
    for column, d in list(enumerate(coarse))[1:]:
        assert ABOVE["k"][column] == pytest.approx(0.6 * d ** (1 / 3), abs=0.5), d
        assert ABOVE["m"][column] == IT["7"][column] - IT["6"][column], d
        assert ABOVE["n"][column] == pytest.approx(5 * d**0.34, rel=0.05, abs=0.7), d
        assert 0 <= ABOVE["p"][column] - IT["7"][column] <= 5, d
    at = [next(i for i, s in enumerate(STEPS) if f <= s) for f in FINE]
    for value, d, column in list(zip(ABOVE["s"], fine, at, strict=True))[1:]:
        wanted = IT["8"][column] + 2 if d <= 50 else IT["7"][column] + 0.4 * d
        assert value == pytest.approx(wanted, abs=2.1), d
    for r, s, column in zip(ABOVE["r"], ABOVE["s"], at, strict=True):
        assert r == pytest.approx(math.sqrt(ABOVE["p"][column] * s), abs=1.2), column


@pytest.mark.parametrize("letter", ["k", "m", "n", "p", "r", "s"])
def test_hole_and_shaft_give_the_same_fit(letter: str) -> None:
    """H7 with k6 and K7 with h6 leave the same clearance: that is what the shift is for."""
    for size in (5, 12, 25, 40, 60, 100, 150, 210, 300, 380, 450):
        a, b = limits(size, "H7"), limits(size, f"{letter}6")
        c, d = limits(size, f"{letter.upper()}7"), limits(size, "h6")
        assert a.upper - b.lower == pytest.approx(c.upper - d.lower), size
        assert a.lower - b.upper == pytest.approx(c.lower - d.upper), size


def test_the_steps_end_where_the_standard_ends_them() -> None:
    assert limits(30, "h6").lower == pytest.approx(-0.013)     # over 18 up to and including 30
    assert limits(30.001, "h6").lower == pytest.approx(-0.016)
    assert limits(0.5, "h6").lower == pytest.approx(-0.006)
    for letter in LETTERS:
        for size in (1, 3, 77, 500):
            shaft = limits(size, f"{letter}7")
            assert shaft.upper - shaft.lower == pytest.approx(limits(size, "H7").upper)


def test_how_it_may_be_written() -> None:
    assert parse("Ø22H7") == parse("22 H7") == parse(" 22,0 H 7 ")
    assert parse("20 JS7").name == "JS7" and parse("20 js7").hole is False
    for text, why in (("8", "for example 8 g6"), ("g6", "for example"), ("8 g66", "no grade"),
                      ("8 x6", "not in the tables"), ("600 h6", "up to 500"), ("8 gg6", "not a tol"),
                      ("25 K9", "up to grade 8"), ("0 h6", "above 0")):
        with pytest.raises(IsoError, match=why):
            parse(text)


def test_through_the_api_and_the_command_line(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from motionproof.api.app import create_app
    from motionproof.cli.main import app as cli
    from tests.conftest import signed_in

    client = signed_in(TestClient(create_app(tmp_path)))
    got = client.get("/api/v1/tolerances/iso?size=8&code=g6").json()
    assert got == {"nominal": 8.0, "lower": -0.014, "upper": -0.005, "name": "g6", "hole": False}
    bad = client.get("/api/v1/tolerances/iso?size=8&code=q6")
    assert bad.status_code == 422 and "not in the tables" in bad.json()["error"]
    said = CliRunner().invoke(cli, ["tolerance", "iso", "20 H7", "20 p6"]).output
    assert "H7/p6: interference fit, clearance -35.0 to -1.0 um" in said
    assert "clearance fit" in CliRunner().invoke(cli, ["tolerance", "iso", "8H8", "8 f7"]).output

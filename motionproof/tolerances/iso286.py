"""Limits of size from an ISO tolerance class: ``8 g6`` is 8 mm, -0.005 / -0.014 mm.

ISO 286-1 gives a class two parts. The number is the grade: how wide the zone is (``IT6``). The
letter is the fundamental deviation: how far the zone lies from the nominal size, for holes in
capitals, for shafts in small letters. Both depend on the nominal size by steps. The tables below
hold the steps up to 500 mm, the grades 01 to 16, and the letters that shafts and bores of machines
use: C to H, JS, K to S.

For the tight holes K to N up to grade 8 and P to S up to grade 7 the standard shifts the zone by
the difference of two grades, ``delta = IT(n) - IT(n - 1)``, so that ``H7/p6`` and ``P7/h6`` give
the same fit.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass

# nominal sizes "over ... up to and including", mm
STEPS = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)
FINE = (3, 6, 10, 18, 30, 40, 50, 65, 80, 100, 120, 140, 160, 180, 200, 225, 250, 280, 315, 355,
        400, 450, 500)
GRADES = ("01", *(str(g) for g in range(17)))

# standard tolerances in micrometres, one row per grade, one column per step
IT: dict[str, tuple[float, ...]] = {
    "01": (0.3, 0.4, 0.4, 0.5, 0.6, 0.6, 0.8, 1, 1.2, 2, 2.5, 3, 4),
    "0": (0.5, 0.6, 0.6, 0.8, 1, 1, 1.2, 1.5, 2, 3, 4, 5, 6),
    "1": (0.8, 1, 1, 1.2, 1.5, 1.5, 2, 2.5, 3.5, 4.5, 6, 7, 8),
    "2": (1.2, 1.5, 1.5, 2, 2.5, 2.5, 3, 4, 5, 7, 8, 9, 10),
    "3": (2, 2.5, 2.5, 3, 4, 4, 5, 6, 8, 10, 12, 13, 15),
    "4": (3, 4, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20),
    "5": (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    "6": (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    "7": (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63),
    "8": (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    "9": (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155),
    "10": (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    "11": (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
    "12": (100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630),
    "13": (140, 180, 220, 270, 330, 390, 460, 540, 630, 720, 810, 890, 970),
    "14": (250, 300, 360, 430, 520, 620, 740, 870, 1000, 1150, 1300, 1400, 1550),
    "15": (400, 480, 580, 700, 840, 1000, 1200, 1400, 1600, 1850, 2100, 2300, 2500),
    "16": (600, 750, 900, 1100, 1300, 1600, 1900, 2200, 2500, 2900, 3200, 3600, 4000),
}

# how far a shaft lies below the nominal size (upper deviation, sign left out), micrometres
BELOW: dict[str, tuple[float, ...]] = {
    "d": (20, 30, 40, 50, 65, 80, 100, 120, 145, 170, 190, 210, 230),
    "e": (14, 20, 25, 32, 40, 50, 60, 72, 85, 100, 110, 125, 135),
    "f": (6, 10, 13, 16, 20, 25, 30, 36, 43, 50, 56, 62, 68),
    "g": (2, 4, 5, 6, 7, 9, 10, 12, 14, 15, 17, 18, 20),
    "h": (0,) * 13,
    "c": (60, 70, 80, 95, 110, 120, 130, 140, 150, 170, 180, 200, 210, 230, 240, 260, 280, 300,
          330, 360, 400, 440, 480),
}
# how far a shaft lies above it (lower deviation), micrometres
ABOVE: dict[str, tuple[float, ...]] = {
    "k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5),  # grades 4 to 7; 0 for the others
    "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40),
    "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68),
    "r": (10, 15, 19, 23, 28, 34, 34, 41, 43, 51, 54, 63, 65, 68, 77, 80, 84, 94, 98, 108, 114,
          126, 132),
    "s": (14, 19, 23, 28, 35, 43, 43, 53, 59, 71, 79, 92, 100, 108, 122, 130, 140, 158, 170, 190,
          208, 232, 252),
}
LETTERS = tuple(sorted((*BELOW, "js", *ABOVE)))


class IsoError(ValueError):
    pass


@dataclass(frozen=True)
class Limits:
    nominal: float  # mm
    lower: float    # deviation, mm
    upper: float    # deviation, mm
    letter: str
    grade: str
    hole: bool

    @property
    def name(self) -> str:
        return f"{self.letter}{self.grade}"


def _at(row: tuple[float, ...], size: float) -> float:
    return row[bisect_left(FINE if len(row) == len(FINE) else STEPS, size)]


def limits(size: float, tolerance_class: str) -> Limits:
    """The limits of a nominal size (mm) in a class such as ``g6`` or ``H7``."""
    m = re.fullmatch(r"\s*(js|JS|[A-Za-z])\s*(?:IT)?\s*(01|\d{1,2})\s*", tolerance_class)
    if not m:
        raise IsoError(f"{tolerance_class!r} is not a tolerance class; write a letter and a grade, "
                       "for example g6 for a shaft or H7 for a hole")
    given, grade = m.groups()
    hole, letter = given[0].isupper(), given.lower()
    if grade not in GRADES:
        raise IsoError(f"there is no grade {grade}; they go from 01 to 16 here")
    if letter not in LETTERS:
        raise IsoError(f"the letter {given} is not in the tables; there are "
                       + ", ".join(x.upper() if hole else x for x in LETTERS))
    if not 0 < size <= STEPS[-1]:
        raise IsoError(f"the tables hold nominal sizes above 0 up to {STEPS[-1]} mm")
    width, n = _at(IT[grade], size), int(grade)
    if letter == "js":
        low, high = -width / 2, width / 2
    elif letter in BELOW:
        off = _at(BELOW[letter], size)
        low, high = (off, off + width) if hole else (-off - width, -off)
    elif not hole:
        off = _at(ABOVE[letter], size)
        if letter == "k" and not 4 <= n <= 7:
            off = 0.0
        low, high = off, off + width
    else:
        high = _tight_hole(letter, grade, n, size)
        low = high - width
    return Limits(float(size), low / 1000, high / 1000, given if hole else letter, grade, hole)


def _tight_hole(letter: str, grade: str, n: int, size: float) -> float:
    """Upper deviation of the holes K to S, micrometres."""
    off = _at(ABOVE[letter], size)
    shifted = n <= (8 if letter in "kmn" else 7)
    if letter == "k" and not shifted and size > 3:
        raise IsoError("K is defined up to grade 8 for sizes above 3 mm")
    if letter == "n" and not shifted and size > 3:
        return 0.0
    if letter == "m" and grade == "6" and 250 < size <= 315:
        return -9.0  # the one exception that the standard makes
    if not shifted or size <= 3 or n < 3:
        return -off
    return -off + _at(IT[grade], size) - _at(IT[str(n - 1)], size)


def parse(text: str) -> Limits:
    """``8 g6``, ``Ø22H7`` or ``30 js 6``."""
    m = re.fullmatch(r"\s*[Øø⌀]?\s*(\d+(?:[.,]\d+)?)\s*(.*)", text)
    if not m or not m.group(2):
        raise IsoError(f"{text!r}: write the nominal size and the class, for example 8 g6")
    return limits(float(m.group(1).replace(",", ".")), m.group(2))

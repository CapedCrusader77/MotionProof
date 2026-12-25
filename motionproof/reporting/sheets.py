"""A small typesetter for A4 sheets: text that wraps, tables, limits drawn as on a drawing.

Coordinates are millimetres from the top left corner of the sheet. Matplotlib only puts the ink
on the page. Where everything goes is decided here from measured widths, so no text can run off
the sheet.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

W, H = 210.0, 297.0
LEFT, RIGHT = 20.0, 194.0  # the wider margin on the left is for filing
TOP, BOTTOM = 18.0, 259.0  # the title block stands below BOTTOM

INK, GREY, LINE, PALE = "#16191d", "#4a525b", "#a5adb5", "#dadee2"
BLUE, RED, OCHRE = "#1f5aa6", "#d1421a", "#7d5600"  # conforms, does not, attention
PT = 25.4 / 72  # millimetres in a point
FONTS = Path(__file__).parent / "fonts"
FAMILY = ["Sofia Sans", "DejaVu Sans"]  # the second one for signs that the first one lacks

Align = Literal["left", "center", "right"]


@lru_cache(maxsize=1)
def _files() -> dict[bool, tuple[str, str]]:
    """The font files by weight, known to matplotlib from here on."""
    from matplotlib import font_manager, get_data_path

    regular, bold = (str(FONTS / f"SofiaSans-{s}.ttf") for s in ("Regular", "Bold"))
    for f in (regular, bold):
        font_manager.fontManager.addfont(f)
    spare = Path(get_data_path()) / "fonts" / "ttf"
    return {False: (regular, str(spare / "DejaVuSans.ttf")),
            True: (bold, str(spare / "DejaVuSans-Bold.ttf"))}


@lru_cache(maxsize=50_000)
def width(text: str, size: float, bold: bool = False) -> float:
    """Width of one line in millimetres."""
    from matplotlib import font_manager
    from matplotlib.ft2font import LoadFlags

    if not text:
        return 0.0
    font = font_manager.get_font(_files()[bold])
    font.set_size(100, 72)
    font.set_text(text, 0.0, flags=LoadFlags.NO_HINTING)
    return float(font.get_width_height()[0]) / 64 / 100 * size * PT


def wrap(text: str, size: float, room: float, bold: bool = False) -> list[str]:
    """Break at spaces; a word longer than the line is broken after a sign, or anywhere."""
    lines: list[str] = []
    line = ""
    for word in (w for w in text.split(" ") if w):
        trial = f"{line} {word}" if line else word
        if width(trial, size, bold) <= room:
            line = trial
            continue
        if line:
            lines.append(line)
        while width(word, size, bold) > room and len(word) > 1:
            fits = max((n for n in range(1, len(word)) if width(word[:n], size, bold) <= room),
                       default=1)
            sign = max(word.rfind(c, 0, fits) for c in "_-/.,") + 1
            n = sign if sign > fits // 2 else fits
            lines.append(word[:n])
            word = word[n:]
        line = word
    return [*lines, line] if line or not lines else lines


def balanced(text: str, size: float, room: float, bold: bool = True) -> list[str]:
    """Break a heading into lines of about the same length, no more of them than needed."""
    lines = wrap(text, size, room, bold)
    while len(lines) > 1:
        room -= 2
        trial = wrap(text, size, room, bold)
        if len(trial) > len(lines) or any(width(x, size, bold) > room for x in trial):
            break
        lines = trial
    return lines


def ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    """Round values between ``lo`` and ``hi``, about ``count`` of them."""
    span = hi - lo
    if span <= 0 or not math.isfinite(span):
        return [lo]
    power = 10.0 ** math.floor(math.log10(span / max(1, count)))

    def between(step: float) -> range:
        return range(math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9) + 1)
    step = min((m * power for m in (0.5, 1, 2, 2.5, 5, 10)),
               key=lambda x: (len(between(x)) < 2, abs(len(between(x)) - count)))
    return [k * step for k in between(step)]


def bins(values: Sequence[float], count: int, limit: float | None = None,
         above: bool = True) -> list[tuple[float, float, int, bool]]:
    """(from, to, how many, beyond the limit) for bars of equal width. They are laid out from the
    limit, so that no bar stands half on one side and half on the other."""
    lo, hi = min(values), max(values)
    wide = ((hi - lo) or abs(hi) or 1.0) / count
    origin = lo if limit is None else limit
    index = [math.floor((v - origin) / wide) for v in values]
    if limit is None:
        index = [min(k, count - 1) for k in index]
    elif above:  # a value on the limit meets it
        index = [-1 if v == limit else k for v, k in zip(values, index, strict=True)]
    many = Counter(index)
    return [(origin + k * wide, origin + (k + 1) * wide, many[k],
             limit is not None and (k >= 0 if above else k < 0))
            for k in range(min(index), max(index) + 1)]


Mark = Callable[["Sheets", float, float, float, float], None]  # x, top, width, height of the cell


@dataclass(frozen=True)
class T:
    """The text of a table cell, if it is more than a plain string."""

    text: str
    sub: str = ""  # a second line, small and grey
    bold: bool = False
    colour: str = INK


@dataclass(frozen=True)
class Col:
    title: str
    width: float  # millimetres
    align: Align = "left"


class Sheets:
    def __init__(self) -> None:
        self.pages: list[Any] = []
        self.y = TOP
        self.mid = TOP  # the middle of the first line of the table row being drawn
        _files()
        self.new()

    # ---- ink ---------------------------------------------------------------------------

    def new(self) -> None:
        from matplotlib.figure import Figure

        self.pages.append(Figure(figsize=(W / 25.4, H / 25.4)))
        self.y = TOP

    def text(self, x: float, y: float, text: str, size: float = 9.0, *, bold: bool = False,
             colour: str = INK, align: Align = "left", page: Any = None) -> None:
        """One line with its baseline at ``y``."""
        if text:
            (page or self.pages[-1]).text(
                x / W, 1 - y / H, text, fontsize=size, color=colour, ha=align, va="baseline",
                family=FAMILY, weight="bold" if bold else "normal", parse_math=False)

    def line(self, x0: float, y0: float, x1: float, y1: float, colour: str = PALE,
             weight: float = 0.2, page: Any = None, behind: bool = False) -> None:
        """A straight line, ``weight`` in millimetres."""
        from matplotlib.lines import Line2D

        (page or self.pages[-1]).add_artist(Line2D(
            [x0 / W, x1 / W], [1 - y0 / H, 1 - y1 / H], color=colour, linewidth=weight / PT,
            solid_capstyle="butt", zorder=0.5 if behind else 2))

    def box(self, x: float, y: float, w: float, h: float, colour: str) -> None:
        from matplotlib.patches import Rectangle

        self.pages[-1].add_artist(Rectangle((x / W, 1 - (y + h) / H), w / W, h / H,
                                            facecolor=colour, edgecolor="none"))

    def strokes(self, segments: Sequence[Any], colour: str = INK, weight: float = 0.1) -> None:
        """Many short lines at once, each ``((x0, y0), (x1, y1))`` in millimetres."""
        from matplotlib.collections import LineCollection

        self.pages[-1].add_artist(LineCollection(
            [[(x / W, 1 - y / H) for x, y in s] for s in segments], colors=colour,
            linewidths=weight / PT, capstyle="round", zorder=1.5))

    def dot(self, x: float, y: float, colour: str = BLUE, size: float = 2.0,
            hollow: bool = False) -> None:
        """A round mark, ``size`` millimetres across."""
        from matplotlib.lines import Line2D

        self.pages[-1].add_artist(Line2D(
            [x / W], [1 - y / H], marker="o", linestyle="none", markersize=size / PT,
            markerfacecolor="white" if hollow else colour, markeredgecolor=colour,
            markeredgewidth=0.35 / PT if hollow else 0))

    # ---- text that flows ---------------------------------------------------------------

    def need(self, height: float) -> bool:
        """Start a new sheet if less than ``height`` is left on this one."""
        if self.y + height > BOTTOM and self.y > TOP:
            self.new()
            return True
        return False

    def lines(self, text: str, size: float, room: float, *, x: float = LEFT, bold: bool = False,
              colour: str = INK, leading: float = 1.36, even: bool = False) -> None:
        for line in (balanced if even else wrap)(text, size, room, bold):
            step = size * PT * leading
            self.need(step)
            self.y += step
            self.text(x, self.y - 0.28 * size * PT, line, size, bold=bold, colour=colour)

    def title(self, text: str) -> None:
        self.lines(text, 22, RIGHT - LEFT, bold=True, leading=1.16, even=True)
        self.y += 2.5

    def heading(self, text: str, keep: float = 28.0) -> None:
        """A heading that stays together with at least ``keep`` of what follows."""
        head = 5.3 * len(balanced(text, 12.5, 150))
        if not self.need(9 + head + keep) and self.y > TOP:
            self.y += 9
        self.lines(text, 12.5, 150, bold=True, leading=1.2, even=True)
        self.y += 1.6

    def paragraph(self, text: str, size: float = 9.5, colour: str = INK,
                  room: float = 146.0) -> None:
        self.lines(text, size, room, colour=colour)
        self.y += 1.6

    def items(self, texts: Sequence[str], room: float = 146.0) -> None:
        for text in texts:
            rows = wrap(text, 9.5, room - 4)
            self.need(min(len(rows), 2) * 9.5 * PT * 1.36)
            self.text(LEFT, self.y + 9.5 * PT * 1.08, "–", 9.5, colour=GREY)
            self.lines(text, 9.5, room - 4, x=LEFT + 4)
            self.y += 1.0

    # ---- tables ------------------------------------------------------------------------

    def table(self, cols: Sequence[Col], rows: Sequence[Sequence[str | T | Mark]],
              size: float = 9.0, pad: float = 1.35, head: Sequence[Mark | None] = ()) -> None:
        """A ruled table. A cell is text or a function that draws into it; the head is repeated
        on every sheet. ``head`` may draw into the head too, a scale for the marks below it."""
        gap, step, small = 3.0, size * PT * 1.3, size - 1.5
        sub = small * PT * 1.3

        def header() -> None:
            tall = max(len(wrap(c.title, 8, c.width - gap)) for c in cols) * 8 * PT * 1.25
            x, base = LEFT, self.y + tall
            for i, c in enumerate(cols):
                for k, part in enumerate(reversed(wrap(c.title, 8, c.width - gap))):
                    self.text(x + (c.width - gap if c.align == "right" else 0),
                              base - 0.9 - k * 8 * PT * 1.25, part, 8, colour=GREY, align=c.align)
                if i < len(head) and (draw := head[i]):
                    draw(self, x, base - tall, c.width - gap, tall)
                x += c.width
            self.y = base + 0.7
            self.line(LEFT, self.y, LEFT + sum(c.width for c in cols), self.y, INK, 0.3)

        laid = []
        for row in rows:
            cells = [c if callable(c) or isinstance(c, T) else T(c) for c in row]
            broken = [None if callable(c) else
                      (wrap(c.text, size, col.width - gap, c.bold),
                       wrap(c.sub, small, col.width - gap) if c.sub else [])
                      for c, col in zip(cells, cols, strict=True)]
            laid.append((cells, broken, 2 * pad + max(
                (len(b[0]) * step + len(b[1]) * sub for b in broken if b), default=step)))
        for n, (cells, broken, tall) in enumerate(laid):
            # no row stands alone, neither under the head nor at the top of the next sheet
            pair = laid[n + 1][2] if n in (0, len(laid) - 2) and n + 1 < len(laid) else 0.0
            if self.need(tall + pair + (8 if n == 0 else 0)) or n == 0:
                header()
            self.mid = self.y + pad + step / 2
            x = LEFT
            for cell, col, b in zip(cells, cols, broken, strict=True):
                if b is None:
                    cell(self, x, self.y, col.width - gap, tall)  # type: ignore[operator]
                elif isinstance(cell, T):
                    at = x + (col.width - gap if col.align == "right" else 0)
                    base = self.y + pad + step - 0.3 * size * PT
                    for part in b[0]:
                        self.text(at, base, part, size, bold=cell.bold, colour=cell.colour,
                                  align=col.align)
                        base += step
                    for part in b[1]:
                        self.text(at, base - (step - sub), part, small, colour=GREY,
                                  align=col.align)
                        base += sub
                x += col.width
            self.y += tall
            self.line(LEFT, self.y, LEFT + sum(c.width for c in cols), self.y)
        self.y += 1.5

    def pairs(self, rows: Sequence[tuple[str, str]], first: float = 42.0) -> None:
        """Names and values side by side."""
        for name, value in rows:
            tall = len(wrap(value, 9.5, 146 - first)) * 9.5 * PT * 1.36
            self.need(tall)
            self.text(LEFT, self.y + 9.5 * PT * 1.08, name, 9.5, colour=GREY)
            self.lines(value, 9.5, 146 - first, x=LEFT + first)
            self.y += 1.0

    # ---- marks -------------------------------------------------------------------------

    def limit(self, x: float, top: float, base: float, above: bool) -> None:
        """A limit as on a drawing: a line, hatched on the side that is not allowed."""
        side, reach, step = (1.0 if above else -1.0), 2.2, 1.5
        y = base
        while y - reach >= top - 1e-9:
            self.line(x, y, x + side * reach, y - reach, INK, 0.13)
            y -= step
        self.line(x, top, x, base, INK, 0.4)

    def histogram(self, x: float, y: float, w: float, h: float, values: Sequence[float],
                  limit: float, above: bool, unit: str, bars: int = 30) -> None:
        """Counts of ``values`` with the limit; what lies beyond it is red."""
        lo, hi = min(values), max(values)
        span = (hi - lo) or abs(hi) or 1.0
        near = lo - 2.2 * span <= limit <= hi + 2.2 * span
        drawn = bins(values, bars, limit if near else None, above)
        counts = [c for _, _, c, _ in drawn]
        a, b = drawn[0][0], drawn[-1][1]
        if near:
            a, b = min(a, limit), max(b, limit)
        room = 0.04 * (b - a)
        a, b = a - room, b + room
        size = 7.5
        rows = [t for t in ticks(0, max(counts), 3 if h < 45 else 4) if t == int(t)]
        left = x + max(width(f"{t:,.0f}", size) for t in rows) + 1.8
        base, top = y + h - 4.8, y + 5.5
        sx = (x + w - left) / (b - a)
        sy = (base - top) / (max(counts) * 1.04)
        for t in rows:
            self.line(left, base - t * sy, x + w, base - t * sy, PALE, 0.15, behind=True)
            self.text(left - 1.8, base - t * sy + 0.9, f"{t:,.0f}", size, colour=GREY,
                      align="right")
        for start, end, c, beyond in drawn:
            if c:
                self.box(left + (start - a) * sx, base - c * sy,
                         max(0.2, (end - start) * sx - 0.25), c * sy, RED if beyond else BLUE)
        self.line(left, base, x + w, base, LINE, 0.25)
        marks = ticks(a, b, max(3, int((x + w - left) / 20)))
        decimals = max(0, -math.floor(math.log10(marks[1] - marks[0]) + 1e-9)) if len(
            marks) > 1 else 2
        if len(marks) > 1 and abs(round(marks[1] - marks[0], decimals) - (marks[1] - marks[0])
                                  ) > 1e-9 * abs(marks[1]):
            decimals += 1
        for t in marks:
            at, label = left + (t - a) * sx, f"{t + 0.0:.{decimals}f}".replace("-", "−")
            self.line(at, base, at, base + 0.9, LINE, 0.25)
            if at + width(label, size) / 2 < x + w - width(unit, size) - 1.5:
                self.text(at, base + 4.0, label, size, colour=GREY, align="center")
        self.text(x + w, base + 4.0, unit, size, colour=GREY, align="right")
        if not near:
            self.text(x + w, y + 3.2, f"limit {limit:.6g} {unit}, far "
                      f"{'above' if limit > hi else 'below'}", size, colour=GREY, align="right")
        if near:
            at = left + (limit - a) * sx
            self.limit(at, top - 1.5, base, above)
            label = f"{limit:.6g} {unit}".strip()
            half = width(label, 8, True) / 2
            self.text(min(max(at, left + half), x + w - half), top - 2.6, label, 8, bold=True,
                      align="center")

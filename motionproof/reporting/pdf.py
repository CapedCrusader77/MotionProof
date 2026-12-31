"""The engineering report as a set of A4 sheets: the finding first, then what it rests on.

Everything comes from the report that ``report.build`` puts together and from the stored runs.
Nothing is computed anew here except the counts in the histograms.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from motionproof.core.display import (
    SMALLER,
    metric_label,
    metric_unit,
    metric_value,
    number,
    plain_name,
    sentence,
    unit_text,
)
from motionproof.reporting.drawing import View
from motionproof.reporting.sheets import (
    BLUE,
    GREY,
    INK,
    LEFT,
    LINE,
    OCHRE,
    PALE,
    RED,
    RIGHT,
    Col,
    H,
    Mark,
    Sheets,
    T,
    width,
)

NB = "\u00a0"  # a space at which no line is broken
OPERATORS = {"<=": "≤", ">=": "≥"}
DISTRIBUTIONS = {"truncated_normal": "normal, cut", "normal": "normal",
                 "uniform": "uniform", "lognormal": "log-normal", "discrete": "discrete values",
                 "empirical": "drawn from measurements"}
TASKS = {"point_to_point": "Move from one pose to another",
         "reversal": "Approach the same position from both sides",
         "static_hold": "Hold a pose under load", "repeat_cycles": "Repeat the same move",
         "workspace_sweep": "Visit several poses",
         "frequency_response": "Follow a sine at several frequencies"}
FIELDS = {"payload_mass": ("payload", "kg"), "pre_settle": ("wait at the start", "s"),
          "duration": ("duration", "s"), "move_time": ("time for a move", "s"),
          "settle": ("time to settle", "s"), "cycles": ("cycles", ""),
          "excursion": ("excursion", "joint"), "amplitude": ("amplitude", "joint")}
SAMPLING = {"monte_carlo": "Monte Carlo", "latin_hypercube": "Latin hypercube",
            "sobol": "Sobol sequence", "boundary": "Each tolerance at its limits",
            "corners": "Corners of the tolerance space"}
_ONE = threading.Lock()  # matplotlib keeps settings for the whole process


def share(p: float | None) -> str:
    return "–" if p is None else f"{100 * p:.1f}{NB}%"


def between(interval: Sequence[float] | None) -> str:
    return "" if not interval else f"{100 * interval[0]:.1f} to {100 * interval[1]:.1f}{NB}%"


def limit_text(metric: str, op: str, limit: float) -> str:
    return minus(f"{OPERATORS[op]}{NB}{metric_value(metric, limit).replace(' ', NB)}")


def minus(text: str) -> str:
    """Hyphens before figures as minus signs."""
    return re.sub(r"(?<![\w-])-(?=[\d.])", "−", text)


def written_out(text: str) -> str:
    """Numbers without powers of ten: ``1e+07`` is ``10,000,000``."""
    return re.sub(r"\d+(?:\.\d+)?e[+-]?\d+", lambda m: f"{Decimal(m[0]):,f}", text)


def limits(lower: float, upper: float) -> str:
    """Limits as a drawing states them: ``±0.015``, ``+0.021 / 0``."""
    if lower == -upper:
        return written_out(f"±{upper:g}") if upper else "0"
    return " / ".join("0" if v == 0 else minus(written_out(f"{v:+g}")) for v in (upper, lower))


def readable(metric: str, values: Iterable[float]) -> tuple[float, str]:
    """(multiplier, unit) for a set of values: a smaller unit when all of them are tiny."""
    factor, unit = metric_unit(metric)
    top = max((abs(v * factor) for v in values if math.isfinite(v)), default=0.0)
    if unit in SMALLER and 0 < top < 0.1:
        return factor * 1e3, SMALLER[unit]
    return factor, unit


def listed(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def finding(rep: dict[str, Any]) -> str:
    """The result in one sentence."""
    s = rep["summary"]
    n, k = s["scenarios"]["valid"], s["scenarios"]["passed"]
    if not n:
        return "No run gave a valid result"
    if not rep["constraints"]:
        return f"{n:,} simulated assemblies, no requirement set"
    if s["all_constraints"].get("pass_fraction") is None:
        return f"{k:,} of {n:,} assemblies at the limits meet every requirement"
    if k == n:
        return f"All {n:,} simulated assemblies meet every requirement"
    if k == 0:
        return f"None of the {n:,} simulated assemblies meets every requirement"
    return f"{share(k / n)} of the assemblies meet every requirement"


def _lead(rep: dict[str, Any]) -> str:
    s = rep["summary"]
    sc, a = s["scenarios"], s["all_constraints"]
    n, k = sc["valid"], sc["passed"]
    if a.get("pass_fraction") is None and n:
        text = (f"{n:,} assemblies at the limits of the tolerances were simulated. They show "
                "whether the limits can break the design, not how often that happens.")
    else:
        text = f"{n:,} assemblies were drawn from the tolerances and simulated."
        if rep["constraints"] and 0 < k < n:
            text += f" {k:,} meet every requirement, {n - k:,} do not."
    if interval := a.get("interval"):
        text += (f" With 95{NB}% confidence the share for this model and these tolerances lies "
                 f"between {100 * interval[0]:.1f} and {share(interval[1])}.")
    elif a.get("note") and a.get("pass_fraction") is not None and rep["constraints"]:
        text += f" {sentence(a['note'].replace('_', ' ').replace('>=', 'at least'))}."
    if sc["invalid"]:
        text += f" {sc['invalid']:,} runs gave no valid result and are not counted."
    if sc["out_of_spec"]:
        text += (f" In {sc['out_of_spec']:,} of them at least one dimension lies outside its "
                 "limits.")
    return text


# ------------------------------------------------------------------------------------ marks


def scale(at: float, interval: Sequence[float] | None, colour: str = BLUE,
          reference: float | None = None, lo: float = 0.0, hi: float = 1.0,
          hollow: bool = False) -> Mark:
    """A dot with its interval on a scale from ``lo`` to ``hi``."""
    def draw(s: Sheets, x: float, top: float, w: float, h: float) -> None:
        def pos(v: float) -> float:
            return x + 1.5 + (w - 3) * (min(hi, max(lo, v)) - lo) / (hi - lo)
        for v in (lo, (lo + hi) / 2, hi):
            s.line(pos(v), top, pos(v), top + h, PALE, 0.15)
        if reference is not None:
            s.line(pos(reference), top, pos(reference), top + h, INK, 0.3)
        y = s.mid
        if interval:
            s.line(pos(interval[0]), y, pos(interval[1]), y, colour, 0.5)
        s.dot(pos(at), y, colour, 2.1, hollow)
    return draw


def scale_head(lo: str, middle: str, hi: str) -> Mark:
    def draw(s: Sheets, x: float, top: float, w: float, h: float) -> None:
        for at, text in ((x + 1.5, lo), (x + w / 2, middle), (x + w - 1.5, hi)):
            s.text(at, top + h - 0.9, text, 8, colour=GREY, align="center")
    return draw


def within(lo: float, hi: float, nominal: float, value: float) -> Mark:
    """Where a dimension lies in its band: the band, the nominal value, the dot."""
    def draw(s: Sheets, x: float, top: float, w: float, h: float) -> None:
        y = s.mid

        def pos(v: float) -> float:
            return x + 1.5 + (w - 3) * (v - lo) / ((hi - lo) or 1.0)
        s.line(pos(lo), y, pos(hi), y, LINE, 0.25)
        for v in (lo, hi):
            s.line(pos(v), y - 1.3, pos(v), y + 1.3, INK, 0.3)
        s.line(pos(nominal), y - 0.9, pos(nominal), y + 0.9, LINE, 0.25)
        s.dot(pos(value), y, BLUE, 2.1)
    return draw


def basis(confidence: str) -> Mark:
    """How well a value is known: the same four marks as on the screens."""
    def draw(s: Sheets, x: float, top: float, w: float, h: float) -> None:
        y = s.mid
        if confidence == "specified":
            s.box(x + 0.2, y - 0.9, 1.8, 1.8, INK)
        elif confidence == "measured":
            s.dot(x + 1.1, y, INK, 2.0)
        else:
            s.dot(x + 1.1, y, INK, 1.8, hollow=True)
            if confidence == "estimated":
                s.box(x + 1.1, y - 0.75, 0.75, 1.5, INK)
        s.text(x + 3.6, y + 0.95, confidence, 8.5)
    return draw


# --------------------------------------------------------------------------------- sections


def _requirements(s: Sheets, rep: dict[str, Any], values: dict[str, list[float]]) -> None:
    summary = rep["summary"]
    cons = sorted(summary["constraints"].items(), key=lambda c: -c[1]["failed"])
    if not cons:
        return
    counted = all(c.get("pass_fraction") is not None for _, c in cons)
    rows: list[Sequence[str | T | Mark]] = []
    for name, c in cons:
        m = summary["metrics"].get(c["metric"], {})
        worst = m.get("max" if c["op"] == "<=" else "min")
        met = c["passed"] / c["n"] if c["n"] else None
        rows.append([
            T(sentence(plain_name(name)), "" if plain_name(name) == metric_label(c["metric"])
              else metric_label(c["metric"])),
            limit_text(c["metric"], c["op"], c["limit"]),
            scale(met or 0.0, c.get("interval"), RED if c["failed"] else BLUE) if counted else "",
            T(share(met) if counted else f"{c['passed']:,} of {c['n']:,}",
              between(c.get("interval")), bold=True),
            T(f"{c['failed']:,}", colour=RED if c["failed"] else INK),
            minus(metric_value(c["metric"], worst).replace(" ", NB))])
    s.table([Col("Requirement", 50), Col("Must be", 24), Col("", 37), Col("Meet it", 26, "right"),
             Col("Do not", 14, "right"), Col("Worst", 23, "right")], rows,
            head=[None, None, scale_head("0", "50", f"100{NB}%")] if counted else [])

    drawn = [(name, c, values[c["metric"]]) for name, c in cons if values.get(c["metric"])]
    if not drawn:
        return

    def picture(entry: tuple[str, dict[str, Any], list[float]], x: float, y: float, w: float,
                h: float) -> None:
        _, c, v = entry
        factor, unit = readable(c["metric"], [*v, c["limit"]])
        s.histogram(x, y, w, h, [a * factor for a in v], c["limit"] * factor, c["op"] == "<=",
                    unit or "", bars=40 if w > 100 else 22)

    name, c, _ = drawn[0]
    s.heading(f"{c['failed']:,} assemblies miss {plain_name(name)}" if c["failed"]
              else f"{sentence(metric_label(c['metric']))} of every assembly", keep=58)
    s.paragraph(f"Number of assemblies by {metric_label(c['metric'])}. The hatched side of the "
                f"limit is not allowed.", 8.5, GREY)
    picture(drawn[0], LEFT, s.y, RIGHT - LEFT, 54)
    s.y += 56
    rest = drawn[1:]
    for start in range(0, len(rest), 3):
        s.need(46)
        s.y += 3
        for i, entry in enumerate(rest[start:start + 3]):
            w = (RIGHT - LEFT - 12) / 3
            x = LEFT + i * (w + 6)
            label = sentence(plain_name(entry[0]))
            while width(label, 9, True) > w and len(label) > 4:
                label = label[:-2].rstrip() + "…"
            s.text(x, s.y + 3.2, label, 9, bold=True)
            picture(entry, x, s.y + 4.5, w, 37)
        s.y += 43


def _outlook(s: Sheets, o: dict[str, Any]) -> None:
    """What could go on a data sheet, and what to expect of a small batch."""
    b = o["batch"]
    low, high = b["failures"]
    some = f"{low}" if low == high else f"{low} to {high}"
    s.heading(f"Of {b['size']} machines that are built, {some} will miss a requirement", keep=48)
    more = (f"Build {b['to_build']:,} to have {b['good']} good ones. " if b["to_build"] else "")
    s.paragraph(f"With 95{NB}% confidence, for machines that are independent of each other. {more}"
                "The table gives the value that a share of all machines will keep, also with "
                f"95{NB}% confidence and without assuming a distribution.", 8.5, GREY)

    def cell(r: dict[str, Any], i: int) -> T:
        v = r["values"][i]
        if v is None:
            few = o["assemblies"] < o["needed"][i]
            return T(f"takes {o['needed'][i]:,} assemblies" if few else "nothing", colour=GREY)
        kept = v <= r["limit"] if r["op"] == "<=" else v >= r["limit"]
        return T(limit_text(r["metric"], r["op"], v), colour=INK if kept else RED)
    s.table([Col("Could be promised", 54), Col("Required", 27, "right"),
             *(Col(f"{100 * p:g}{NB}% of all", 31, "right") for p in o["shares"])],
            [[T(sentence(plain_name(r["name"])), "" if plain_name(r["name"]) == metric_label(
                r["metric"]) else metric_label(r["metric"])),
              limit_text(r["metric"], r["op"], r["limit"]),
              *(cell(r, i) for i in range(len(o["shares"])))] for r in o["promises"]], size=8.5)


def _sensitivity(s: Sheets, sens: dict[str, Any]) -> None:
    rows = sens["rank_correlation"]["rows"][:12]
    if not rows:
        return
    label = metric_label(sens["metric"])
    clear = [plain_name(r["parameter"]) for r in rows if r["interval"][0] * r["interval"][1] > 0]
    s.heading(f"{sentence(listed(clear[:2]))} move{'s' if len(clear[:2]) == 1 else ''} the "
              f"{label} most" if clear else f"No single input moves the {label}", keep=60)
    s.paragraph("Rank correlation of every input with the result over the simulated assemblies, "
                f"with 95{NB}% intervals. A hollow mark may be no effect at all. This shows what "
                "goes along with the result in this sample; it does not prove a cause.", 8.5, GREY)
    top = max(0.2, max(max(abs(r["interval"][0]), abs(r["interval"][1])) for r in rows))
    reach = next(v for v in (0.2, 0.4, 0.6, 0.8, 1.0) if v >= min(1.0, top) - 1e-9)
    out: list[Sequence[str | T | Mark]] = []
    for r in rows:
        sure = r["interval"][0] * r["interval"][1] > 0
        out.append([sentence(plain_name(r["parameter"])),
                    scale(r["rho"], r["interval"], BLUE if sure else LINE, lo=-reach, hi=reach,
                          hollow=not sure),
                    f"{r['rho']:+.2f}".replace("-", "−"),
                    f"{r['interval'][0]:+.2f} to {r['interval'][1]:+.2f}".replace("-", "−"),
                    ("raises it" if r["rho"] > 0 else "lowers it") if sure else
                    T("may do nothing", colour=GREY)])
    s.table([Col("Input", 54), Col("", 52), Col("Correlation", 18, "right"),
             Col("95 % interval", 26, "right"), Col("A larger value", 24)], out, size=8.5,
            pad=1.0, head=[None, scale_head(f"−{reach:g}", "0", f"{reach:g}")])
    both = sens.get("symmetric", {}).get("rows", [])
    if both:
        s.paragraph("Understated here, because the size of their deviation counts whichever its "
                    "sign: " + listed([f"{plain_name(r['parameter'])} ({r['rho_size']:+.2f})"
                                       for r in both[:8]]) + ".", 8.5, GREY)


def _budget(s: Sheets, b: dict[str, Any]) -> None:
    rows = sorted(b.get("mechanisms", []), key=lambda r: -(r["pass_fraction"] or 0))
    if not rows or b.get("pass_fraction") is None:
        return
    best, now = rows[0], b["pass_fraction"]
    helps = best["p_value"] < 0.05 and best["pass_fraction"] > now
    s.heading(f"Without {best['title'].lower()}, {share(best['pass_fraction'])} would pass "
              f"instead of {share(now)}" if helps else
              "No single mechanism decides how many assemblies pass", keep=45)
    s.paragraph(f"{b['scenarios']:,} assemblies were simulated again with one mechanism at a time "
                "taken out, and each was compared with itself. The upright line is the share with "
                "every mechanism in place.", 8.5, GREY)
    s.table([Col("Taken out", 38), Col("", 40), Col("Would pass", 26, "right"),
             Col("Changed side", 30), Col("What helps", 40)],
            [[r["title"], scale(r["pass_fraction"], r["interval"], reference=now),
              T(share(r["pass_fraction"]), between(r["interval"]), bold=r is best and helps),
              f"{r['fixed']} now pass" + (f", {r['broken']} now fail" if r["broken"] else "")
              if r["fixed"] or r["broken"] else T("none", colour=GREY),
              T(sentence(r["cure"]), colour=GREY)] for r in rows], size=8.5,
            head=[None, scale_head("0", "50", f"100{NB}%")])


def _gates(s: Sheets, g: dict[str, Any], units: dict[str, str]) -> None:
    gates, matches = g.get("gates") or [], g.get("matches") or []
    if not (gates or matches) or g.get("pass_fraction") is None:
        return
    how = " and ".join((["these inspection limits"] if gates else [])
                       + (["matched parts"] if matches else []))
    s.heading(f"With {how} {share(g['pass_fraction'])} of the assemblies pass", keep=30)
    s.paragraph(f"Checked with {g['scenarios']:,} fresh assemblies made only of parts that were "
                f"{'accepted' if gates else 'sorted'} ({between(g['interval'])} with 95{NB}% "
                "confidence).", 8.5, GREY)
    if matches:
        s.table([Col("Sorted by", 62), Col("mated with", 62), Col("Classes", 16, "right"),
                 Col("Order", 34)],
                [[*(sentence(plain_name(t)) for t in m["tolerances"]),
                  str(m["classes"]), "large with small" if m["opposed"] else "large with large"]
                 for m in matches], size=8.5)
    if not gates:
        return

    def edge(gate: dict[str, Any], side: str) -> str:
        v = gate[side]
        return "no limit" if v is None else f"{number(v)} {units.get(gate['tolerance'], '')}"

    def gauge(gate: dict[str, Any]) -> str:
        u = gate.get("uncertainty")
        return f"{number(u)} {units.get(gate['tolerance'], '')}" if u else "exact"
    s.table([Col("Dimension", 74), Col("Accept from", 34, "right"), Col("to", 34, "right"),
             Col("Gauge, U (k = 2)", 32, "right")],
            [[sentence(plain_name(x["tolerance"])), edge(x, "low"), edge(x, "high"), gauge(x)]
             for x in gates], size=8.5)


def _worst(s: Sheets, w: dict[str, Any], units: dict[str, str]) -> None:
    label = metric_label(w["metric"])
    s.heading(f"Worst case found: {label} {metric_value(w['metric'], w['confirmed_value'])}",
              keep=45)
    s.paragraph(
        f"The nominal design gives {metric_value(w['metric'], w['nominal_value'])}. Searched with "
        f"{w['algorithm'].replace('_', ' ')} over {w['evaluations']:,} runs. A fresh run of the "
        f"same assembly {'gave the same value' if w['confirmation_matches'] else 'did NOT agree'}"
        f"; it {'breaks' if w['is_failure'] else 'does not break'} a requirement. It is the worst "
        "one found with this effort, which does not prove that there is no worse one.", 8.5, GREY)
    off = []
    for name, (lo, hi) in w.get("bounds", {}).items():
        value, nominal = w["configuration"].get(name), w["nominal"].get(name)
        if value is None or nominal is None or hi <= lo:
            continue
        off.append((abs(value - nominal) / max(hi - nominal, nominal - lo, 1e-300), name, lo, hi,
                    nominal, value))
    if off:
        s.table([Col("Furthest from nominal", 62), Col("In its band", 46),
                 Col("Value", 30, "right"), Col("Allowed", 36, "right")],
                [[sentence(plain_name(name)), within(lo, hi, nominal, value),
                  minus(f"{number(value)} {units.get(name, '')}".strip()),
                  minus(f"{number(lo)} to {number(hi)}")]
                 for _, name, lo, hi, nominal, value in sorted(off, reverse=True)[:8]],
                size=8.5, pad=1.0)


def _choices(s: Sheets, analyses: dict[str, Any]) -> None:
    """Tolerance sets, tolerances by cost, and choices of parts that were compared."""
    cmp = analyses.get("comparison")
    if cmp and cmp.get("variants"):
        variants = sorted(cmp["variants"].items(), key=lambda v: -(v[1]["pass_fraction"] or 0))
        s.heading("Tolerance sets compared", keep=35)
        s.paragraph(f"{cmp['samples']:,} assemblies for each set, with the same random numbers.",
                    8.5, GREY)
        s.table([Col("Set", 40), Col("", 40), Col("Pass", 27, "right"),
                 Col("Tolerances compared with now", 67)],
                [[sentence(plain_name(name)), scale(v["pass_fraction"] or 0, v["pass_interval"]),
                  T(share(v["pass_fraction"]), between(v["pass_interval"]), bold=True),
                  "; ".join(f"{plain_name(k)} × {x:g}" for k, x in v["scales"].items())
                  or T("unchanged", colour=GREY)] for name, v in variants], size=8.5,
                head=[None, scale_head("0", "50", f"100{NB}%")])
    parts = analyses.get("procurement")
    if parts and parts.get("options"):
        ran = [o for o in parts["options"] if o.get("pass_rate") is not None]
        s.heading("Parts compared", keep=35)
        s.paragraph(parts["decision"], 8.5, GREY)
        s.table([Col("Parts", 60), Col("", 40), Col("Pass", 27, "right"),
                 Col("Cost", 22, "right"), Col("Verdict", 25)],
                [[T(", ".join(o["parts"].values()), bold=o["parts"] == parts["recommended"]),
                  scale(o["pass_rate"], o["interval"]),
                  T(share(o["pass_rate"]), between(o["interval"]), bold=True), f"{o['cost']:g}",
                  sentence(o["verdict"].lower())]
                 for o in sorted(ran, key=lambda o: (-o["pass_rate"], o["cost"]))[:12]], size=8.5,
                head=[None, scale_head("0", "50", f"100{NB}%")])
        s.paragraph(f"Cost in {parts['currency']}"
                    + ("; the prices are made up for the example." if parts["costs_are_synthetic"]
                       else "."), 8.5, GREY)
    alloc = analyses.get("allocation")
    if alloc:
        best = next((c for c in alloc["candidates"] if c["id"] == alloc["recommended"]), None)
        goal, tried = share(alloc["target_pass_fraction"]), len(alloc["candidates"])
        s.heading(f"Cheapest tolerances with which {goal} pass" if best else
                  f"None of the {tried} tolerance sets tried lets {goal} pass", keep=20)
        names = listed([plain_name(t) for t in alloc["tolerances"]])
        s.paragraph(f"{tried} sets with wider or tighter {names} were tried."
                    + (" The one with the lowest cost index that reaches the share: " + "; ".join(
                        f"{plain_name(k)} × {x:.2g}" for k, x in best["scales"].items()) + "."
                       if best else ""), 8.5, GREY)


def _distribution(d: dict[str, Any]) -> str:
    if d["type"] == "empirical":
        return f"{len(d['samples'])} measured values"
    return DISTRIBUTIONS.get(d["type"], plain_name(d["type"]))


def _machine(s: Sheets, views: Sequence[View], linear: set[str]) -> None:
    """The machine from the side and from above, on one scale, with its joints."""
    if not views:
        return
    wide = max(v.high[0] - v.low[0] for v in views)
    tall = [float(v.high[1] - v.low[1]) for v in views]
    room, gap = RIGHT - LEFT - 8, 13.0
    k = min(room / wide, 92.0 / sum(tall))  # millimetres on the sheet for one of the machine
    s.heading("The machine", keep=k * sum(tall) + 2 * gap + 8)
    left = LEFT + 4 + (0.0 if k * wide > 0.7 * room else 0.12 * room)
    x0 = min(v.low[0] for v in views)
    for v, h in zip(views, tall, strict=True):
        s.text(LEFT, s.y + 5.5, v.name, 8, colour=GREY)
        top = s.y + 9.0

        def on(p: Any, top: float = top, v: View = v) -> tuple[float, float]:
            return left + k * (float(p[0]) - x0), top + k * (float(v.high[1]) - float(p[1]))
        s.strokes([[on(a), on(b)] for a, b in v.creases], GREY, 0.1)
        s.strokes([[on(a), on(b)] for a, b in v.contours], INK, 0.2)
        for j in v.joints:
            x, y = on(j["at"])
            if j["along"] is None:  # the axis points at the eye: a centre mark
                for dx, dy in ((3.4, 0.0), (0.0, 3.4)):
                    s.line(x - dx, y - dy, x + dx, y + dy, BLUE, 0.2)
                s.dot(x, y, BLUE, 1.5, hollow=True)
            else:
                _axis(s, x, y, 7.0 * j["along"][0], -7.0 * j["along"][1])
        if v.tool is not None:
            x, y = on(v.tool)
            s.dot(x, y, RED, 1.5)
        s.y = top + k * h + gap - 9.0
    # a length to compare with, and what the marks mean
    nice = next(n for n in (1000, 500, 200, 100, 50, 20, 10, 5, 2, 1) if k * n <= 0.3 * room)
    y = s.y + 3.0
    s.line(LEFT, y, LEFT + k * nice, y, INK, 0.3)
    for x in (LEFT, LEFT + k * nice):
        s.line(x, y - 1.2, x, y + 1.2, INK, 0.3)
    s.text(LEFT + k * nice + 2.5, y + 1.0, f"{nice} mm", 8.5)
    at = LEFT + max(48.0, k * nice + 20)
    s.dot(at, y, RED, 1.5)
    s.text(at + 2.5, y + 1.0, "point whose error is reported", 8.5)
    names = [plain_name(j["name"]) + (" (slides)" if j["name"] in linear else "")
             for j in views[0].joints]
    if names:
        _axis(s, at + 53.5, y, 5.0, 0.0)
        s.text(at + 61, y + 1.0, "joint axis" if len(names) == 1 else "joint axes", 8.5)
    s.y = y + 4.0
    which = f"Joints, from the base on: {', '.join(names)}. " if len(names) > 1 else ""
    s.paragraph(f"{which}Every joint is at its zero. Not a drawing to measure "
                "from.", 8.5, GREY)


def _axis(s: Sheets, x: float, y: float, dx: float, dy: float) -> None:
    """A centre line through (x, y), reaching (dx, dy) to both sides."""
    for a, b in ((-1, -0.45), (-0.33, -0.21), (-0.09, 0.45), (0.57, 0.69), (0.81, 1)):
        s.line(x + a * dx, y + a * dy, x + b * dx, y + b * dy, BLUE, 0.25)


def _tolerances(s: Sheets, rep: dict[str, Any]) -> None:
    tols = rep["tolerances"]
    if not tols:
        return
    known = Counter(t["confidence"] for t in tols)
    weak = known.get("assumed", 0)
    s.heading(f"{len(tols)} dimensions went in, "
              + ("all of them assumed" if weak == len(tols) else f"{weak} of them assumed"
                 if weak else "none of them assumed"), keep=50)
    cut = any(t["distribution"]["type"] == "truncated_normal" for t in tols)
    s.paragraph("Specified values come from a drawing, measured ones from an inspection. An "
                "assumed value is a placeholder, and the result is no better than it."
                + (" “Normal, cut” leaves out what would lie beyond the ends of the distribution."
                   if cut else ""), 8.5, GREY)
    s.table([Col("Dimension", 55), Col("Nominal", 18, "right"), Col("Limits", 29, "right"),
             Col("Unit", 15), Col("Distribution", 23), Col("Std. dev.", 14, "right"),
             Col("Known from", 20)],
            [[sentence(plain_name(t["id"])), minus(number(t["nominal"], 6)),
              limits(t["lower"], t["upper"]), unit_text(t["unit"]) or "–",
              _distribution(t["distribution"]),
              number(t["distribution"]["std"], 3) if "std" in t["distribution"] else "",
              basis(t["confidence"])] for t in tols], size=8.5, pad=0.85)


def _operation(s: Sheets, rep: dict[str, Any], linear: set[str]) -> None:
    task = rep["task"]
    s.heading("Operation", keep=30)
    joint = task.get("joint")

    def pose(p: dict[str, float]) -> str:
        return ", ".join(f"{plain_name(j)} " + (f"{number(1e3 * v)} mm" if j in linear else
                                                f"{number(math.degrees(v))}°")
                         for j, v in p.items())
    rows = [("Task", TASKS.get(task["type"], sentence(plain_name(task["type"])))
             + (f", {plain_name(joint)}" if joint else ""))]
    for key in ("start", "target", "pose", "a", "b"):
        if task.get(key):
            rows.append(({"a": "Between", "b": "and"}.get(key, sentence(key)), pose(task[key])))
    if task.get("poses"):
        rows.append(("Poses", "; ".join(pose(p) for p in task["poses"])))
    if task.get("frequencies"):
        rows.append(("Frequencies", ", ".join(number(f) for f in task["frequencies"]) + " Hz"))
    said = []
    for key, (word, unit) in FIELDS.items():
        if task.get(key) is not None:
            value, u = task[key], unit
            if unit == "joint":
                value, u = (1e3 * value, "mm") if joint in linear else (value, "rad")
            said.append(f"{word} {number(value)}{NB}{u}".strip())
    rows.append(("Settings", ", ".join(said)))
    for name, d in rep["operating"].items():
        unit = {"payload_mass": "kg", "temperature_change": "K"}.get(name, "")
        span = (f", {number(d['low'])} to {number(d['high'])}{NB}{unit}".rstrip()
                if "low" in d and "high" in d else "")
        rows.append((f"{sentence(plain_name(name))}, varied", _distribution(d) + span))
    s.pairs(rows)


def _drives(s: Sheets, rep: dict[str, Any]) -> None:
    for d in rep["drives"]:
        s.heading(f"Drive: {plain_name(d['joint'])}", keep=38)
        known = d["motor_confidence"] or ""
        s.pairs([("Motor", d["motor"] + (f" ({known})" if known not in d["motor"] else "")),
                 ("Gearbox", f"{_units(d['gearbox'])} ({d['gearbox_confidence']})"),
                 ("Control", sentence(_units(d["control"]))), ("Friction", _units(d["friction"])),
                 ("End stops", _units(d["end_stops"])), ("Electrical", _units(d["electrical"]))])


def _units(text: str) -> str:
    return written_out(text).replace("N*m", "N·m").replace("^2", "²").replace("^3", "³")


def _all_results(s: Sheets, rep: dict[str, Any]) -> None:
    rows: list[Sequence[str | T | Mark]] = []
    for key, m in rep["summary"]["metrics"].items():
        factor, unit = readable(key, m.values())

        def show(v: float, factor: float = factor) -> str:
            v *= factor
            return "< 0.0001" if 0 < abs(v) < 1e-4 else minus(
                f"{v:,.0f}" if abs(v) >= 1e4 else f"{float(f'{v:.4g}') + 0.0:.6g}")
        rows.append([sentence(metric_label(key)), *(show(m[q]) for q in (
            "min", "p05", "p50", "p95", "max")), unit or T("–", colour=GREY)])
    if rows:
        s.heading("Every result", keep=50)
        s.paragraph(f"Over all valid runs. Nine assemblies in ten lie between the values under "
                    f"5{NB}% and 95{NB}%.", 8.5, GREY)
        s.table([Col("Result", 64), Col("Lowest", 19, "right"), Col(f"5{NB}%", 19, "right"),
                 Col("Middle", 19, "right"), Col(f"95{NB}%", 19, "right"),
                 Col("Highest", 19, "right"), Col("Unit", 15)], rows, size=8.5, pad=0.85)


# ------------------------------------------------------------------------------ the sheet set


def compose(rep: dict[str, Any], manifest: dict[str, Any], results: Iterable[dict[str, Any]],
            machine: Sequence[View] = ()) -> Sheets:
    """Lay the whole report out; ``machine`` is what ``drawing.views`` gives for its model."""
    results = [r for r in results if r["valid"]]
    metrics = {c["metric"] for c in rep["constraints"]}
    values = {m: [v for r in results if math.isfinite(v := r["metrics"].get(m, math.nan))]
              for m in metrics}
    units = {t["id"]: unit_text(t["unit"]) for t in rep["tolerances"]}
    linear = {j for j, d in manifest["model"]["spec"].get("drives", {}).items()
              if d["gearbox"].get("travel_per_rev")}
    s = Sheets()
    s.title(finding(rep))
    s.paragraph(_lead(rep), 10.5)
    if rep["synthetic_notice"]:
        s.lines("This is a synthetic reference design. Nothing here was measured on hardware.",
                10.5, 146, bold=True, colour=OCHRE)
        s.y += 1.6
    s.y += 4
    _requirements(s, rep, values)
    if rep.get("outlook"):
        _outlook(s, rep["outlook"])
    if rep["sensitivity"]:
        _sensitivity(s, rep["sensitivity"])
    a = rep["analyses"]
    if a.get("budget"):
        _budget(s, a["budget"])
    if a.get("gates"):
        _gates(s, a["gates"], units)
    if a.get("worst_case"):
        _worst(s, a["worst_case"], units)
    _choices(s, a)
    _machine(s, machine, linear)
    _tolerances(s, rep)
    _operation(s, rep, linear)
    _drives(s, rep)
    _all_results(s, rep)
    if rep["assumptions"]:
        s.heading("Assumptions of the model", keep=22)
        s.items([_units(x) for x in rep["assumptions"]])
    s.heading("What these results do not say", keep=22)
    s.items([x.replace("90 %", f"90{NB}%") for x in rep["limitations"]])
    s.heading("To run it again", keep=30)
    sampling = rep["sampling"]
    s.pairs([("Command", rep["reproduce"]),
             ("Sampling", f"{SAMPLING.get(sampling['method'], sampling['method'])}, "
                          f"{sampling['scenarios']:,} assemblies, seed {sampling['seed']}"
                          + (f", {sampling['replicates']} replicates"
                             if sampling["replicates"] > 1 else "")),
             ("Model", f"fingerprint {rep['model']['fingerprint']}, "
                       f"{plain_name(rep['model']['fidelity'])}"),
             ("Software", ", ".join(f"{k} {v}" for k, v in rep["versions"].items()))])
    _title_blocks(s, rep)
    return s


def _title_blocks(s: Sheets, rep: dict[str, Any]) -> None:
    """The block at the foot of every sheet, as on a drawing."""
    top, tall = 266.0, 9.5
    made = datetime.fromisoformat(rep["generated"])
    status = "Simulated, not measured" + (". Synthetic design" if rep["synthetic_notice"] else "")
    grid = [[("Title", rep["experiment"]["name"], 100.0), ("Kind of document", status, 74.0)],
            [("Model", rep["model"]["name"], 82.0),
             ("Experiment", rep["experiment"]["id"], 22.0),
             ("Issued", f"{made.day} {made:%B %Y}", 32.0),
             ("Made with", f"MotionProof {rep['versions'].get('motionproof', '')}", 24.0),
             ("Sheet", "", 14.0)]]
    for i, page in enumerate(s.pages, start=1):
        for k, row in enumerate(grid):
            y, x = top + k * tall, LEFT
            s.line(LEFT, y, RIGHT, y, INK, 0.35 if k == 0 else 0.15, page=page)
            for j, (label, value, w) in enumerate(row):
                if j:
                    s.line(x, y, x, y + tall, INK, 0.15, page=page)
                inset = 0.0 if j == 0 else 2.0
                value = f"{i} of {len(s.pages)}" if label == "Sheet" else value
                size = 9.0
                while width(value, size) > w - inset - 1.5 and size > 6.5:
                    size -= 0.5
                while width(value, size) > w - inset - 1.5 and len(value) > 4:
                    value = value[:-2].rstrip() + "…"
                s.text(x + inset, y + 3.3, label, 6.5, colour=GREY, page=page)
                s.text(x + inset, y + 7.6, value, size, page=page)
                x += w
        s.line(LEFT, top + 2 * tall, RIGHT, top + 2 * tall, INK, 0.35, page=page)
    assert top + 2 * tall < H - 8


def preview(rep: dict[str, Any], manifest: dict[str, Any], results: Iterable[dict[str, Any]],
            directory: Path, dpi: int = 120, machine: Callable[[], Sequence[View]] = tuple
            ) -> tuple[str, int]:
    """The sheets as pictures, to look at before the file is saved: (key, how many).

    They are kept in ``directory/<key>`` and made anew when the report says something else."""
    said = {k: v for k, v in rep.items() if k != "generated"} | {"day": rep["generated"][:10]}
    key = hashlib.sha256(json.dumps(said, sort_keys=True, default=str).encode()).hexdigest()[:16]
    out = directory / key
    with _ONE:
        if not out.is_dir():
            directory.mkdir(parents=True, exist_ok=True)
            making = Path(tempfile.mkdtemp(prefix="making-", dir=directory))
            for i, page in enumerate(compose(rep, manifest, results, machine()).pages,
                                       start=1):
                page.savefig(making / f"{i}.png", dpi=dpi)
            for old in directory.iterdir():
                if old != making:
                    shutil.rmtree(old, ignore_errors=True)
            making.rename(out)
    return key, len(list(out.glob("*.png")))


def write(rep: dict[str, Any], manifest: dict[str, Any], results: Iterable[dict[str, Any]],
          path: str | Path, machine: Sequence[View] = ()) -> Path:
    """Write the report to ``path``."""
    from matplotlib import rc_context
    from matplotlib.backends.backend_pdf import PdfPages

    out = Path(path)
    with _ONE:
        s = compose(rep, manifest, results, machine)
        about = {"Title": f"{rep['experiment']['name']}: {finding(rep)}", "Creator": "MotionProof",
                 "Subject": "Simulation report, not a measurement"}
        # text stays text: it can be searched and copied
        with rc_context({"pdf.fonttype": 42}), PdfPages(out, metadata=about) as pdf:
            for page in s.pages:
                pdf.savefig(page)
    return out

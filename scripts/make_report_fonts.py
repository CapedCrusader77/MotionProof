"""Make the two font files of the PDF report from the variable font of the web app.

Needs `brotli` beside the project's own packages (only to read the woff2 file):

    npm --prefix frontend ci
    uv run --with brotli python scripts/make_report_fonts.py

Sofia Sans is under the SIL Open Font License, which stays beside the files. Two things are
changed: figures all have the same width, so that columns of numbers line up, and the signs for
"at most" and "at least", which the typeface lacks, are put together from its own < > and minus.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frontend/node_modules/@fontsource-variable/sofia-sans"
OUT = ROOT / "motionproof/reporting/fonts"
FAMILY = "Sofia Sans"


def make(style: str, axis: float, weight: int) -> None:
    font = TTFont(SOURCE / "files/sofia-sans-latin-wght-normal.woff2")
    font = instancer.instantiateVariableFont(font, {"wght": axis})
    font.flavor = None
    names = font["name"]
    for i in (1, 2, 3, 4, 6, 16, 17, 21, 22, 25):
        names.removeNames(nameID=i)
    for i, text in ((1, FAMILY if style == "Regular" else f"{FAMILY} {style}"), (2, "Regular"),
                    (3, f"MotionProof report;SofiaSans-{style}"), (4, f"{FAMILY} {style}"),
                    (6, f"SofiaSans-{style}"), (16, FAMILY), (17, style)):
        names.setName(text, i, 3, 1, 0x409)
    font["OS/2"].usWeightClass = weight

    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()

    def bounds(name: str) -> tuple[float, float, float, float]:
        pen = BoundsPen(glyphs)
        glyphs[name].draw(pen)
        return pen.bounds

    unicode_tables = [t for t in font["cmap"].tables if t.isUnicode()]
    minus = cmap[0x2212]
    mx0, my0, mx1, _ = bounds(minus)
    for code, base, name in ((0x2264, "<", "lessequal"), (0x2265, ">", "greaterequal")):
        source = cmap[ord(base)]
        x0, y0, x1, _ = bounds(source)
        pen = TTGlyphPen(None)
        for part, matrix in ((source, (1, 0, 0, 0.86, 0, 70 + 0.14 * y0)),
                             (minus, ((x1 - x0) / (mx1 - mx0), 0, 0, 1,
                                      x0 - mx0 * (x1 - x0) / (mx1 - mx0), y0 - 40 - my0))):
            record = DecomposingRecordingPen(glyphs)
            glyphs[part].draw(record)
            record.replay(TransformPen(pen, matrix))
        font["glyf"][name] = pen.glyph()
        font["hmtx"][name] = (glyphs[source].width, int(x0))
        if name not in font.getGlyphOrder():
            font.setGlyphOrder([*font.getGlyphOrder(), name])
        for table in unicode_tables:
            table.cmap[code] = name
    figures = {ord(d): f"{cmap[ord(d)]}.tf" for d in "0123456789"}  # .tf: all of one width
    for table in unicode_tables:
        table.cmap.update(figures)
    font["maxp"].numGlyphs = len(font.getGlyphOrder())
    OUT.mkdir(parents=True, exist_ok=True)
    font.save(OUT / f"SofiaSans-{style}.ttf")


if __name__ == "__main__":
    make("Regular", 400, 400)
    make("Bold", 620, 700)  # as heavy as the headings of the web app
    shutil.copyfile(SOURCE / "LICENSE", OUT / "OFL.txt")
    print("written to", OUT)

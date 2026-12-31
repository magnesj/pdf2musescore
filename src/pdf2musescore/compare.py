"""Compare bar numbers with those printed on the pages (pipeline step 7).

Scores print the bar number at the left of a system. If the difference between
that and our count changes, bars were lost or added in between.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from .flags import Flag


@dataclass
class _System:
    page: int
    bar: int  # the first bar, as counted in the score
    y: float


def check_bar_numbers(musicxml: Path, omr_dir: Path) -> list[Flag]:
    printed, widths = [], {}
    for file in sorted((omr_dir / "homr").glob("page-*.ocr.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        width = widths[int(file.name[5:8])] = data["size"][0]
        for text, x0, y0, _, y1 in sorted(data["words"], key=lambda w: w[2]):
            # 8 is mostly the mark under a tenor clef.
            if text.isdecimal() and x0 < 0.2 * width and text != "8" and 1 < int(text) < 1000:
                printed.append((int(file.name[5:8]), (y0 + y1) / 2, int(text)))
    return compare(_systems(etree.parse(str(musicxml)).getroot(), widths), increasing(printed))


def increasing(printed: list[tuple[int, float, int]]) -> list[tuple[int, float, int]]:
    """The longest run of rising numbers.

    Time signatures and other digits also stand at the left, but bar numbers only grow.
    """
    best: list[list] = []
    for i, item in enumerate(printed):
        before = max((best[j] for j in range(i) if printed[j][2] < item[2]), key=len, default=[])
        best.append([*before, item])
    return max(best, key=len, default=[])


def compare(systems: list, printed: list[tuple[int, float, int]]) -> list[Flag]:
    """printed are (page, height, number), in reading order."""
    offset, doubt, flags = 0, None, []
    for page, y, number in printed:
        on_page = [s for s in systems if s.page == page]
        # A number stands above its system or below it: try both neighbours.
        above = [s for s in on_page if s.y <= y][-1:]
        below = [s for s in on_page if s.y > y][:1]
        near = above + below
        if not near or any(number - s.bar == offset for s in near):
            doubt = None
            continue
        offsets = {number - s.bar: s.bar for s in near}
        if doubt and (agreed := [o for o in offsets if o in doubt]):
            new = min(agreed, key=lambda o: abs(o - offset))
            missing = new - offset
            what = f"{missing} bars may be missing" if missing > 0 else f"{-missing} bars may be extra"
            flags.append(Flag("All parts", doubt[new], f"{what} before here, going by the printed bar numbers"))
            offset, doubt = new, None
        else:
            doubt = offsets
    return flags


def _systems(root: etree._Element, widths: dict[int, int]) -> list[_System]:
    """Where each line of music starts, followed in the first singing part."""
    part = next(
        (p for p in root.findall("part") if int(p.findtext(".//staves") or 1) == 1), None
    )
    if part is None:
        return []
    found: list[_System] = []
    page, last_x = None, None
    for bar, measure in enumerate(part.findall("measure"), 1):
        mark = measure.find("print[@page-number]")
        if mark is not None:
            page, last_x = int(mark.get("page-number")), None
        places = [
            (float(at[1]), float(at[2]))
            for c in measure.iter(etree.Comment)
            if (at := re.search(r"imgpos: (-?\d+), (-?\d+)", c.text))
        ]
        if page is None or not places:
            continue
        x = min(x for x, _ in places)
        # homr's positions are rough: only a long way back is a new line.
        if last_x is None or x < last_x - 0.3 * widths.get(page, 0):
            found.append(_System(page, bar, sum(y for _, y in places) / len(places)))
        last_x = x
    return found

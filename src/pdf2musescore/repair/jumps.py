"""D.S., D.C., segno, coda and "fine", read from the text around the staves.

homr does not give them. The words are read by OCR; which bar they belong to follows from
where they stand on the page. MuseScore imports them from MusicXML as plain staff text, so
the built score is rewritten to hold real markers and jumps, which it plays.
"""

import json
import re
import zipfile
from pathlib import Path
from statistics import median

from lxml import etree

from .lyrics import _image_position, _rows

_JUMP = re.compile(r"\bD\.\s?([SC])\b\.?(?:\s*al\s*(Coda|Fine))?", re.IGNORECASE)
_TO_CODA = re.compile(r"\bTo\s+Coda\b", re.IGNORECASE)
_CODA = re.compile(r"^\W*Coda\b", re.IGNORECASE)
_FINE = re.compile(r"^\W*Fine\W*$")
# What the OCR makes of a segno sign. Only looked for when there is a "D.S.".
_SEGNO = {"S", "S.", "%", "%.", "§", "$", "𝄋"}

# How each mark is written: symbol or words, and the sound that names it.
_WRITTEN = {
    "segno": ("segno", "", {"segno": "segno"}),
    "coda": ("coda", "", {"coda": "codab"}),
    "tocoda": (None, "To Coda", {"tocoda": "coda"}),
    "fine": (None, "Fine", {"fine": "yes"}),
}
_AT_END = {"tocoda", "fine", "jump"}  # the others stand at the start of their bar

# The same marks in a MuseScore file.
_MARKERS = {
    "<sym>segno</sym>": ("segno", "segno", "repeat_left"),
    "<sym>coda</sym>": ("codab", "codab", "repeat_left"),
    "To Coda": ("coda", "coda", "repeat_right"),
    "Fine": ("fine", "fine", "repeat_right"),
}


def add_jumps(musicxml: Path, pages: list[Path]) -> list[str]:
    """Put the marks of the one-page files into the joined score. Returns warnings."""
    found, offset = [], 0
    for page in pages:
        root = etree.parse(str(page)).getroot()
        bars = max((len(part.findall("measure")) for part in root.findall("part")), default=0)
        text, heads = page.with_suffix(".ocr.json"), page.with_suffix(".heads.json")
        if text.is_file() and heads.is_file():
            data = json.loads(text.read_text(encoding="utf-8"))
            staves = json.loads(heads.read_text(encoding="utf-8"))
            marks = _page_marks(root, data["words"], staves)
            marks += _page_marks(root, data.get("above", []), staves)
            found += [(kind, offset + bar, words) for kind, bar, words in dict.fromkeys(marks)]
        offset += bars
    found, warnings = _playable(found)
    if not found:
        return warnings

    tree = etree.parse(str(musicxml))
    measures = tree.getroot().find("part").findall("measure")
    for kind, bar, words in found:
        measure = measures[bar]
        symbol, text, sound = _WRITTEN.get(kind, (None, words, {}))
        if kind == "jump":
            sound = {"dalsegno": "segno"} if "S" in words[:4] else {"dacapo": "yes"}
        direction = etree.Element("direction", placement="above")
        kinds = etree.SubElement(direction, "direction-type")
        element = etree.SubElement(kinds, symbol or "words")
        if not symbol:
            element.text = text
        etree.SubElement(direction, "sound", sound)
        notes = measure.findall("note")
        if kind in _AT_END or not notes:
            measure.append(direction)
        else:
            measure.insert(measure.index(notes[0]), direction)
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    listed = ", ".join(f"{words} in bar {bar + 1}" for _, bar, words in found)
    return [*warnings, f"Jumps were read from the page ({listed}): check that it plays right"]


def _playable(found: list) -> tuple[list, list[str]]:
    """Drop marks that lead nowhere, and say what is missing."""
    have = {kind for kind, _, _ in found}
    warnings, kept = [], []
    for kind, bar, words in found:
        if kind == "jump":
            needed = [("segno", "its segno")] if "D.S." in words else []
            if "Coda" in words:
                needed += [("tocoda", '"To Coda"'), ("coda", "the coda")]
            if "Fine" in words:
                needed += [("fine", '"Fine"')]
            missing = [name for key, name in needed if key not in have]
            if missing:
                warnings.append(
                    f"{words} is printed at bar {bar + 1} but {' and '.join(missing)} "
                    "was not found: add the jump in MuseScore"
                )
                continue
        kept.append((kind, bar, words))
    if not any(kind == "jump" for kind, _, _ in kept):
        return [], warnings  # a segno or "fine" means nothing without a jump to it
    return kept, warnings


def _page_marks(root, words: list, staves: list) -> list[tuple[str, int, str]]:
    """(kind, bar on this page, text) for every mark on the page."""
    systems = _systems(staves)
    bars = _bar_places(root, systems)
    found = []
    for row in _rows(words):
        y = median((w[2] + w[4]) / 2 for w in row)
        line = " ".join(w[0] for w in row)

        def x_of(start: int, row=row) -> float:
            """Left edge of the word holding the character at start."""
            end = -1
            for word in row:
                end += len(word[0]) + 1
                if start < end:
                    return word[1]
            return row[-1][1]

        marks = []
        jump = _JUMP.search(line)
        if jump:
            text = f"D.{jump[1].upper()}."
            if jump[2]:
                text += f" al {jump[2].title()}"
            marks.append(("jump", x_of(jump.start()), text))
        if to_coda := _TO_CODA.search(line):
            marks.append(("tocoda", x_of(to_coda.start()), "To Coda"))
        elif not jump:
            if _CODA.search(line):
                marks.append(("coda", row[0][1], "coda"))
            elif _FINE.search(line):
                marks.append(("fine", row[0][1], "Fine"))
        marks += [("segno", w[1], "segno") for w in row
                  if w[0] in _SEGNO and _above_a_staff(y, systems)]
        for kind, x, text in marks:
            bar = _bar_at(bars, systems, x, y, kind in _AT_END)
            if bar is not None:
                found.append((kind, bar, text))
    return found


def _systems(staves: list) -> list[list[tuple[float, float]]]:
    """(top, bottom) of the staves of each system. A piano's two staves end one."""
    systems: list = [[]]
    for staff in sorted(staves, key=lambda s: s["lines"][0]):
        systems[-1].append((staff["lines"][0], staff["lines"][-1]))
        if len(staff["lines"]) > 5:
            systems.append([])
    return [system for system in systems if system]


def _above_a_staff(y: float, systems: list) -> bool:
    """Clear of the staff below, so not a part's label beside it."""
    below = [(top, bottom) for system in systems for top, bottom in system if top > y]
    if not below:
        return False
    top, bottom = min(below)
    return 0.4 * (bottom - top) < top - y < 4 * (bottom - top)


def _bar_places(root, systems: list) -> dict[int, dict[int, float]]:
    """{system: {bar: where its first note stands}}, from homr's note positions."""
    places: dict = {}
    for part in root.findall("part"):
        if int(part.findtext(".//staves") or 1) == 1 and len(root.findall("part")) > 1:
            continue  # the piano plays in every bar
        for bar, measure in enumerate(part.findall("measure")):
            positions = [p for note in measure.findall("note") if (p := _image_position(note))]
            if not positions or not systems:
                continue
            y = median(p[1] for p in positions)
            system = min(range(len(systems)), key=lambda i: _distance(y, systems[i]))
            places.setdefault(system, {})[bar] = min(p[0] for p in positions)
    return places


def _distance(y: float, system: list) -> float:
    return max(system[0][0] - y, y - system[-1][1], 0)


def _bar_at(bars: dict, systems: list, x: float, y: float, at_end: bool) -> int | None:
    if not bars:
        return None
    system = min(bars, key=lambda i: _distance(y, systems[i]))
    starts = sorted(bars[system].items())
    # A mark ending a bar is printed after the bar's first note, and one starting
    # a bar before it: the nearest first note to its left or right.
    if at_end:
        return max((bar for bar, start in starts if start <= x), default=starts[0][0])
    following = [bar for bar, _ in starts[1:]] + [starts[-1][0] + 1]
    ends = [bars[system].get(bar, float("inf")) for bar in following]
    return next(bar for (bar, _), end in zip(starts, ends) if x < end)


def set_jumps(mscz: Path) -> int:
    """Turn the marks' staff texts into MuseScore markers and jumps. Returns how many."""
    with zipfile.ZipFile(mscz) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    name = next(info.filename for info, _ in entries if info.filename.endswith(".mscx"))
    root = etree.fromstring(next(data for info, data in entries if info.filename == name))
    changed = sum(_set_marks(measure) for measure in root.find("Score/Staff").findall("Measure"))
    if not changed:
        return 0
    written = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    with zipfile.ZipFile(mscz, "w", zipfile.ZIP_DEFLATED) as archive:
        for info, data in entries:
            archive.writestr(info, written if info.filename == name else data)
    return changed


def _set_marks(measure) -> int:
    changed = 0
    for text in measure.findall("voice/StaffText"):
        element = text.find("text")
        if element is None:
            continue
        inner = (element.text or "") + "".join(
            etree.tostring(child, encoding="unicode").strip() for child in element
        )
        inner = inner.strip()
        jump = _JUMP.fullmatch(inner)
        if inner in _MARKERS:
            label, kind, style = _MARKERS[inner]
            tag, values = "Marker", {"style": style, "label": label, "markerType": kind}
        elif jump:
            until = (jump[2] or "").lower()
            tag, values = "Jump", {
                "style": "repeat_right",
                "jumpTo": "segno" if jump[1].upper() == "S" else "start",
                "playUntil": {"coda": "coda", "fine": "fine"}.get(until, "end"),
                "continueAt": "codab" if until == "coda" else "",
            }
        else:
            continue
        mark = etree.Element(tag)
        for key, value in values.items():
            etree.SubElement(mark, key).text = value
        mark.insert(1, element)
        text.getparent().remove(text)
        measure.insert(measure.index(measure.find("voice")), mark)
        changed += 1
    return changed

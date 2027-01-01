"""Name the parts as the PDF does and set them up as such.

The labels left of the staves are read page by page. Parts without a label get
one from the staff layout.
"""

import copy
import json
import re
from pathlib import Path
from statistics import median

from lxml import etree

from .lyrics import _staff_at, _staff_lines

UNNAMED = {"", "Voice", "Piano"}
_VOICES = ("Solo", "Descant", "Soprano", "Alto", "Tenor", "Baritone", "Bass")
_LABELS = {
    "Descant": r"(?i:descant|diskant|desc)",
    "Soprano": r"(?i:soprano|sopran|sop)|S",
    "Alto": r"(?i:alto|alt)|A",
    "Tenor": r"(?i:tenor)|Ten|T",  # "ten" in lower case is a Norwegian syllable
    "Baritone": r"(?i:baritone|baryton|bariton)|Bar",
    "Bass": r"(?i:bass|bas)|B",
}
_SHORT = {"Solo": "Solo", "Descant": "D", "Soprano": "S", "Alto": "A", "Tenor": "T", "Baritone": "Bar", "Bass": "B"}


def read_labels(musicxml: Path, ocr: Path, heads: Path | None = None) -> int:
    """Set the part names of a one-page file from its labels. Returns how many.

    A label names the one staff nearest to it, judged by the staff lines homr
    found: the notes may sit high or low enough to be nearer the next label.
    """
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    data = json.loads(ocr.read_text(encoding="utf-8"))
    height = data["size"][1]
    found = json.loads(heads.read_text(encoding="utf-8")) if heads and heads.is_file() else []

    lines = []  # (part id, height of the staff, how far off a label may be, where music starts)
    for part in root.findall("part"):
        if int(part.findtext(".//staves") or 1) > 1:
            continue
        for staff, notes in _staff_lines(part, gap=0.05 * height):
            seen = _staff_at(found, staff.y_staff)
            y = median(seen["lines"]) if seen else staff.y_staff
            # A label stands level with its staff; a chord symbol stands above it.
            reach = seen["lines"][-1] - seen["lines"][0] if seen else 0.04 * height
            lines.append((part.get("id"), y, reach, min(note.x for note in notes)))
    lines += _first_system(root, found, lines)

    labels: dict[str, set[str]] = {}
    words = data["words"]
    for text, x0, y0, x1, y1 in words:
        y = (y0 + y1) / 2
        near = [(abs(y - at), part_id) for part_id, at, reach, left in lines
                if x1 < left and abs(y - at) < reach]
        voices = {"Solo"} if text.strip(" .:").lower() == "solo" else voices_in(text)
        if not near or not voices:
            continue
        number = _number(text, x1, y, y1 - y0, words)
        labels.setdefault(min(near)[1], set()).update(
            f"{voice} {number}" if number else voice for voice in voices
        )
    for part_id, names in labels.items():
        info = root.find(f"part-list/score-part[@id='{part_id}']")
        info.find("part-name").text = " ".join(
            sorted(names, key=lambda n: (_VOICES.index(n.split()[0]), n))
        )
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return len(labels)


def _first_system(root: etree._Element, found: list, lines: list) -> list:
    """The staves the labels stand beside, also when they hold only rests.

    A staff is placed by its notes, and a song often starts with an introduction
    where nobody sings. The singing staves above the first piano staff are then
    taken to be the singing parts in order, if there are as many of them.
    """
    staves = sorted(found, key=lambda s: s["lines"][0])
    piano = next((i for i, s in enumerate(staves) if len(s["lines"]) > 5), None)
    ids = [p.get("id") for p in root.findall("part") if int(p.findtext(".//staves") or 1) == 1]
    if not lines or piano != len(ids):
        return []
    left = min(line[3] for line in lines)
    # Labels of two voices stand above and below the middle of their staff.
    return [(part_id, median(s["lines"]), 1.5 * (s["lines"][-1] - s["lines"][0]), left)
            for part_id, s in zip(ids, staves)]


def _number(label: str, right: float, y: float, height: float, words: list) -> str:
    """The number in "S1" or in "Sopran 2", which tells two parts of a voice apart."""
    if found := re.fullmatch(r"\D+?([12])\.?", label):
        return found[1]
    for text, x0, y0, _, y1 in words:
        if text in ("1", "2") and 0 <= x0 - right < 2 * height and abs((y0 + y1) / 2 - y) < height / 2:
            return text
    return ""


def voices_in(label: str) -> set[str]:
    """The voices a word such as "Sopran", "S." or "S/A" names."""
    found = set()
    for token in re.split(r"[\s./,&+\-]+", label):
        token = re.sub(r"(?<=\D)[12]$", "", token)
        found |= {voice for voice, pattern in _LABELS.items() if re.fullmatch(pattern, token)}
    return found


def _units(name: str) -> list[str]:
    """The voices in a part name: "Soprano 1 Alto" holds "Soprano 1" and "Alto"."""
    return re.findall(r"\S+(?: [12]\b)?", name)


def split_brace(musicxml: Path) -> bool:
    """Give each staff of a lone braced pair its own part.

    A hymn printed on two braced staves looks like piano music to homr. Only for
    a score with nothing else in it: beside singers, two staves are the piano.
    """
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    parts = root.findall("part")
    if len(parts) != 1 or int(parts[0].findtext(".//staves") or 1) != 2:
        return False
    info = root.find("part-list/score-part")
    other_info = copy.deepcopy(info)
    info.getparent().append(other_info)
    other_info.set("id", "P2brace")
    other = etree.SubElement(root, "part", id="P2brace")
    for measure in parts[0].findall("measure"):
        other.append(_one_staff(measure, "2"))
        measure.getparent().replace(measure, _one_staff(measure, "1"))
    for entry in (info, other_info):
        entry.find("part-name").text = "Voice"
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return True


def _one_staff(measure: etree._Element, staff: str) -> etree._Element:
    """A copy of a two-staff measure with what belongs to one staff."""
    result = etree.Element("measure", measure.attrib)
    position = start = written = 0
    for element in measure:
        duration = int(element.findtext("duration") or 0) if isinstance(element.tag, str) else 0
        if element.tag == "backup":
            position -= duration
            continue
        if element.tag == "forward":
            position += duration
            continue
        onset = position
        if element.tag == "note":
            if element.find("chord") is not None:
                onset = start
            else:
                start, position = position, position + duration
        if element.tag in ("note", "direction") and (element.findtext("staff") or "1") != staff:
            continue
        element = copy.deepcopy(element)
        if element.tag == "attributes":
            for child in element.findall("staves"):
                element.remove(child)
            for clef in element.findall("clef"):
                if clef.attrib.pop("number", "1") != staff:
                    element.remove(clef)
        for child in element.findall("staff"):
            element.remove(child)
        if element.tag == "note" and element.find("chord") is None:
            if onset != written:
                move = etree.SubElement(result, "backup" if onset < written else "forward")
                etree.SubElement(move, "duration").text = str(abs(onset - written))
            written = onset + duration
        result.append(element)
    return result


def finish_parts(musicxml: Path) -> None:
    """Name what is still unnamed, fix the tenor clef and pick the instruments."""
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    pairs = [
        (root.find(f"part-list/score-part[@id='{part.get('id')}']"), part)
        for part in root.findall("part")
    ]
    singers = [(info, part) for info, part in pairs if int(part.findtext(".//staves") or 1) == 1]
    defaults = _default_names([part for _, part in singers])
    names = [info.findtext("part-name") or "" for info, _ in singers]
    names = [default if name in UNNAMED else name for name, default in zip(names, defaults)]
    # On shared staves one of the two labels may not have been read.
    if any(" " in name for name in names):
        names = [
            default if set(name.split()) < set(default.split()) else name
            for name, default in zip(names, defaults)
        ]
    voices = [v for name in names for v in _units(name) if v.split()[0] in _VOICES]
    # Two parts claiming one voice means a label was put on the wrong part.
    if len(voices) != len(set(voices)) and not defaults[0].startswith("Voice"):
        names = defaults
    for (info, part), name in zip(singers, names):
        if name.split()[0] == "Tenor" and len(_units(name)) == 1:
            _lower_tenor(part)
        short = " ".join(_SHORT.get(w, w) for w in name.split())
        _set_up(info, name, short, _sound(name))
    for info, part in pairs:
        if int(part.findtext(".//staves") or 1) > 1:
            _set_up(info, "Piano", "Pno.", "keyboard.piano")
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)


def _default_names(parts: list) -> list[str]:
    clefs = "".join(part.findtext(".//clef/sign") or "G" for part in parts)
    known = {
        "G": ["Soprano"],
        "GF": ["Soprano Alto", "Tenor Bass"],
        "GG": ["Soprano", "Alto"],
        "GGF": ["Soprano", "Alto", "Bass"],
        "GGG": ["Soprano", "Alto", "Tenor"],
        "GGFF": ["Soprano", "Alto", "Tenor", "Bass"],
        "GGGF": ["Soprano", "Alto", "Tenor", "Bass"],
    }
    return known.get(clefs, [f"Voice {i}" for i in range(1, len(parts) + 1)])


def _lower_tenor(part: etree._Element) -> None:
    """A tenor in treble clef sounds an octave lower than written."""
    clefs = part.findall(".//clef")
    if any(c.findtext("sign") != "G" or c.find("clef-octave-change") is not None for c in clefs):
        return
    octaves = part.findall(".//pitch/octave")
    steps = part.findall(".//pitch/step")
    heights = [7 * int(o.text) + "CDEFGAB".index(s.text) for o, s in zip(octaves, steps)]
    if not heights or median(heights) <= 7 * 4 + 2:  # E4: it sounds as written
        return
    for clef in clefs:
        etree.SubElement(clef, "clef-octave-change").text = "-1"
    for octave in octaves:
        octave.text = str(int(octave.text) - 1)


def _sound(name: str) -> str:
    voice = name.split()[0].lower() if name else ""
    voice = {"descant": "soprano", "baritone": "baritone"}.get(voice, voice)
    return f"voice.{voice}" if voice in ("soprano", "alto", "tenor", "baritone", "bass") else "voice.vocals"


def _set_up(info: etree._Element, name: str, short: str, sound: str) -> None:
    for child in list(info):
        if child.tag in ("part-name", "part-abbreviation", "score-instrument", "midi-device"):
            info.remove(child)
    part_name = etree.Element("part-name")
    part_name.text = name
    abbreviation = etree.Element("part-abbreviation")
    abbreviation.text = short
    instrument = etree.Element("score-instrument", id=f"{info.get('id')}-I1")
    etree.SubElement(instrument, "instrument-name").text = name
    etree.SubElement(instrument, "instrument-sound").text = sound
    info.insert(0, part_name)
    info.insert(1, abbreviation)
    info.insert(2, instrument)
    midi = info.find("midi-instrument")
    if midi is not None:
        midi.set("id", instrument.get("id"))

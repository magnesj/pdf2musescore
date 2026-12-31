"""Name the parts as the PDF does and set them up as such (milestone M4).

The labels left of the staves are read page by page. Parts without a label get
one from the staff layout.
"""

import json
import re
from pathlib import Path
from statistics import median

from lxml import etree

from .lyrics import _staff_lines

UNNAMED = {"", "Voice", "Piano"}
_VOICES = ("Descant", "Soprano", "Alto", "Tenor", "Baritone", "Bass")
_LABELS = {
    "Descant": r"(?i:descant|diskant|desc)",
    "Soprano": r"(?i:soprano|sopran|sop)|S",
    "Alto": r"(?i:alto|alt)|A",
    "Tenor": r"(?i:tenor|ten)|T",
    "Baritone": r"(?i:baritone|baryton|bariton)|Bar",
    "Bass": r"(?i:bass|bas)|B",
}
_SHORT = {"Descant": "D", "Soprano": "S", "Alto": "A", "Tenor": "T", "Baritone": "Bar", "Bass": "B"}


def read_labels(musicxml: Path, ocr: Path) -> int:
    """Set the part names of a one-page file from its labels. Returns how many."""
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    data = json.loads(ocr.read_text(encoding="utf-8"))
    height = data["size"][1]
    named = 0
    for part in root.findall("part"):
        if int(part.findtext(".//staves") or 1) > 1:
            continue
        voices: set[str] = set()
        for staff, notes in _staff_lines(part, gap=0.05 * height):
            left = min(note.x for note in notes)
            for text, x0, y0, x1, y1 in data["words"]:
                if x1 < left and abs((y0 + y1) / 2 - staff.y_staff) < 0.04 * height:
                    voices |= voices_in(text)
        if voices:
            info = root.find(f"part-list/score-part[@id='{part.get('id')}']")
            info.find("part-name").text = " ".join(v for v in _VOICES if v in voices)
            named += 1
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return named


def voices_in(label: str) -> set[str]:
    """The voices a word such as "Sopran", "S." or "S/A" names."""
    found = set()
    for token in re.split(r"[\s./,&+\-]+", label):
        found |= {voice for voice, pattern in _LABELS.items() if re.fullmatch(pattern, token)}
    return found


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
    voices = [v for name in names for v in name.split() if v in _VOICES]
    # Two parts claiming one voice means a label was put on the wrong part.
    if len(voices) != len(set(voices)) and not defaults[0].startswith("Voice"):
        names = defaults
    for (info, part), name in zip(singers, names):
        if name == "Tenor":
            _lower_tenor(part)
        _set_up(info, name, " ".join(_SHORT.get(v, v) for v in name.split()), _sound(name))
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

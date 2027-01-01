"""The metronome mark above the first system, such as "= 109".

The note in front of the "=" is a music symbol that neither OCR nor the text layer gives,
so it is taken to be the beat of the time signature: a dotted quarter in 6/8, 9/8 and
12/8, and otherwise a quarter note.
"""

import json
import re
from pathlib import Path

from lxml import etree

from .lyrics import _rows

_MARK = re.compile(r"=\s*(?:c(?:a)?\.?\s*)?(\d{2,3})(?!\d)")


def read_tempo(ocr: Path, heads: Path) -> int | None:
    if not ocr.is_file() or not heads.is_file():
        return None
    words = json.loads(ocr.read_text(encoding="utf-8"))["words"]
    staves = json.loads(heads.read_text(encoding="utf-8"))
    if not staves:
        return None
    top = min(staff["lines"][0] for staff in staves)
    for row in _rows([w for w in words if w[2] < top]):
        for found in _MARK.finditer(" ".join(w[0] for w in row)):
            if 30 <= int(found[1]) <= 240:
                return int(found[1])
    return None


def set_tempo(musicxml: Path, bpm: int) -> str:
    """Put the mark in the first bar. Returns the beat it counts."""
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    bar = root.find("part/measure")
    if bar is None or root.find(".//sound[@tempo]") is not None:
        return ""
    beats = int(root.findtext(".//time/beats") or 4)
    dotted = root.findtext(".//time/beat-type") == "8" and beats in (6, 9, 12)
    direction = etree.Element("direction", placement="above")
    metronome = etree.SubElement(etree.SubElement(direction, "direction-type"), "metronome")
    etree.SubElement(metronome, "beat-unit").text = "quarter"
    if dotted:
        etree.SubElement(metronome, "beat-unit-dot")
    etree.SubElement(metronome, "per-minute").text = str(bpm)
    # The tempo attribute always counts quarter notes.
    etree.SubElement(direction, "sound", tempo=f"{bpm * 1.5 if dotted else bpm:g}")
    first = bar.find("note")
    bar.insert(len(bar) if first is None else bar.index(first), direction)
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return "dotted quarter notes" if dotted else "quarter notes"

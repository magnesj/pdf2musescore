"""Take out a bar that only shows each voice's range.

Some editions print the lowest and highest note of every part before the first bar. It is
read as two sung whole notes. The bar is kept, with a rest, so bar numbers match the print.
"""

from pathlib import Path

from lxml import etree


def clear_range_bar(musicxml: Path) -> bool:
    tree = etree.parse(str(musicxml))
    bars = [part.find("measure") for part in tree.getroot().findall("part")
            if int(part.findtext(".//staves") or 1) == 1]
    if len(bars) < 2 or not all(_is_range(bar) for bar in bars):
        return False
    for bar in bars:
        notes = bar.findall("note")
        at = bar.index(notes[0])
        duration = notes[0].findtext("duration")
        for element in notes + bar.findall("backup") + bar.findall("forward"):
            bar.remove(element)
        note = etree.Element("note")
        etree.SubElement(note, "rest", measure="yes")
        etree.SubElement(note, "duration").text = duration
        etree.SubElement(note, "voice").text = "1"
        bar.insert(at, note)
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return True


def _is_range(bar: etree._Element | None) -> bool:
    """Two different whole notes, no words, and a double bar after them."""
    if bar is None or bar.findtext("barline/bar-style") != "light-light":
        return False
    notes = bar.findall("note")
    if len(notes) != 2 or bar.find(".//lyric") is not None:
        return False
    if any(n.findtext("type") != "whole" or n.find("pitch") is None for n in notes):
        return False
    first, second = ((n.findtext("pitch/step"), n.findtext("pitch/octave")) for n in notes)
    return first != second

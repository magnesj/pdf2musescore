"""Join one-page MusicXML files into one score.

Pages can have different numbers of staves (empty staves are hidden), so parts
are matched by kind, not only by position: piano (two staves), upper (G clef)
and lower (other clef). A part with no staff on a page gets rests there.

Without staff labels this is a guess, so every mismatch is reported.
"""

import copy
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

KINDS = ("upper", "lower", "piano")
CLEFS = {"upper": [("G", "2")], "lower": [("F", "4")], "piano": [("G", "2"), ("F", "4")]}


def join_pages(pages: list[tuple[int, Path]], target: Path) -> list[str]:
    """Write the joined score to target. pages are (page number, file)."""
    loaded = []
    for number, path in pages:
        # Comments hold the notes' places on the page, which the report uses.
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.parse(path, parser).getroot()
        names = {s.get("id"): s for s in root.iter("score-part")}
        by_kind = {kind: [] for kind in KINDS}
        for part in root.findall("part"):
            by_kind[_kind(part)].append((part, names[part.get("id")]))
        loaded.append((number, root, by_kind))

    counts = {kind: max(len(p[2][kind]) for p in loaded) for kind in KINDS}
    slots = [(kind, i) for kind in KINDS for i in range(counts[kind])]

    # Whether the two upper parts are soprano and alto on their own staves, and not
    # for example a descant above a shared soprano/alto staff.
    split = counts["lower"] > 1 or any(
        len(upper := page[2]["upper"]) == 2 and upper[1][1].findtext("part-name") == "Alto"
        for page in loaded
    )

    warnings = []
    for number, _, by_kind in loaded:
        have = {kind: len(by_kind[kind]) for kind in KINDS}
        singers = counts["upper"] + counts["lower"]
        if singers and have["piano"] and not have["upper"] + have["lower"]:
            warnings.append(
                f"CHECK PAGE {number}: only piano staves were found. If the page has "
                "singers, their notes are in the piano part and its measures are doubled"
            )
        elif have != counts:
            found = ", ".join(f"{have[k]}/{counts[k]} {k}" for k in KINDS if counts[k])
            warnings.append(
                f"Page {number} has fewer staves than other pages ({found}): "
                "check which part its music went to"
            )

    first_root = loaded[0][1]
    score = ET.Element("score-partwise", version="4.0")
    for child in first_root:
        if child.tag not in ("part-list", "part"):
            score.append(copy.deepcopy(child))
    part_list = ET.SubElement(score, "part-list")

    for index, (kind, position) in enumerate(slots, 1):
        part_id = f"P{index}"
        segments = []
        for _, _, by_kind in loaded:
            segments.append((by_kind, _slot(by_kind[kind], kind, position, counts[kind], split)))
        infos = [found[1] for _, found in segments if found]
        part = _score_part(infos[0], part_id, index)
        names = Counter(
            name for info in infos
            if (name := info.findtext("part-name") or "") not in ("", "Voice", "Piano")
        )
        if names:
            part.find("part-name").text = names.most_common(1)[0][0]
        part_list.append(part)

        out = ET.SubElement(score, "part", id=part_id)
        in_force: dict = {}
        for page_index, ((by_kind, found), (number, _, _)) in enumerate(zip(segments, loaded)):
            measures = _page_measures(by_kind, found, kind)
            for i, measure in enumerate(measures):
                if i == 0:
                    _mark_page(measure, number, new_system=page_index > 0)
                _drop_repeated_attributes(measure, in_force)
                measure.set("number", str(len(out) + 1))
                out.append(measure)

    target.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(score).write(target, encoding="utf-8", xml_declaration=True)
    return warnings


def _mark_page(measure: ET.Element, number: int, new_system: bool) -> None:
    """Note which page of the PDF the music from here on comes from."""
    mark = measure.find("print")
    if mark is None:
        mark = ET.Element("print")
        measure.insert(0, mark)
    mark.set("page-number", str(number))
    if new_system:
        mark.set("new-page", "yes")


def _kind(part: ET.Element) -> str:
    if int(part.findtext(".//staves") or 1) > 1:
        return "piano"
    return "lower" if part.findtext(".//clef/sign") == "F" else "upper"


def _slot(found: list, kind: str, position: int, count: int, split: bool):
    """The page's part for a slot, or None.

    Upper staves are aligned from the bottom: extra staves such as a solo or a
    junior choir usually sit above soprano/alto. Others are aligned from the top.
    """
    # One singing staff alone is the melody, which belongs on top. Of two upper
    # parts it may as well be the lower one, unless they are soprano and alto.
    melody = len(found) == 1 and (count > 2 or count == 2 and split)
    from_bottom = kind == "upper" and not melody
    index = position - (count - len(found)) if from_bottom else position
    return found[index] if 0 <= index < len(found) else None


def _score_part(info: ET.Element, part_id: str, channel: int) -> ET.Element:
    info = copy.deepcopy(info)
    old = info.get("id")
    info.set("id", part_id)
    for element in info.iter():
        if element is not info and element.get("id", "").startswith(f"{old}-"):
            element.set("id", part_id + element.get("id")[len(old) :])
    for element in info.iter("midi-channel"):
        element.text = str(channel)
    return info


def _page_measures(by_kind: dict, found, kind: str) -> list[ET.Element]:
    """This part's measures for one page, padded to the page's length."""
    every = [part for kind_parts in by_kind.values() for part, _ in kind_parts]
    longest = max(every, key=lambda p: len(p.findall("measure")))
    reference = longest.findall("measure")
    own = [copy.deepcopy(m) for m in found[0].findall("measure")] if found else []

    divisions, time, pads = 1, (4, 4), []
    for i, measure in enumerate(reference):
        divisions = int(measure.findtext("attributes/divisions") or divisions)
        if measure.find("attributes/time") is not None:
            time = (
                int(measure.findtext("attributes/time/beats")),
                int(measure.findtext("attributes/time/beat-type")),
            )
        if i >= len(own):
            length = _length(measure) or divisions * 4 * time[0] // time[1]
            pads.append(_rest_measure(measure, kind, divisions, length, i == len(own)))
    return own + pads


def _length(measure: ET.Element) -> int:
    position = longest = 0
    for element in measure:
        duration = int(element.findtext("duration") or 0)
        if element.tag == "backup":
            position -= duration
        elif element.tag == "forward" or (
            element.tag == "note" and element.find("chord") is None
        ):
            position += duration
        longest = max(longest, position)
    return longest


def _rest_measure(reference, kind, divisions, length, first) -> ET.Element:
    measure = ET.Element("measure")
    attributes = ET.Element("attributes")
    # Restated on the first padded measure; repeats are removed later.
    if first or reference.find("attributes/divisions") is not None:
        ET.SubElement(attributes, "divisions").text = str(divisions)
    for tag in ("key", "time"):
        element = reference.find(f"attributes/{tag}")
        if element is not None:
            attributes.append(copy.deepcopy(element))
    staves = 2 if kind == "piano" else 1
    if first:
        if staves > 1:
            ET.SubElement(attributes, "staves").text = str(staves)
        for number, (sign, line) in enumerate(CLEFS[kind], 1):
            clef = ET.SubElement(attributes, "clef", number=str(number))
            ET.SubElement(clef, "sign").text = sign
            ET.SubElement(clef, "line").text = line
    if len(attributes):
        measure.append(attributes)

    for staff in range(1, staves + 1):
        if staff > 1:
            backup = ET.SubElement(measure, "backup")
            ET.SubElement(backup, "duration").text = str(length)
        note = ET.SubElement(measure, "note")
        ET.SubElement(note, "rest", measure="yes")
        ET.SubElement(note, "duration").text = str(length)
        ET.SubElement(note, "voice").text = "1" if staff == 1 else "5"
        ET.SubElement(note, "staff").text = str(staff)
    return measure


def _drop_repeated_attributes(measure: ET.Element, in_force: dict) -> None:
    """Remove clef, key and time that only restate what already applies."""
    for attributes in measure.findall("attributes"):
        for element in list(attributes):
            if element.tag not in ("divisions", "key", "time", "staves", "clef"):
                continue
            name = (element.tag, element.get("number", "1") if element.tag == "clef" else "")
            value = [(e.tag, (e.text or "").strip()) for e in element.iter()]
            if in_force.get(name) == value:
                attributes.remove(element)
            in_force[name] = value

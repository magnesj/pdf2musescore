"""Make every voice fill its bar.

A short voice is filled with hidden rests and a long one loses trailing rests.
Every bar that was wrong is flagged, since a rest is a guess: the usual cause is
a note with a missed dot or a wrong length.
"""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from ..flags import Flag

# Rest lengths in quarter notes, with the MusicXML note type.
_RESTS = ((4, "whole"), (2, "half"), (1, "quarter"), (0.5, "eighth"), (0.25, "16th"),
          (0.125, "32nd"), (0.0625, "64th"))


@dataclass
class Result:
    flags: list[Flag]
    bars: int  # bars of all parts together
    complete: int  # right before any repair

    @property
    def share(self) -> float:
        return self.complete / self.bars if self.bars else 1.0


def fix_rhythm(musicxml: Path) -> Result:
    """Repair a score in place."""
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    names = {p.get("id"): p.findtext("part-name") or p.get("id") for p in root.iter("score-part")}
    parts = [(names.get(p.get("id"), p.get("id")), _bars(p)) for p in root.findall("part")]
    count = max((len(bars) for _, bars in parts), default=0)

    result = Result([], 0, 0)
    pickup = None  # the length of a short first bar
    for index in range(count):
        present = [(name, bars[index]) for name, bars in parts if index < len(bars)]
        bars = [bar for _, bar in present]
        length = _length_of_bar(bars, index == 0, index == count - 1, pickup)
        if index == 0 and length < bars[0].signature:
            pickup = length
        for name, bar in present:
            # MuseScore rejects a whole score for one broken tuplet.
            broken = _fix_tuplets(bar.element, bar.divisions)
            if broken:
                result.flags.append(Flag(name, index + 1, "a triplet was read wrongly"))
            wanted = length * bar.divisions
            ends = _voice_ends(bar.element)
            result.bars += 1
            for voice, end in ends.items():
                if end < wanted and _whole_bar_rest(bar.element, voice, wanted):
                    ends[voice] = wanted
            wrong = [voice for voice, end in ends.items() if end != wanted]
            if bar.piano:
                wrong = [v for v in wrong if ends[v] > wanted or not _filled(bar.element, v, ends, wanted)]
            if not wrong and ends:
                result.complete += not broken
                continue
            if not ends:
                _add_rests(bar.element, len(bar.element), "1", None, wanted, bar.divisions)
                result.flags.append(Flag(name, index + 1, "nothing was read in this bar"))
                continue
            for voice in wrong:
                over = ends[voice] - wanted
                if over < 0:
                    _pad(bar.element, voice, -over, bar.divisions)
                    reason = f"voice {voice} was {-over / bar.divisions:g} beats short"
                    result.flags.append(Flag(name, index + 1, reason))
                else:
                    left = _trim(bar.element, voice, over)
                    reason = f"voice {voice} was {over / bar.divisions:g} beats too long"
                    if left:
                        reason += " and still is"
                    result.flags.append(Flag(name, index + 1, reason))
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return result


@dataclass
class _Bar:
    element: etree._Element
    divisions: int
    signature: float  # the length the time signature asks for, in quarter notes
    piano: bool = False


def _bars(part: etree._Element) -> list[_Bar]:
    divisions, signature, bars = 1, 4.0, []
    piano = int(part.findtext(".//staves") or 1) > 1
    for measure in part.findall("measure"):
        divisions = int(measure.findtext("attributes/divisions") or divisions)
        beats = measure.findtext("attributes/time/beats")
        if beats:
            signature = 4 * int(beats) / int(measure.findtext("attributes/time/beat-type"))
        bars.append(_Bar(measure, divisions, signature, piano))
    return bars


def _length_of_bar(bars: list[_Bar], first: bool, last: bool, pickup: float | None) -> float:
    """The time signature, unless most voices agree on something else.

    That happens in a pickup bar, and when a change of time was not read. A score
    with few voices has too few votes for that, so there a short first bar counts
    when all voices agree, and a short last bar when it completes the first.
    """
    signature = Counter(bar.signature for bar in bars).most_common(1)[0][0]
    lengths = Counter(
        end / bar.divisions for bar in bars for end in _voice_ends(bar.element).values()
    )
    if not lengths:
        return signature
    length, votes = lengths.most_common(1)[0]
    total = sum(lengths.values())
    if length == signature:
        return signature
    if votes >= 3 and votes > 0.75 * total:
        return length
    completes = last and pickup is not None and pickup + length == signature
    if votes == total and length < signature and (first or completes):
        return length
    return signature


def _fix_tuplets(measure: etree._Element, divisions: int) -> bool:
    """Close gaps inside tuplets; notes of a tuplet that does not add up get plain lengths."""
    changed = False
    for gap in measure.findall("forward"):
        before, after = gap.getprevious(), gap.getnext()
        if not (_in_tuplet(before) and _in_tuplet(after)
                and before.findtext("voice") == after.findtext("voice")):
            continue
        back = next((e for e in gap.itersiblings() if e.tag == "backup"), None)
        if back is not None:
            length = int(back.findtext("duration")) - int(gap.findtext("duration"))
            back.find("duration").text = str(length)
        measure.remove(gap)
        changed = True

    runs: list[list[list[etree._Element]]] = [[]]  # runs of chords
    for element in measure:
        if element.tag == "note" and element.find("grace") is not None:
            continue
        if not _in_tuplet(element):
            runs.append([])
        elif element.find("chord") is not None and runs[-1]:
            runs[-1][-1].append(element)
        else:
            if runs[-1] and runs[-1][-1][0].findtext("voice") != element.findtext("voice"):
                runs.append([])
            runs[-1].append([element])

    for run in runs:
        total, open_chords = 0, []
        for chord in run:
            total += int(chord[0].findtext("duration") or 0)
            open_chords.append(chord)
            if total / divisions in _group_lengths(chord[0]):
                total, open_chords = 0, []
        for note in (n for chord in open_chords for n in chord):
            _make_plain(note, divisions)
            changed = True
    return changed


def _group_lengths(note: etree._Element) -> tuple[float, ...]:
    """The lengths, in quarter notes, that a whole tuplet group can have."""
    plain = (0.25, 0.5, 1, 2, 4, 8)
    # Duplets and quadruplets of compound time fill a dotted length.
    if note.findtext("time-modification/actual-notes") in ("2", "4"):
        return plain + (0.75, 1.5, 3, 6)
    return plain


def _in_tuplet(element: etree._Element | None) -> bool:
    return element is not None and element.find("time-modification") is not None


def _make_plain(note: etree._Element, divisions: int) -> None:
    modification = note.find("time-modification")
    actual = int(modification.findtext("actual-notes"))
    normal = int(modification.findtext("normal-notes"))
    note.find("duration").text = str(round(int(note.findtext("duration")) * actual / normal))
    note.remove(modification)
    for tuplet in note.findall("notations/tuplet"):
        tuplet.getparent().remove(tuplet)


def _voice_ends(measure: etree._Element) -> dict[str, int]:
    position, ends = 0, {}
    for element in measure:
        duration = int(element.findtext("duration") or 0)
        if element.tag == "backup":
            position -= duration
        elif element.tag == "forward":
            position += duration
        elif element.tag == "note" and element.find("grace") is None:
            if element.find("chord") is None:
                position += duration
                voice = element.findtext("voice") or "1"
                ends[voice] = max(ends.get(voice, 0), position)
    return ends


def _filled(measure: etree._Element, voice: str, ends: dict, wanted: int) -> bool:
    """Whether another voice on the same staff fills the bar.

    In piano music an inner voice may well stop before the bar does.
    """
    def staff(of: str) -> str:
        return _of_voice(measure, of)[0].findtext("staff") or "1"

    return any(end == wanted and staff(other) == staff(voice) for other, end in ends.items())


def _whole_bar_rest(measure: etree._Element, voice: str, wanted: float) -> bool:
    """Make a rest that stands alone in a bar last the whole bar.

    A whole rest stands for a full bar in any time, and is easily read as a
    shorter one. Returns whether the voice was such a rest.
    """
    notes = _of_voice(measure, voice)
    if len(notes) != 1 or notes[0].find("rest") is None or measure.find("forward") is not None:
        return False
    rest = notes[0]
    if any(n is not rest and n.findtext("staff") == rest.findtext("staff")
           for n in measure.findall("note")):
        return False
    old, new = int(rest.findtext("duration")), int(wanted)
    rest.find("duration").text = str(new)
    rest.find("rest").set("measure", "yes")
    for child in rest.findall("type") + rest.findall("dot"):
        rest.remove(child)
    following = rest.getnext()
    if following is not None and following.tag == "backup":
        back = following.find("duration")
        back.text = str(int(back.text) + new - old)
    return True


def _of_voice(measure: etree._Element, voice: str) -> list[etree._Element]:
    return [n for n in measure.findall("note") if (n.findtext("voice") or "1") == voice]


def _pad(measure: etree._Element, voice: str, missing: int, divisions: int) -> None:
    last = _of_voice(measure, voice)[-1]
    index = measure.index(last) + 1
    _make_room(measure, index, int(missing))
    _add_rests(measure, index, voice, last.findtext("staff"), missing, divisions)


def _make_room(measure: etree._Element, index: int, added: int) -> None:
    """Keep what follows in place when rests are inserted at index.

    A forward there is taken up by the rests; what it does not cover has to be
    stepped back again by the next backup.
    """
    if index < len(measure) and measure[index].tag == "forward":
        duration = measure[index].find("duration")
        taken = min(added, int(duration.text))
        duration.text = str(int(duration.text) - taken)
        added -= taken
        if duration.text == "0":
            del measure[index]
    back = next((e for e in measure[index:] if e.tag == "backup"), None)
    if back is not None and added:
        back.find("duration").text = str(int(back.findtext("duration")) + added)


def _add_rests(measure, index, voice, staff, duration, divisions) -> None:
    for quarters, kind in _RESTS:
        ticks = quarters * divisions
        while ticks == int(ticks) and duration >= ticks:
            rest = etree.Element("note", {"print-object": "no"})
            etree.SubElement(rest, "rest")
            etree.SubElement(rest, "duration").text = str(int(ticks))
            etree.SubElement(rest, "voice").text = voice
            etree.SubElement(rest, "type").text = kind
            if staff:
                etree.SubElement(rest, "staff").text = staff
            measure.insert(index, rest)
            index += 1
            duration -= int(ticks)


def _trim(measure: etree._Element, voice: str, over: int) -> int:
    """Drop rests from the end of a long voice. Returns what is still too much."""
    for note in reversed(_of_voice(measure, voice)):
        duration = int(note.findtext("duration") or 0)
        if note.find("rest") is None or duration > over:
            break
        # A rest before a backup also decides where the next voice starts.
        following = note.getnext()
        if following is not None and following.tag == "backup":
            back = following.find("duration")
            back.text = str(int(back.text) - duration)
        measure.remove(note)
        over -= duration
    return over

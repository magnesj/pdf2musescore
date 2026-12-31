"""Score a result against a reference score: vocal notes and lyrics only.

References are not exact copies of the PDFs (other part names, no piano), so
parts are not compared one to one. All vocal notes are ordered by measure, beat
and pitch, and the two sequences are aligned.
"""

import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


@dataclass(frozen=True)
class Note:
    measure: int
    onset: float
    pitch: int
    length: float
    lyrics: tuple[tuple[str, str], ...] = ()  # (verse, syllable)
    part: int = 0  # position among the vocal parts, top first

    @property
    def key(self):
        return (self.pitch, self.length)


@dataclass
class Score:
    notes: int  # in the reference
    notes_out: int
    notes_right: int  # pitch and length
    measures: int
    measures_out: int
    syllables: int
    syllables_found: int  # right text, in order
    syllables_on_note: int  # right text on the right note


def read_root(path: Path) -> etree._Element:
    if path.suffix.lower() != ".mxl":
        return etree.parse(str(path)).getroot()
    with zipfile.ZipFile(path) as archive:
        name = next(
            n for n in archive.namelist()
            if n.endswith((".xml", ".musicxml")) and not n.startswith("META-INF")
        )
        return etree.fromstring(archive.read(name))


def vocal_notes(path: Path, parts: list[int] | None = None) -> tuple[list[Note], int]:
    """Notes of the vocal parts and the number of measures.

    parts are part positions (from 0). The default is every one-staff part that
    is not named piano.
    """
    root = read_root(path)
    names = {p.get("id"): p.findtext("part-name") or "" for p in root.iter("score-part")}
    notes, measures, vocal = [], 0, 0
    for position, part in enumerate(root.findall("part")):
        measures = max(measures, len(part.findall("measure")))
        if parts is not None:
            if position not in parts:
                continue
        elif (
            int(part.findtext(".//staves") or 1) > 1
            or "piano" in names.get(part.get("id"), "").lower()
        ):
            continue
        notes += _part_notes(part, vocal)
        vocal += 1
    notes.sort(key=lambda n: (n.measure, n.onset, n.pitch))
    return notes, measures


def _part_notes(part: etree._Element, number: int) -> list[Note]:
    notes, divisions = [], 1
    for index, measure in enumerate(part.findall("measure")):
        position = start = 0
        for element in measure:
            if element.tag == "attributes":
                divisions = int(element.findtext("divisions") or divisions)
            duration = int(element.findtext("duration") or 0)
            if element.tag == "backup":
                position -= duration
            elif element.tag == "forward":
                position += duration
            elif element.tag == "note" and element.find("grace") is None:
                if element.find("chord") is None:
                    start, position = position, position + duration
                pitch = element.find("pitch")
                if pitch is None:
                    continue
                midi = (
                    12 * (int(pitch.findtext("octave")) + 1)
                    + _STEPS[pitch.findtext("step")]
                    + round(float(pitch.findtext("alter") or 0))
                )
                lyrics = tuple(
                    (lyric.get("number", "1"), text)
                    for lyric in element.findall("lyric")
                    if (text := normalize("".join(t.text or "" for t in lyric.findall("text"))))
                )
                notes.append(
                    Note(index, start / divisions, midi, duration / divisions, lyrics, number)
                )
    return notes


def normalize(text: str) -> str:
    """Lower case, letters only: punctuation and verse numbers are not scored."""
    return "".join(c for c in unicodedata.normalize("NFC", text).lower() if c.isalpha())


def syllables(notes: list[Note]) -> list[str]:
    """Part by part and verse by verse, so rhythm errors do not reorder the text."""
    ordered = sorted(
        (n.part, verse, n.measure, n.onset, text) for n in notes for verse, text in n.lyrics
    )
    return [item[-1] for item in ordered]


def matches(a: list, b: list) -> list[tuple[int, int]]:
    """Index pairs of a longest common subsequence.

    difflib takes the longest run first. That loses much of a repetitive text,
    and most of a score where one part differs, since the parts are interleaved.
    """
    table = [[0] * (len(b) + 1)]
    for item in a:
        above, row = table[-1], [0]
        for j, other in enumerate(b, 1):
            row.append(above[j - 1] + 1 if item == other else max(above[j], row[-1]))
        table.append(row)
    pairs, i, j = [], len(a), len(b)
    while i and j:
        if a[i - 1] == b[j - 1]:
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif table[i - 1][j] >= table[i][j - 1]:
            i -= 1
        else:
            j -= 1
    return pairs[::-1]


def compare(reference: list[Note], output: list[Note], measures: int, measures_out: int) -> Score:
    pairs = [
        (reference[i], output[j])
        for i, j in matches([n.key for n in reference], [n.key for n in output])
    ]
    wanted, got = syllables(reference), syllables(output)
    # Counted per note: parts that sing the same word together each count.
    # A syllable belongs to the whole chord, whichever of its notes carries it.
    sung: dict = {}
    for note in output:
        sung.setdefault((note.part, note.measure, note.onset), set()).update(note.lyrics)
    on_note = sum(
        lyric in sung[out.part, out.measure, out.onset] for ref, out in pairs for lyric in ref.lyrics
    )
    return Score(
        notes=len(reference),
        notes_out=len(output),
        notes_right=len(pairs),
        measures=measures,
        measures_out=measures_out,
        syllables=len(wanted),
        syllables_found=len(matches(wanted, got)),
        syllables_on_note=on_note,
    )


def evaluate(reference: Path, output: Path, reference_parts: list[int] | None = None) -> Score:
    ref, measures = vocal_notes(reference, reference_parts)
    out, measures_out = vocal_notes(output)
    return compare(ref, out, measures, measures_out)

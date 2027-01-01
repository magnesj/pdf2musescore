"""Attach OCR text to homr's notes by position.

homr marks every note with its place on the page image ("imgpos" comments) and
the OCR reads the same image. A line of text belongs to the vocal staff above
it, lines under the same staff are verses, and syllables are matched to notes
from left to right.
"""

import copy
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from lxml import etree
from wordfreq import zipf_frequency

from .words import EXACT, detect_language

# Words that stand between staves without being lyrics.
_DIRECTIONS = set(
    "p pp mp mf f ff sfz fp rit ritard rall poco accel cresc dim decresc tempo "
    "unis div tutti ped tacet ds dc segno coda".split()
)
# Also markings, but words that are sung too: "alt" is Norwegian for "all".
_AMBIGUOUS = set("a solo sopran soprano alt alto tenor bas bass piano".split())
# C, Am, F#m7, Bsus, A(add9), D/F#, N.C. ("#" may be read as a flat or ligature).
_CHORD = re.compile(
    r"[A-G][#b♯♭ﬁﬂ]*(maj|min|m|sus|add|dim|aug|[0-9()])*(/[A-G][#b♯♭ﬁﬂ]*)?|N\.?C\.?"
)
# A chord with a number in it (Bb7, Dadd9, A7sus4, G7/C) is never a word, so it
# can be left out of a row of lyrics. "H" is B in Norwegian and German.
_NUMBERED_CHORD = re.compile(
    r"(?=\D*\d)[A-H][#b♯♭ﬁﬂ]*(?:maj|min|m|sus|add|dim|aug|[0-9()#b♯♭+/]|[A-H])*"
)
_NOT_LYRICS = re.compile(r"[^A-Za-zÀ-ÖØ-öø-ž0-9 .,;:!?'’\"()\-–—_]")


@dataclass
class Syllable:
    text: str
    x: float
    before: bool = False  # continues from the previous syllable
    after: bool = False  # continues into the next


@dataclass
class Target:
    element: etree._Element
    x: float
    y: float
    melisma: bool  # inside a slur, so it rarely starts a syllable
    continued: bool = False  # tied or in a chord: never starts a syllable


def add_lyrics(musicxml: Path, ocr: Path, heads: Path | None = None) -> int:
    """Write lyrics into a one-page homr MusicXML file. Returns the number added."""
    tree = etree.parse(str(musicxml))
    data = json.loads(ocr.read_text(encoding="utf-8"))
    width, height = data["size"]
    found = json.loads(heads.read_text(encoding="utf-8")) if heads and heads.is_file() else []
    staves, times = [], {}
    for part in tree.getroot().findall("part"):
        if int(part.findtext(".//staves") or 1) == 1:
            times.update(_times(part))
            for staff, notes in _staff_lines(part, gap=0.05 * height):
                _locate(notes, times, _staff_at(found, staff.y_staff), width)
                # A line can be all ties: it has nothing to put a syllable on.
                if sung := _sung(notes, times):
                    staves.append((staff, sung))

    language = detect_language([w[0] for w in data["words"] if w[0].isalpha()])
    under: dict[int, list] = {}
    for row in _rows(data["words"]):
        y = median((word[2] + word[4]) / 2 for word in row)
        above = [(y - staff[0].y_staff, i) for i, staff in enumerate(staves) if y > staff[0].y_staff]
        if not above or _is_chord_row(row, y, found):
            continue
        distance, index = min(above)
        if distance < 0.07 * height:
            under.setdefault(index, []).append(row)

    added, texts = 0, {}
    for index, rows in under.items():
        notes = staves[index][1]
        left = notes[0].x - 0.04 * width  # labels stand left of the first note
        sung = [
            (row, s) for row in rows
            if len(s := _syllables(row, left, language)) > 1
            or len(rows) == 1 and s and not _is_stray(s[0])
        ]
        # Only for a PDF's own text: the OCR misses rows, which leaves gaps too.
        if data.get("exact"):
            sung = sung[: len(_block([row for row, _ in sung]))]
        verses = [s for _, s in sung]
        for verse, syllables in enumerate(verses, 1):
            for syllable, note in _align(syllables, notes, 0.05 * width):
                _write(note.element, verse, syllable, data.get("exact", False))
                added += 1
        if verses:
            texts[index] = verses
    added += _echo(staves, texts, times, data["words"], 0.05 * width, 0.07 * height, language)
    added += _share(staves, texts, times, height)
    for part in tree.getroot().findall("part"):
        _extend(part)
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return added


def _is_chord_row(row: list, y: float, found: list) -> bool:
    """Whether a row with chords in it stands nearer the piano than the singers.

    Misread chords ("Fu", "Cm''") would otherwise be taken for a verse.
    """
    above = [s["lines"][-1] for s in found if len(s["lines"]) == 5 and s["lines"][-1] < y]
    below = [s["lines"][0] for s in found if len(s["lines"]) > 5 and s["lines"][0] > y]
    if not above or not below or min(below) - y >= y - max(above):
        return False
    return any(_CHORD.fullmatch(w[0]) or _NUMBERED_CHORD.fullmatch(w[0]) for w in row)


def _is_stray(syllable: Syllable) -> bool:
    """A single letter alone on a line: a flat or another sign misread, not a word."""
    return len(syllable.text) == 1 and syllable.text.lower() not in ("a", "i", "o", "å")


def _echo(staves: list, texts: dict, times: dict, words: list, reach: float,
          above: float, language: str | None) -> int:
    """Words printed above a staff for its upper voice, when the lower one repeats them.

    In "Stay, stay" the sopranos hold the word printed above the staff and the altos come
    in later with the same word below it. Only such repeated words are taken, so chords
    and directions over the staff are left alone.
    """

    def plain(text: str) -> str:
        return re.sub(r"[^\w']", "", text).lower()

    added = 0
    rows = _rows(words)
    for index in texts:
        staff, notes = staves[index]
        bare = [n for n in notes if n.element.find("lyric") is None]
        for row in rows:
            y = median((word[2] + word[4]) / 2 for word in row)
            if not 0 < staff.y_staff - y < above:
                continue
            for syllable in _syllables(row, notes[0].x - reach, language):
                near = [n for n in bare if abs(n.x - syllable.x) < reach]
                for note in sorted(near, key=lambda n: abs(n.x - syllable.x)):
                    bar, onset = times[note.element]
                    if any(
                        times[other.element][0] == bar and times[other.element][1] > onset
                        and plain(other.element.findtext("lyric/text") or "") == plain(syllable.text)
                        for other in notes
                    ):
                        _write(note.element, 1, Syllable(syllable.text, syllable.x), False)
                        bare.remove(note)
                        added += 1
                        break
    return added


@dataclass
class _Staff:
    y_staff: float


def _share(staves: list, texts: dict, times: dict, height: int) -> int:
    """Text printed once between two staves belongs to both.

    Bar by bar, a staff takes the text of the staff above it when it has none of
    its own there and sings along: each of its notes starts with one above, and
    no syllable above falls between or after them. Image positions are too rough
    to tell that, so the notes' places in the bar are compared.
    """

    def bars(notes: list) -> dict[int, dict[float, etree._Element]]:
        found: dict = {}
        for note in notes:
            bar, onset = times[note.element]
            found.setdefault(bar, {})[onset] = note.element
        return found

    added = 0
    for staff, notes in staves:
        above = [
            (staff.y_staff - staves[i][0].y_staff, i)
            for i in texts
            if 0 < staff.y_staff - staves[i][0].y_staff < 0.15 * height
        ]
        if not above:
            continue
        upper = bars(staves[min(above)[1]][1])
        for bar, own in bars(notes).items():
            other = upper.get(bar, {})
            if not own.keys() <= other.keys() or any(e.find("lyric") is not None for e in own.values()):
                continue
            # Syllables before a later entry are fine; one it has no note for is not.
            if any(
                e.find("lyric") is not None and onset not in own and onset > min(own)
                for onset, e in other.items()
            ):
                continue
            for onset, element in own.items():
                for lyric in other[onset].findall("lyric"):
                    element.append(copy.deepcopy(lyric))
                    added += 1
    return added


def _extend(part: etree._Element) -> None:
    """Draw a line under the notes over which a word's last syllable is held.

    Those are the notes tied or slurred to the one that carries it.
    """
    voices: dict[str, list] = {}
    for note in part.iter("note"):
        if note.find("grace") is None and note.find("chord") is None:
            voices.setdefault(note.findtext("voice") or "1", []).append(note)
    for notes in voices.values():
        held: list = []  # the note with the syllable, then those it is held over
        slur = 0
        for note in [*notes, None]:
            tied = note is not None and any(t.get("type") == "stop" for t in note.findall("tie"))
            if (
                held and note is not None and (slur > 0 or tied)
                and note.find("rest") is None and note.find("lyric") is None
            ):
                held.append(note)
            else:
                if len(held) > 1:
                    _draw_line(held[0], held[-1])
                held = []
                if note is not None and any(
                    lyric.findtext("syllabic") in ("single", "end") for lyric in note.findall("lyric")
                ):
                    held = [note]
            if note is not None:
                for mark in note.iter("slur"):
                    slur += {"start": 1, "stop": -1}.get(mark.get("type"), 0)


def _draw_line(first: etree._Element, last: etree._Element) -> None:
    for lyric in first.findall("lyric"):
        if lyric.findtext("syllabic") in ("single", "end"):
            etree.SubElement(lyric, "extend", type="start")
            end = etree.SubElement(last, "lyric", number=lyric.get("number", "1"))
            etree.SubElement(end, "extend", type="stop")


def _times(part: etree._Element) -> dict[etree._Element, tuple[int, float]]:
    """(bar, onset in quarter notes) of every note."""
    found, divisions = {}, 1
    for bar, measure in enumerate(part.findall("measure")):
        position = start = 0
        for element in measure:
            if element.tag == "attributes":
                divisions = int(element.findtext("divisions") or divisions)
            duration = int(element.findtext("duration") or 0)
            if element.tag == "backup":
                position -= duration
            elif element.tag == "forward":
                position += duration
            elif element.tag == "note":
                if element.find("chord") is None:
                    start, position = position, position + duration
                found[element] = (bar, start / divisions)
    return found


def _staff_lines(part: etree._Element, gap: float) -> list[tuple[_Staff, list[Target]]]:
    """The part's notes, split where the page starts a new line of music.

    Lines are told apart by height: with two voices on a staff the notes do not
    come in left-to-right order.
    """
    lines: list[list[Target]] = [[]]
    slur = 0
    for note in part.iter("note"):
        position = _image_position(note)
        if note.find("rest") is not None or note.find("grace") is not None:
            continue
        inside = slur > 0
        for mark in note.iter("slur"):
            slur += {"start": 1, "stop": -1}.get(mark.get("type"), 0)
        tied = any(t.get("type") == "stop" for t in note.findall("tie"))
        if position is None:
            continue
        x, y = position
        if lines[-1] and abs(y - median(n.y for n in lines[-1])) > gap:
            lines.append([])
        continued = tied or note.find("chord") is not None
        lines[-1].append(Target(note, x, y, inside, continued))
    return [(_Staff(median(n.y for n in line)), line) for line in lines if line]


def _staff_at(found: list, y: float) -> dict | None:
    """The detected staff at height y, if any is close."""
    def off(staff):
        return abs(median(staff["lines"]) - y)

    best = min(found, key=off, default=None)
    if best is None or off(best) > 1.5 * (best["lines"][-1] - best["lines"][0]):
        return None
    return best


def _locate(notes: list[Target], times: dict, staff: dict | None, width: int) -> None:
    """Replace homr's rough horizontal positions with those of its noteheads.

    The written notes and the detected heads are both in left-to-right order, and
    are matched by their height on the staff. The clef is not needed: the shift
    between pitch and height that matches best is used.
    """
    if not staff or not staff["notes"]:
        return
    columns: dict = {}
    for note in notes:
        columns.setdefault(times[note.element], []).append(note)
    written = [columns[time] for time in sorted(columns)]
    pitches = [{_step(n.element) for n in column} for column in written]

    unit = (staff["lines"][-1] - staff["lines"][0]) / 4
    seen: list[list] = []
    for x, _, position in sorted(staff["notes"]):
        if seen and x - seen[-1][-1][0] < 0.8 * unit:
            seen[-1].append((x, position))
        else:
            seen.append([(x, position)])

    shifts = Counter(p - position for column in pitches for p in column
                     for heads in seen for _, position in heads)
    best_total, best = 0.0, []
    for shift, _ in shifts.most_common(8):
        total, pairs = _match(written, pitches, seen, shift, 0.15 * width)
        if total > best_total:
            best_total, best = total, pairs
    if 2 * len(best) < len(written):
        return  # too little in common: keep homr's positions
    known = {i: median(x for x, _ in seen[j]) for i, j in best}
    for i, column in enumerate(written):
        if i in known:
            x = known[i]
        else:  # a head that was not detected: between its neighbours
            before = max((k for k in known if k < i), default=None)
            after = min((k for k in known if k > i), default=None)
            if before is None or after is None:
                continue
            x = known[before] + (known[after] - known[before]) * (i - before) / (after - before)
        for note in column:
            note.x = x


def _match(written: list, pitches: list, seen: list, shift: int, reach: float):
    """Best one-to-one, order-keeping pairing of written and detected columns."""
    def score(i: int, j: int) -> float:
        heights = {position + shift for _, position in seen[j]}
        same = len(pitches[i] & heights) / len(pitches[i])
        distance = abs(median(n.x for n in written[i]) - median(x for x, _ in seen[j]))
        return 2 * same + 0.5 - min(1.0, distance / reach)

    scores = [[score(i, j) for j in range(len(seen))] for i in range(len(written))]
    table = [[0.0] * (len(seen) + 1) for _ in range(len(written) + 1)]
    for i, row in enumerate(scores):
        for j, value in enumerate(row):
            table[i + 1][j + 1] = max(table[i][j + 1], table[i + 1][j], table[i][j] + value)
    pairs, i, j = [], len(written), len(seen)
    while i and j:
        if table[i][j] == table[i - 1][j]:
            i -= 1
        elif table[i][j] == table[i][j - 1]:
            j -= 1
        else:
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
    return table[-1][-1], pairs[::-1]


def _step(note: etree._Element) -> int:
    """Height of the written note, counted in staff positions."""
    pitch = note.find("pitch")
    if pitch is None:
        return 0
    return 7 * int(pitch.findtext("octave")) + "CDEFGAB".index(pitch.findtext("step"))


def _sung(notes: list[Target], times: dict) -> list[Target]:
    """The notes that can take a syllable, left to right, one per moment."""
    kept: dict = {}
    for note in notes:
        if note.continued:
            continue
        time = times[note.element]
        if time not in kept or _step(note.element) > _step(kept[time].element):
            kept[time] = note
    return _left_to_right(list(kept.values()))


def _left_to_right(line: list[Target]) -> list[Target]:
    """One note per position: of notes printed together, the upper voice."""
    kept: list[Target] = []
    for note in sorted(line, key=lambda n: (n.x, n.y)):
        if kept and note.x - kept[-1].x < 15:
            if note.y < kept[-1].y:
                kept[-1] = note
        else:
            kept.append(note)
    return kept


def _image_position(note: etree._Element) -> tuple[float, float] | None:
    for child in note:
        if child.tag is etree.Comment and (found := re.search(r"imgpos: (-?\d+), (-?\d+)", child.text)):
            return float(found[1]), float(found[2])
    return None


def _rows(words: list) -> list[list]:
    """Group words [text, x0, y0, x1, y1] into lines of text, top first."""
    rows: list[list] = []
    for word in sorted(words, key=lambda w: w[2] + w[4]):
        if rows:
            last = rows[-1]
            centre = median((w[2] + w[4]) / 2 for w in last)
            if (word[2] + word[4]) / 2 - centre < 0.5 * median(w[4] - w[2] for w in last):
                last.append(word)
                continue
        rows.append([word])
    return [sorted(row, key=lambda w: w[1]) for row in rows]


def _block(rows: list[list]) -> list[list]:
    """The rows that follow each other closely. Text further down, such as a page
    footer, is not another verse."""
    def middle(row):
        return median((w[2] + w[4]) / 2 for w in row)

    kept = rows[:1]
    for row in rows[1:]:
        if middle(row) - middle(kept[-1]) > 2.5 * median(w[4] - w[2] for w in kept[-1]):
            break
        kept.append(row)
    return kept


def _unglue(word: list, language: str | None) -> list[list]:
    """Split words the OCR ran together, sharing out the box by length.

    A line or punctuation inside a word always separates two. Otherwise an
    unknown run of letters is split if it is made up of common words.
    """
    text, x0, y0, x1, y1 = word
    pieces = []
    for piece in re.split(r"_+|(?<=[,.!?;:])(?=[^\W\d])|([-–—])", text):
        if piece:
            pieces += _words_in(piece, language) if language else [piece]
    total = sum(len(p) for p in pieces)
    boxes, start = [], 0
    for piece in pieces:
        left = x0 + (x1 - x0) * start / total
        start += len(piece)
        boxes.append([piece, left, y0, x0 + (x1 - x0) * start / total, y1])
    return boxes


def _words_in(text: str, language: str) -> list[str]:
    """The fewest common words that make up an unknown word, punctuation kept."""
    found = re.fullmatch(r"(\W*)([^\W\d_]{4,})(\W*)", text)
    if not found or zipf_frequency(found[2].lower(), language):
        return [text]
    lead, letters, tail = found.groups()
    best: list = [[]] + [None] * len(letters)
    for end in range(1, len(letters) + 1):
        for start in range(end):
            part = letters[start:end].lower()
            single = part in ("a", "i", "å", "o")
            if best[start] is None or (len(part) < 2 and not single):
                continue
            if zipf_frequency(part, language) < 4.5:
                continue
            candidate = best[start] + [letters[start:end]]
            if best[end] is None or len(candidate) < len(best[end]):
                best[end] = candidate
    words = best[-1]
    if not words or sum(len(w) == 1 for w in words) > 1:
        return [text]
    words[0], words[-1] = lead + words[0], words[-1] + tail
    return words


def _syllables(row: list, left: float, language: str | None = None) -> list[Syllable]:
    found: list[Syllable] = []
    joined = False  # a hyphen was seen since the last syllable
    plain = []
    if all(_CHORD.fullmatch(word[0]) for word in row if word[3] >= left):
        return []
    for text, x0, _, x1, _ in (part for word in row for part in _unglue(word, language)):
        if x1 < left or not text or _NUMBERED_CHORD.fullmatch(text):
            continue
        for piece in re.finditer(r"[-–—]|[^-–—\s]+", _NOT_LYRICS.sub("", text)):
            value = piece[0].strip("_")
            if value.rstrip(",.") in ("00", "0o", "o0"):  # "Oo" read as digits
                value = "Oo" + value[2:]
            if value in "-–—" and value:
                # After "Stay," it is the line under a held word, not a hyphen.
                if found and found[-1].text[-1] in ",.!?;:":
                    continue
                joined = True
                if found:
                    found[-1].after = True
                continue
            if not any(c.isalpha() for c in value):
                continue
            centre = x0 + (piece.start() + piece.end()) / 2 / len(text) * (x1 - x0)
            found.append(Syllable(value, centre, before=joined))
            if joined and len(found) > 1:
                found[-2].after = True
            joined = False
            plain.append(re.sub(r"\W", "", value).lower())
    # "poco rit." and the like, also when one of the words is misread.
    if _is_marking(plain):
        return []
    return sorted(found, key=lambda s: s.x)


def _is_marking(words: list[str]) -> bool:
    """Whether a row of words is a marking and not lyrics."""
    hits = [w for w in words if w in _DIRECTIONS or w in _AMBIGUOUS]
    if 2 * len(hits) < len(words):
        return False
    if any(w in _DIRECTIONS for w in hits):
        return True
    # Only ambiguous words: a label if nothing else stands there. "a a a" is sung.
    return len(hits) == len(words) and set(words) != {"a"}


def _align(syllables: list[Syllable], notes: list[Target], reach: float):
    """Pairs in left-to-right order with the smallest total horizontal distance.

    A note may go without a syllable for free; dropping a syllable costs reach.
    """
    rows, columns = len(syllables), len(notes)
    cost = [[0.0] * (columns + 1) for _ in range(rows + 1)]
    for i in range(1, rows + 1):
        cost[i][0] = i * reach
    for i in range(1, rows + 1):
        for j in range(1, columns + 1):
            note, syllable = notes[j - 1], syllables[i - 1]
            distance = abs(syllable.x - note.x) + (0.4 * reach if note.melisma else 0)
            cost[i][j] = min(cost[i][j - 1], cost[i - 1][j] + reach, cost[i - 1][j - 1] + distance)
    pairs, i, j = [], rows, columns
    while i and j:
        if cost[i][j] == cost[i][j - 1]:
            j -= 1
        elif cost[i][j] == cost[i - 1][j] + reach:
            i -= 1
        else:
            pairs.append((syllables[i - 1], notes[j - 1]))
            i, j = i - 1, j - 1
    return pairs[::-1]


def _write(note: etree._Element, verse: int, syllable: Syllable, exact: bool) -> None:
    lyric = etree.SubElement(note, "lyric", number=str(verse))
    kind = {(False, False): "single", (False, True): "begin",
            (True, True): "middle", (True, False): "end"}[syllable.before, syllable.after]
    etree.SubElement(lyric, "syllabic").text = kind
    etree.SubElement(lyric, "text").text = syllable.text
    if exact:
        lyric.append(etree.Comment(f" {EXACT} "))

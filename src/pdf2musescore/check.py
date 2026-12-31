"""Look for signs of misreading in a score (pipeline step 5, milestone M8)."""

from collections import Counter
from pathlib import Path

from lxml import etree
from wordfreq import zipf_frequency

from .flags import Flag
from .repair.words import detect_language, lyric_words

# Sounding pitch as MIDI numbers, with about a tone of slack.
RANGES = {
    "Descant": (58, 84),
    "Soprano": (55, 84),
    "Alto": (50, 79),
    "Tenor": (46, 71),
    "Baritone": (41, 67),
    "Bass": (38, 66),
}
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def check(musicxml: Path) -> list[Flag]:
    root = etree.parse(str(musicxml)).getroot()
    names = {p.get("id"): p.findtext("part-name") or p.get("id") for p in root.iter("score-part")}
    flags: list[Flag] = []
    for part in root.findall("part"):
        if int(part.findtext(".//staves") or 1) > 1:
            continue
        name = names.get(part.get("id"), part.get("id"))
        flags += _check_pitches(part, name)
    flags += _check_words(root, names)
    return list(dict.fromkeys(flags))


def _check_pitches(part: etree._Element, name: str) -> list[Flag]:
    """Notes outside the voice's range and jumps of more than an octave."""
    voices = [RANGES[v] for v in name.split() if v in RANGES]
    low = min((r[0] for r in voices), default=0)
    high = max((r[1] for r in voices), default=127)

    flags, previous = [], {}
    for number, measure in enumerate(part.findall("measure"), 1):
        for note in measure.findall("note"):
            voice = note.findtext("voice") or "1"
            pitch = note.find("pitch")
            if note.find("rest") is not None:
                previous.pop(voice, None)
            if pitch is None:
                continue
            midi = (
                12 * (int(pitch.findtext("octave")) + 1)
                + _STEPS[pitch.findtext("step")]
                + round(float(pitch.findtext("alter") or 0))
            )
            if not low <= midi <= high:
                flags.append(Flag(name, number, "a note is outside the voice's range"))
            if note.find("chord") is None:
                if voice in previous and abs(midi - previous[voice]) > 12:
                    flags.append(Flag(name, number, "a jump of more than an octave"))
                previous[voice] = midi
    return flags


def _check_words(root: etree._Element, names: dict) -> list[Flag]:
    """Lyrics that are not words in the detected language."""
    words = list(lyric_words(root))
    texts = ["".join(e.text for e in word) for word in words]
    if not texts:
        return []
    language = detect_language(texts)
    keys = ["".join(c for c in text.lower() if c.isalpha()) for text in texts]
    times = Counter(keys)
    reported: set[str] = set()
    part_ids = {id(p): p.get("id") for p in root.findall("part")}
    flags = []
    for word, text, letters in zip(words, texts, keys):
        # A word read the same way again and again is dialect or a name.
        if not letters or zipf_frequency(letters, language) > 0 or times[letters] >= 3:
            continue
        if letters in reported:
            continue
        reported.add(letters)
        measure = next(a for a in word[0].iterancestors("measure"))
        part = measure.getparent()
        name = names.get(part.get("id"), part_ids.get(id(part), "?"))
        flags.append(Flag(name, part.findall("measure").index(measure) + 1, f'unknown word "{text}"'))
    return flags

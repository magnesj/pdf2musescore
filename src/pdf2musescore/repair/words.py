"""Repair OCR letter mistakes in lyrics and titles with word frequencies.

Only letters the OCR is known to mix up are changed, and only when the new word
is far more common than what was read. Syllables are joined into words first.
"""

import itertools
from collections.abc import Iterator
from pathlib import Path

from lxml import etree
from wordfreq import zipf_frequency

LANGUAGES = ("nb", "sv", "en")
EXACT = "exact"  # comment on a lyric that needs no repair

_CONFUSED = {
    **{c: "aåäâãā" for c in "aåäâãā"},
    **{c: "oöøōóô" for c in "oöøōóô"},
    **{c: "eëéēê" for c in "eëéēê"},
    "c": "co",
}
# Letters that none of the languages use: replace them even in unknown words.
_FOREIGN = {
    "nb": str.maketrans("âãāōôöēêäÂÃĀŌÔÖĒÊÄ", "åååøøøeeæÅÅÅØØØEEÆ"),
    "sv": str.maketrans("âãāōôøēêæÂÃĀŌÔØĒÊÆ", "åääöööeeäÅÄÄÖÖÖEEÄ"),
    "en": str.maketrans("âãāōôēêÂÃĀŌÔĒÊ", "aaaooeeAAAOOEE"),
}


def fix_words(musicxml: Path) -> int:
    """Repair a score in place. Returns the number of words changed."""
    tree = etree.parse(str(musicxml))
    words = list(lyric_words(tree.getroot()))
    texts = ["".join(e.text for e in word) for word in words]
    titles = tree.getroot().findall(".//work-title") + tree.getroot().findall(".//credit-words")
    # Without lyrics the titles have to tell the language.
    sample = texts or [w for element in titles for w in (element.text or "").split()]
    language = detect_language(sample)
    known = any(zipf_frequency(_letters(w), language) for w in sample)
    changed = 0
    for elements, text in zip(words, texts):
        if not all(_is_exact(e) for e in elements):
            changed += _rewrite(elements, text, language)
    for element in titles if known else []:
        if element.text:
            fixed = " ".join(correct(word, language) for word in element.text.split(" "))
            changed += fixed != element.text
            element.text = fixed
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)
    return changed


def _is_exact(text: etree._Element) -> bool:
    """Whether the lyric was taken from the PDF's own text."""
    return any(
        child.tag is etree.Comment and child.text.strip() == EXACT
        for child in text.getparent()
    )


def detect_language(words: list[str]) -> str:
    def score(language: str) -> float:
        return sum(zipf_frequency(_letters(word), language) for word in words)

    return max(LANGUAGES, key=score)


def correct(word: str, language: str) -> str:
    """The word with OCR mistakes repaired. Case and punctuation are kept."""
    letters = [i for i, c in enumerate(word) if c.isalpha()]
    plain = _letters(word)
    if not plain or len(plain) != len(letters):
        return word
    read = zipf_frequency(plain, language)
    best, best_frequency = plain, read
    if read < 2.5:
        spots = [i for i, c in enumerate(plain) if c in _CONFUSED]
        for count in (1, 2):
            for chosen in itertools.combinations(spots, count):
                for new in itertools.product(*(_CONFUSED[plain[i]] for i in chosen)):
                    candidate = list(plain)
                    for i, c in zip(chosen, new):
                        candidate[i] = c
                    candidate = "".join(candidate)
                    frequency = zipf_frequency(candidate, language)
                    if frequency > best_frequency:
                        best, best_frequency = candidate, frequency
    enough = best_frequency - read >= 2.5 or (read == 0 and best_frequency >= 1.5)
    if not enough:
        # A known word is left as it is: Nynorsk "fôr" is not "før".
        best = plain if read else plain.translate(_FOREIGN[language])
    result = list(word)
    for i, new in zip(letters, best):
        result[i] = new.upper() if word[i].isupper() else new
    return "".join(result)


def _letters(word: str) -> str:
    return "".join(c for c in word.lower() if c.isalpha())


def lyric_words(root: etree._Element) -> Iterator[list[etree._Element]]:
    """The <text> elements of each word, per part and verse."""
    for part in root.findall("part"):
        verses: dict[str, list] = {}
        for lyric in part.iter("lyric"):
            text = lyric.find("text")
            if text is None or not text.text:
                continue
            pending = verses.setdefault(lyric.get("number", "1"), [])
            kind = lyric.findtext("syllabic", "single")
            if kind in ("single", "begin") and pending:
                yield pending[:]  # a word whose end was never read
                pending.clear()
            pending.append(text)
            if kind in ("single", "end"):
                yield pending[:]
                pending.clear()
        yield from (pending for pending in verses.values() if pending)


def _rewrite(elements: list[etree._Element], word: str, language: str) -> bool:
    fixed = correct(word, language)
    if fixed == word:
        return False
    start = 0
    for element in elements:
        end = start + len(element.text)
        element.text = fixed[start:end]
        start = end
    return True

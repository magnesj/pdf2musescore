"""Take the text of a digital PDF from the file itself instead of from OCR.

Pages that are pictures of a page (scans) are left to the OCR: their text layer,
if any, is somebody else's OCR.
"""

import json
import re
import unicodedata
from pathlib import Path

import pymupdf

# Below this many letters a page has no real text layer.
_MIN_LETTERS = 40
# Some of these put their symbols on ordinary letters, such as "æ".
_MUSIC_FONTS = re.compile(
    r"(?i)(emmentaler|feta|bravura|gonville|petrucci|sonata|maestro|(leland|opus|mscore)(?!.?text))"
)


def use_text_layer(pdf: Path, number: int, ocr: Path) -> bool:
    """Replace the words in an OCR result with those of PDF page `number`."""
    data = json.loads(ocr.read_text(encoding="utf-8"))
    width, height = data["size"]
    with pymupdf.open(pdf) as document:
        page = document[number - 1]
        if _is_picture(page):
            return False
        words, rect = _words(page), page.rect
        words += _hyphens(page, words)
    if sum(c.isalpha() for word in words for c in word[0]) < _MIN_LETTERS:
        return False
    scale = height / rect.height
    margin = (width - rect.width * scale) / 2
    data["words"] = [
        [text, int(x0 * scale + margin), int(y0 * scale), int(x1 * scale + margin), int(y1 * scale)]
        for text, x0, y0, x1, y1 in words
    ]
    data["exact"] = True
    ocr.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return True


def is_born_digital(page: pymupdf.Page) -> bool:
    """Whether the page has real text of its own."""
    return not _is_picture(page) and sum(c.isalpha() for c in page.get_text()) >= _MIN_LETTERS


def _is_picture(page: pymupdf.Page) -> bool:
    return any(
        abs(pymupdf.Rect(image["bbox"]) & page.rect) > 0.5 * abs(page.rect)
        for image in page.get_image_info()
    )


def _words(page: pymupdf.Page) -> list[tuple]:
    """Words split at spaces and at gaps: scores often place syllables without spaces."""
    words = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            word: list = []
            for span in line["spans"]:
                if _MUSIC_FONTS.search(span["font"]):
                    continue
                gap = 0.08 * span["size"]
                for char in span["chars"]:
                    c, (x0, _, x1, _) = char["c"], char["bbox"]
                    # Private-use characters are the music font.
                    skip = c.isspace() or "\ue000" <= c <= "\uf8ff" or not c.isprintable()
                    if word and (skip or x0 - word[-1][2] > gap):
                        words.append(_join(word))
                        word = []
                    if not skip:
                        # The baseline gives a tighter box than the font's full height.
                        base = char["origin"][1]
                        word.append((c, x0, x1, base - 0.75 * span["size"], base + 0.2 * span["size"]))
            if word:
                words.append(_join(word))
    return words


def _hyphens(page: pymupdf.Page, words: list[tuple]) -> list[tuple]:
    """Hyphens between syllables are often drawn as short lines, not typed."""
    found = []
    for drawing in page.get_drawings():
        line = drawing["rect"]
        if not (1 <= line.width <= 6 and line.height < 1):
            continue
        # Only in a line of text: ledger lines and the like are left alone.
        # Extender lines lie on the baseline, hyphens well above it.
        near = [w for w in words if w[2] < line.y0 < w[2] + 0.7 * (w[4] - w[2]) and w[1] - 150 < line.x0 < w[3] + 150]
        if near:
            top, bottom = min(w[2] for w in near), max(w[4] for w in near)
            found.append(("-", line.x0, top, line.x1, bottom))
    return found


def _join(chars: list) -> tuple:
    # Ligatures such as "fi" are one character in the file.
    text = "".join(c[0] for c in chars).replace("\u00b4", "'")
    return (
        unicodedata.normalize("NFKC", text),
        chars[0][1], min(c[3] for c in chars), chars[-1][2], max(c[4] for c in chars),
    )

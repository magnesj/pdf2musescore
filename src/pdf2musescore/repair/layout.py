"""Page size and title frame, taken from the PDF."""

import json
from pathlib import Path
from statistics import median

import pymupdf
from lxml import etree

from .lyrics import _CHORD, _rows

_A4 = (210.0, 297.0)
_LETTER = (215.9, 279.4)
_STAFF_MM, _STAFF_TENTHS = 7.0, 40.0  # the size when the scan does not tell
_MARGIN_MM = 10.0


def set_layout(musicxml: Path, pdf: Path, omr_dir: Path, keep_breaks: bool = False) -> None:
    tree = etree.parse(str(musicxml))
    root = tree.getroot()
    with pymupdf.open(pdf) as document:
        size = _page_size(document[0].rect)
    if not keep_breaks:
        # Forced breaks stop MuseScore from reflowing the music while it is edited.
        # The page numbers stay: the report uses them.
        for mark in root.iter("print"):
            mark.attrib.pop("new-system", None)
            mark.attrib.pop("new-page", None)
    staff = _staff_size(omr_dir, size[1])
    width, height = (round(mm / staff * _STAFF_TENTHS) for mm in size)

    for old in root.findall("defaults") + root.findall("credit"):
        root.remove(old)
    at = root.index(root.find("part-list"))
    defaults = etree.Element("defaults")
    scaling = etree.SubElement(defaults, "scaling")
    etree.SubElement(scaling, "millimeters").text = f"{staff:.2f}"
    etree.SubElement(scaling, "tenths").text = f"{_STAFF_TENTHS:g}"
    layout = etree.SubElement(defaults, "page-layout")
    etree.SubElement(layout, "page-height").text = str(height)
    etree.SubElement(layout, "page-width").text = str(width)
    margins = etree.SubElement(layout, "page-margins", type="both")
    for side in ("left", "right", "top", "bottom"):
        etree.SubElement(margins, f"{side}-margin").text = str(round(_MARGIN_MM / staff * _STAFF_TENTHS))
    root.insert(at, defaults)

    title = root.findtext(".//work-title")
    if title and all(_CHORD.fullmatch(word) for word in title.split()):
        # homr took a row of chord symbols for the title.
        title = root.find(".//work-title").text = pdf.stem
    composer = _composer(omr_dir)
    credits = [(title, "title", width / 2, "center"), (composer, "composer", width * 0.94, "right")]
    for offset, (text, kind, x, justify) in enumerate(c for c in credits if c[0]):
        credit = etree.Element("credit", page="1")
        etree.SubElement(credit, "credit-type").text = kind
        words = etree.SubElement(credit, "credit-words", {
            "default-x": str(round(x)),
            "default-y": str(height - 80 - 90 * offset),
            "justify": justify,
            "valign": "top",
            "font-size": "20" if kind == "title" else "10",
        })
        words.text = text
        root.insert(at + 1 + offset, credit)
    tree.write(str(musicxml), encoding="utf-8", xml_declaration=True)


def _page_size(rect) -> tuple[float, float]:
    """A4 or Letter, whichever has the closer shape; upright."""
    shape = max(rect.width, rect.height) / min(rect.width, rect.height)
    return min((_A4, _LETTER), key=lambda size: abs(size[1] / size[0] - shape))


def _staff_size(omr_dir: Path, page_mm: float) -> float:
    """The height of a staff in the original, in millimetres."""
    shares = []
    for heads in (omr_dir / "homr").glob("page-*.heads.json"):
        ocr = heads.with_name(heads.name.replace(".heads.", ".ocr."))
        if ocr.is_file():
            height = json.loads(ocr.read_text(encoding="utf-8"))["size"][1]
            for staff in json.loads(heads.read_text(encoding="utf-8")):
                if len(staff["lines"]) == 5:
                    shares.append((staff["lines"][-1] - staff["lines"][0]) / height)
    if not shares:
        return _STAFF_MM
    # A little under the original: MuseScore needs more room than an engraver.
    return min(7.5, max(4.0, 0.95 * median(shares) * page_mm))


def _composer(omr_dir: Path) -> str:
    """The lines at the top right of the first page, above the music."""
    ocr = omr_dir / "homr" / "page-001.ocr.json"
    heads = omr_dir / "homr" / "page-001.heads.json"
    if not ocr.is_file() or not heads.is_file():
        return ""
    data = json.loads(ocr.read_text(encoding="utf-8"))
    staves = json.loads(heads.read_text(encoding="utf-8"))
    if not staves:
        return ""
    width, _ = data["size"]
    spacing = staves[0]["lines"][-1] - staves[0]["lines"][0]
    top = min(s["lines"][0] for s in staves) - 1.5 * spacing
    lines = []
    for row in _rows([w for w in data["words"] if w[4] < top]):
        # A centred line can reach into the right half: cut at wide gaps and keep
        # the pieces that start there.
        pieces: list[list] = []
        for word in sorted(row, key=lambda w: w[1]):
            if pieces and word[1] - pieces[-1][-1][3] < 2 * (word[4] - word[2]):
                pieces[-1].append(word)
            else:
                pieces.append([word])
        right = [w for piece in pieces if piece[0][1] > 0.55 * width for w in piece]
        lines.append(" ".join(w[0] for w in right))
    return "\n".join(line for line in lines if _is_name(line))[:200]


def _is_name(line: str) -> bool:
    capitals = [w for w in line.split() if w[:1].isupper() and len(w) > 1]
    return len(capitals) >= 2 and not any(c in line for c in "=♩")

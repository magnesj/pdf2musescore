"""An HTML page showing what to check, next to the original scan (milestone M8)."""

import base64
import html
import json
import re
from pathlib import Path
from statistics import median

import pymupdf
from lxml import etree

from .flags import Flag

_STYLE = """
body { font: 15px sans-serif; max-width: 1100px; margin: 2em auto; padding: 0 1em; }
img { max-width: 100%; border: 1px solid #ccc; }
.page { display: flex; gap: 1.5em; align-items: flex-start; border-top: 2px solid #333; padding-top: 1em; }
.page > img { width: 40%; }
.flags { flex: 1; }
.bar { margin-bottom: 1.2em; }
"""


def write_report(target: Path, pdf: Path, musicxml: Path, flags: list[Flag], warnings: list[str], omr_dir: Path) -> None:
    places = _bar_places(musicxml)
    heights = {}
    for file in (omr_dir / "homr").glob("page-*.ocr.json"):
        heights[int(file.name[5:8])] = json.loads(file.read_text(encoding="utf-8"))["size"][1]

    by_bar: dict[int, list[Flag]] = {}
    for flag in flags:
        by_bar.setdefault(flag.measure, []).append(flag)

    body = [f"<h1>{html.escape(pdf.stem)}</h1>"]
    body.append(f"<p>{len(by_bar)} bars to check.</p>")
    body.append("<ul>" + "".join(f"<li>{html.escape(w)}</li>" for w in warnings) + "</ul>")

    with pymupdf.open(pdf) as document:
        for number, page in enumerate(document, 1):
            bars = [bar for bar in sorted(by_bar) if places.get(bar, (None,))[0] == number]
            items = []
            for bar in bars:
                reasons = "".join(
                    f"<li>{html.escape(f.part)}: {html.escape(f.reason)}</li>" for f in by_bar[bar]
                )
                crop = _crop(page, places[bar][1], heights.get(number))
                items.append(f"<div class='bar'><b>Bar {bar}</b><ul>{reasons}</ul>{crop}</div>")
            body.append(
                f"<h2>Page {number}</h2><div class='page'>{_image(page, 80)}"
                f"<div class='flags'>{''.join(items) or 'Nothing flagged.'}</div></div>"
            )
    rest = [f for bar in sorted(by_bar) if bar not in places for f in by_bar[bar]]
    if rest:
        lines = "".join(
            f"<li>Bar {f.measure}, {html.escape(f.part)}: {html.escape(f.reason)}</li>" for f in rest
        )
        body.append(f"<h2>Page unknown</h2><ul>{lines}</ul>")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"<!DOCTYPE html><meta charset='utf-8'><title>{html.escape(pdf.stem)}</title>"
        f"<style>{_STYLE}</style>{''.join(body)}",
        encoding="utf-8",
    )


def _bar_places(musicxml: Path) -> dict[int, tuple[int, list[float]]]:
    """For each bar: its page and the heights of its notes on the page image."""
    root = etree.parse(str(musicxml)).getroot()
    places: dict[int, tuple[int, list[float]]] = {}
    for part in root.findall("part"):
        if int(part.findtext(".//staves") or 1) > 1:
            continue
        page = None
        for number, measure in enumerate(part.findall("measure"), 1):
            mark = measure.find("print[@page-number]")
            if mark is not None:
                page = int(mark.get("page-number"))
            if page is None:
                continue
            found = places.setdefault(number, (page, []))
            for comment in measure.iter(etree.Comment):
                if position := re.search(r"imgpos: -?\d+, (-?\d+)", comment.text):
                    found[1].append(float(position[1]))
    return places


def _image(page: pymupdf.Page, dpi: int, clip=None) -> str:
    data = page.get_pixmap(dpi=dpi, clip=clip).tobytes("jpeg", jpg_quality=70)
    return f"<img src='data:image/jpeg;base64,{base64.b64encode(data).decode()}'>"


def _crop(page: pymupdf.Page, heights: list[float], image_height: int | None) -> str:
    """The strip of the page that holds a bar's system."""
    if not heights or not image_height:
        return ""
    scale = page.rect.height / image_height
    margin = 0.04 * page.rect.height
    top = max(0, min(heights) * scale - margin)
    bottom = min(page.rect.height, max(heights) * scale + margin)
    if bottom - top > 0.4 * page.rect.height:  # parts far apart: keep to the middle
        middle = median(heights) * scale
        top, bottom = middle - 0.1 * page.rect.height, middle + 0.1 * page.rect.height
    return _image(page, 90, pymupdf.Rect(0, top, page.rect.width, bottom))

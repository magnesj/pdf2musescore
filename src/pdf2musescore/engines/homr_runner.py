"""Runs inside the homr environment: homr's CLI, but keeping one file per page.

The text on each page is also read, for lyrics, and saved as <image>.ocr.json.
The noteheads homr finds are saved as <image>.heads.json: the MusicXML only has
rough positions.

homr joins pages by part position and drops any extra part on a later page, so
its joining step is replaced here. Works with homr 1.0.0.

Prints one "@page <number> ok|empty|failed <detail>" line per page.
"""

import json
import sys
import xml.etree.ElementTree as ET

import cv2
import homr.main as homr_main
from homr import staff_parsing
from rapidocr import RapidOCR

# The defaults shrink large pages and miss faint lines of lyrics.
OCR_PARAMS = {
    "Global.max_side_len": 3600,
    "Det.limit_side_len": 1600,
    "Det.limit_type": "max",
    "Det.thresh": 0.2,
    "Det.box_thresh": 0.3,
}


def boxes(result, dy=0):
    """The words of an OCR result as [text, x0, y0, x1, y1]."""
    words = []
    for line, confidence in zip(result.word_results or (), result.scores or ()):
        if confidence < 0.6:
            continue
        for text, _, box in line:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            words.append([text, *map(int, (min(xs), min(ys) + dy, max(xs), max(ys) + dy))])
    return words


def above_systems(ocr, image):
    """Read the strip above each system again.

    Small marks such as "To Coda" are missed when the whole page is read at once.
    """
    try:
        with open(image + ".heads.json", encoding="utf-8") as stream:
            staves = sorted(json.load(stream), key=lambda s: s["lines"][0])
    except FileNotFoundError:
        return []
    page, words, first = cv2.imread(image), [], True
    for staff in staves:
        top, bottom = staff["lines"][0], staff["lines"][-1]
        if first:
            start = max(0, int(top - 2.5 * (bottom - top)))
            if top > start:
                words += boxes(ocr(page[start:top], return_word_box=True), start)
        first = len(staff["lines"]) > 5  # a piano's two staves end a system
    return words


def read_text(ocr, image_path):
    """Save the page's words, and those found above the systems."""
    words = boxes(ocr(image_path, return_word_box=True))
    height, width = cv2.imread(image_path).shape[:2]
    found = {"size": [width, height], "words": words, "above": above_systems(ocr, image_path)}
    with open(image_path + ".ocr.json", "w", encoding="utf-8") as stream:
        json.dump(found, stream, ensure_ascii=False)


# homr gives up on a whole page when its systems do not fit each other, and then
# reads every staff as one part. Margins at the sides (as a share of the width)
# shrink the staves a little, which often finds a staff that was missed.
MARGINS = (0.1, 0.2)
layout = {"failed": False, "align_bottom": False, "aligned": False}
_assign_parts = staff_parsing._assign_parts
_detect_staffs = getattr(homr_main, "detect_staffs_in_image", None)


def detect_staffs(image_path, config):
    """homr's staff detection, also saving where each staff and notehead is."""
    result = _detect_staffs(image_path, config)
    systems, to_input_image = result[0], result[-1]
    staffs = []
    for staff in (staff for system in systems for staff in system.staffs):
        middle = staff.grid[len(staff.grid) // 2]
        notes = []
        for note in staff.get_notes():
            x, y = to_input_image(note.center)
            notes.append([round(float(x)), round(float(y)), int(note.position)])
        lines = [round(float(to_input_image((middle.x, y))[1])) for y in middle.y]
        staffs.append({"lines": lines, "notes": notes})
    with open(image_path + ".heads.json", "w", encoding="utf-8") as stream:
        json.dump(staffs, stream)
    return result


def assign_from_bottom(systems):
    """Parts per system, taking it that extra staves are above, as a descant is.

    A system with a single singing staff is the exception: that is the melody,
    so it goes to the top.
    """
    layouts = [tuple(staff.is_grandstaff for staff in row.staffs) for row in systems]
    largest = max(layouts, key=len)
    result = []
    for row in layouts:
        first = len(largest) - len(row)
        if largest[first:] != row:
            return None
        slots = list(range(first, len(largest)))
        singers = row.count(False)
        if singers == 1 and largest.count(False) > 1 and not largest[0]:
            slots[0] = 0
        result.append(tuple(slots))
    return result


def assign_parts(systems):
    result = _assign_parts(systems)
    if result is None:
        layout["failed"] = True
        if layout["align_bottom"]:
            result = assign_from_bottom(systems)
            layout["aligned"] = result is not None
    return result


def with_margins(image_path, share):
    image = cv2.imread(image_path)
    margin = int(share * image.shape[1])
    padded = cv2.copyMakeBorder(
        image, 0, 0, margin, margin, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )
    path = f"{image_path[:-4]}_pad{int(share * 100)}.png"
    cv2.imwrite(path, padded)
    return path


def read_page(number, image, config, xml_args, times):
    """Transcribe one page. Returns the image that was used and the XML path."""

    def attempt(source, align_bottom):
        layout.update(failed=False, align_bottom=align_bottom, aligned=False)
        return homr_main.process_image(source, config, xml_args, times)

    path = attempt(image, False)
    if not layout["failed"]:
        return image, path
    for share in MARGINS:
        padded = with_margins(image, share)
        try:
            path = attempt(padded, False)
        except Exception as exc:
            print(f"@retry {number} failed {exc!r}", flush=True)
            continue
        if not layout["failed"]:
            return padded, path
    path = attempt(image, True)
    how = "aligned" if layout["aligned"] else "broken"
    print(f"@layout {number} {how}", flush=True)
    return image, path


def run_pages(images, config, xml_args):
    times = None  # each page continues in the previous page's time signature
    ocr = RapidOCR(params=OCR_PARAMS)
    for number, image in enumerate(images, 1):
        try:
            used, path = read_page(number, image, config, xml_args, times)
            times = homr_main.last_time_signatures(ET.parse(path).getroot())
            try:
                read_text(ocr, used)
            except Exception as exc:
                print(f"@text {number} failed {exc!r}", flush=True)
            print(f"@page {number} ok {path}", flush=True)
        except homr_main.NoStaffDetectedError:
            print(f"@page {number} empty", flush=True)
        except Exception as exc:  # one bad page must not lose the others
            print(f"@page {number} failed {exc!r}", flush=True)


if __name__ == "__main__":
    staff_parsing._assign_parts = assign_parts
    homr_main.detect_staffs_in_image = detect_staffs
    homr_main.run_homr = run_pages
    sys.argv = ["homr", *sys.argv[1:]]
    homr_main.main()

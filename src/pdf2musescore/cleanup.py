"""Clean scanned pages before recognition (pipeline step 2, milestone M3).

Each page is straightened and its paper evened out. Switched on with
"cleanup: true" in the configuration.
"""

from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .repair.textlayer import is_born_digital

_DPI = 300


def clean_pdf(source: Path, target: Path) -> None:
    """Write a PDF of the cleaned pages.

    Born-digital pages are copied as they are: they are clean already, and
    making pictures of them would lose their text.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(source) as document, pymupdf.open() as cleaned:
        for page in document:
            if is_born_digital(page):
                cleaned.insert_pdf(document, from_page=page.number, to_page=page.number)
                continue
            pixels = page.get_pixmap(dpi=_DPI, colorspace=pymupdf.csGRAY)
            image = np.frombuffer(pixels.samples, np.uint8).reshape(pixels.height, pixels.width)
            ok, data = cv2.imencode(".png", clean(image))
            assert ok
            new = cleaned.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, stream=data.tobytes())
        cleaned.save(target)


def clean(image: np.ndarray) -> np.ndarray:
    return straighten(flatten(image))


def flatten(image: np.ndarray) -> np.ndarray:
    """Divide by the paper's brightness, which removes shadows and yellowing."""
    small = cv2.resize(image, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    paper = cv2.medianBlur(cv2.dilate(small, np.ones((5, 5), np.uint8)), 21)
    paper = cv2.resize(paper, (image.shape[1], image.shape[0]))
    return cv2.divide(image, paper, scale=255)


def skew(image: np.ndarray, limit: float = 3.0, step: float = 0.1) -> float:
    """The turn, in degrees, that makes the staff lines level."""
    scale = min(1.0, 1000 / image.shape[1])
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]

    def sharpness(angle: float) -> float:
        # Level lines gather their ink in few rows.
        return float(np.var(_turn(ink, angle, 0).sum(axis=1, dtype=np.float64)))

    return max(np.arange(-limit, limit + step / 2, step), key=sharpness).item()


def straighten(image: np.ndarray) -> np.ndarray:
    angle = skew(image)
    return image if abs(angle) < 0.05 else _turn(image, angle, 255)


def _turn(image: np.ndarray, angle: float, border: int) -> np.ndarray:
    height, width = image.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(image, matrix, (width, height), borderValue=border)

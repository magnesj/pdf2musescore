"""Make a fake scan of a score, to get test pieces with exact references (M2).

The score is rendered by MuseScore and then damaged the way a photocopy and a
scanner damage a page: tilt, blur, uneven paper and specks. The same seed gives
the same scan.
"""

import tempfile
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .config import Config
from .mscz import MuseScoreError, run_musescore


def make_scan(score: Path, target: Path, config: Config, dpi: int = 200, seed: int = 0) -> int:
    """Write an image-only PDF of the score. Returns the number of pages."""
    random = np.random.default_rng(seed)
    with tempfile.TemporaryDirectory(prefix="pdf2mscz-") as temp:
        clean = Path(temp) / "clean.pdf"
        run = run_musescore(config, ["-o", str(clean), str(score)])
        if not clean.is_file():
            raise MuseScoreError(f"MuseScore could not render {score}\n{run.stdout[-1000:]}")
        with pymupdf.open(clean) as source, pymupdf.open() as scan:
            for page in source:
                pixels = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
                image = np.frombuffer(pixels.samples, np.uint8).reshape(pixels.height, pixels.width)
                ok, data = cv2.imencode(".jpg", damage(image, random), [cv2.IMWRITE_JPEG_QUALITY, 75])
                assert ok
                new = scan.new_page(width=page.rect.width, height=page.rect.height)
                new.insert_image(new.rect, stream=data.tobytes())
            target.parent.mkdir(parents=True, exist_ok=True)
            scan.save(target)
            return len(scan)


def damage(image: np.ndarray, random: np.random.Generator) -> np.ndarray:
    """A tilted, soft, unevenly lit and speckled copy of a gray page."""
    height, width = image.shape
    turn = cv2.getRotationMatrix2D((width / 2, height / 2), random.uniform(-1.0, 1.0), 1.0)
    out = cv2.warpAffine(image, turn, (width, height), borderValue=255)
    out = cv2.GaussianBlur(out, (3, 3), random.uniform(0.5, 1.0))
    # Darker towards one side, like a book held on the glass.
    shade = np.linspace(random.uniform(0.82, 0.95), 1.0, width)
    if random.random() < 0.5:
        shade = shade[::-1]
    out = out.astype(np.float32) * shade + random.normal(0, 8, out.shape)
    out[random.random(out.shape) < 0.0004] = 0
    return np.clip(out, 0, 255).astype(np.uint8)

"""homr wrapper (pipeline step 3). homr runs in its own environment.

Not named homr.py, which would shadow the homr package.
"""

import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from ..config import Config
from ..repair.join import join_pages
from ..repair.jumps import add_jumps
from ..repair.lyrics import add_lyrics
from ..repair.parts import read_labels, split_brace
from ..repair.textlayer import use_text_layer
from .base import OmrError, OmrResult

RUNNER = Path(__file__).with_name("homr_runner.py")

_CPU_FALLBACK = (
    "running on the CPU instead",
    "Going on without GPU support",
    "falling back to CPU",
    "trying to load model on the GPU",
)


def _is_brace(musicxml: Path) -> bool:
    """Whether a page holds one two-staff part and nothing else."""
    parts = ET.parse(musicxml).getroot().findall("part")
    return len(parts) == 1 and parts[0].findtext(".//staves") == "2"


class HomrEngine:
    name = "homr"

    def __init__(self, config: Config):
        self.config = config

    def version(self) -> str:
        return self.probe()[0]

    def probe(self) -> tuple[str, list[str]]:
        """homr version and the ONNX Runtime providers in its environment."""
        code = (
            "import importlib.metadata as m, onnxruntime as o;"
            "print(m.version('homr'));print(*o.get_available_providers())"
        )
        run = self._run(["-c", code], timeout=120)
        if run.returncode != 0:
            raise OmrError(f"homr is not usable:\n{run.stdout[-1000:]}")
        version, providers = run.stdout.strip().splitlines()[-2:]
        return version, providers.split()

    def transcribe(self, source: Path, out_dir: Path, language: str) -> OmrResult:
        """language is unused: the OCR for lyrics covers Latin letters in one model."""
        pages_dir = out_dir / "homr"
        shutil.rmtree(pages_dir, ignore_errors=True)
        pages_dir.mkdir(parents=True)
        log = out_dir / "homr.log"

        # homr writes next to its input, and OpenCV on Windows cannot write to
        # paths with letters such as å, so work in a temporary folder.
        with tempfile.TemporaryDirectory(prefix="pdf2mscz-") as temp:
            book = Path(temp) / "book.pdf"
            shutil.copy2(source, book)
            try:
                run = self._run(
                    [str(RUNNER), "--gpu", self.config.homr_gpu, str(book)],
                    timeout=self.config.homr_timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise OmrError(f"homr did not finish within {exc.timeout} s") from exc
            log.write_text(run.stdout, encoding="utf-8")

            pages, warnings, lyrics, from_pdf = [], [], 0, 0
            for number, status, detail in re.findall(
                r"^@page (\d+) (ok|empty|failed) ?(.*)$", run.stdout, re.MULTILINE
            ):
                if status == "ok":
                    kept = pages_dir / f"page-{int(number):03}.musicxml"
                    shutil.copy2(detail.strip(), kept)
                    # The OCR result is named after the page image.
                    text = Path(detail.strip()).with_suffix(".png.ocr.json")
                    if text.is_file():
                        shutil.copy2(text, kept.with_suffix(".ocr.json"))
                        heads = Path(detail.strip()).with_suffix(".png.heads.json")
                        if heads.is_file():
                            shutil.copy2(heads, kept.with_suffix(".heads.json"))
                    else:
                        warnings.append(f"Page {number}: the text could not be read, no lyrics")
                    pages.append((int(number), kept))
                elif status == "empty":
                    warnings.append(f"Page {number}: no staves found, skipped")
                else:
                    warnings.append(
                        f"PAGE {number} IS MISSING from the score: homr failed ({detail})"
                    )

        # Only once all pages are read is it known whether anyone but a "piano" plays.
        if pages and all(_is_brace(kept) for _, kept in pages):
            for _, kept in pages:
                split_brace(kept)
            warnings.append("Two braced staves were taken as two singing parts, not as piano")
        for number, kept in pages:
            text = kept.with_suffix(".ocr.json")
            if not text.is_file():
                continue
            from_pdf += use_text_layer(source, number, text)
            lyrics += add_lyrics(kept, text, kept.with_suffix(".heads.json"))
            read_labels(kept, text, kept.with_suffix(".heads.json"))

        for number, how in re.findall(r"^@layout (\d+) (\w+)", run.stdout, re.MULTILINE):
            warnings.append(
                f"Page {number}: systems have different staves, taken as extra staves "
                "on top: check which part the music went to"
                if how == "aligned"
                else f"CHECK PAGE {number}: homr could not tell the staves apart, "
                "parts are mixed up and measures repeated"
            )

        if not pages:
            raise OmrError(
                f"homr produced no MusicXML (exit code {run.returncode}). See {log}"
            )
        if self.config.homr_gpu != "no" and any(m in run.stdout for m in _CPU_FALLBACK):
            warnings.append("homr could not use the GPU and ran on the CPU")

        target = out_dir / f"{source.stem}.musicxml"
        warnings += join_pages(pages, target)
        warnings += add_jumps(target, [kept for _, kept in pages])
        how = "read by OCR" if not from_pdf else "read from the PDF and OCR"
        if from_pdf == len(pages):
            how = "read from the PDF's text"
        warnings.append(f"{lyrics} syllables were {how} and placed by position: check them")
        return OmrResult(musicxml=[target], project=None, log=log, warnings=warnings)

    def _run(self, args: list[str], timeout: int) -> subprocess.CompletedProcess:
        if not self.config.homr_python.is_file():
            raise OmrError(
                f"homr is not installed: {self.config.homr_python} is missing. "
                "Run scripts/setup-homr.ps1"
            )
        return subprocess.run(
            [str(self.config.homr_python), "-I", "-X", "utf8", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

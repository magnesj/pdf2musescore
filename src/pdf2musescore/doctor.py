"""Check that the external tools and OCR language files are usable."""

import struct
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .engines.audiveris import AudiverisEngine
from .engines.homr_engine import HomrEngine

# Position of "inttemp", part of the legacy recognizer, in a traineddata file.
_LEGACY_ENTRY = 3


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def has_legacy_model(traineddata: Path) -> bool:
    """Audiveris needs the legacy Tesseract model; LSTM-only files lack it.

    The file starts with an int32 entry count, then one int64 offset per entry
    (-1 when the entry is absent).
    """
    with traineddata.open("rb") as stream:
        header = stream.read(4 + 8 * (_LEGACY_ENTRY + 1))
    if len(header) < 4 + 8 * (_LEGACY_ENTRY + 1):
        return False
    (count,) = struct.unpack_from("<i", header)
    (offset,) = struct.unpack_from("<q", header, 4 + 8 * _LEGACY_ENTRY)
    return count > _LEGACY_ENTRY and offset >= 0


def run_checks(config: Config) -> list[Check]:
    checks = []
    try:
        version, providers = HomrEngine(config).probe()
        gpu = "CUDAExecutionProvider" in providers
        checks.append(Check("homr", True, f"{version} at {config.homr_python}"))
        if config.homr_gpu != "no":
            detail = "CUDA available" if gpu else "no CUDA, homr will run on the CPU"
            checks.append(Check("homr GPU", gpu, detail))
    except Exception as exc:
        checks.append(Check("homr", False, str(exc)))

    # Audiveris and its language files are only needed when it is the engine.
    needed = config.engine == AudiverisEngine.name
    try:
        version = AudiverisEngine(config).version()
        checks.append(Check("Audiveris", True, f"{version} at {config.audiveris}", needed))
    except Exception as exc:
        checks.append(Check("Audiveris", False, str(exc), needed))

    checks.append(
        Check("MuseScore", config.musescore.is_file(), str(config.musescore))
    )

    for language in config.required_languages:
        path = config.tessdata / f"{language}.traineddata"
        if not path.is_file():
            checks.append(Check(f"tessdata {language}", False, f"missing: {path}", needed))
        elif not has_legacy_model(path):
            checks.append(
                Check(
                    f"tessdata {language}",
                    False,
                    "no legacy model, get it from tesseract-ocr/tessdata",
                    needed,
                )
            )
        else:
            checks.append(Check(f"tessdata {language}", True, str(path), needed))
    return checks

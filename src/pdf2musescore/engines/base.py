"""OMR engine interface, so other engines can be swapped in later."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


class OmrError(RuntimeError):
    pass


@dataclass
class OmrResult:
    musicxml: list[Path]  # one per movement, in order
    project: Path | None  # engine project file, for manual fixes
    log: Path
    warnings: list[str] = field(default_factory=list)


class OmrEngine(Protocol):
    name: str

    def version(self) -> str: ...

    def transcribe(self, source: Path, out_dir: Path, language: str) -> OmrResult: ...

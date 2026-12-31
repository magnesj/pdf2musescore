"""Headless Audiveris wrapper (pipeline step 3)."""

import re
import subprocess
from pathlib import Path

import pymupdf

from ..config import Config
from .base import OmrError, OmrResult

_CONSTANT_PREFIX = "org.audiveris.omr."


class AudiverisEngine:
    name = "audiveris"

    def __init__(self, config: Config):
        self.config = config

    def version(self) -> str:
        output = self._run(["-batch", "-version"], timeout=120).stdout
        match = re.search(r"Version:\s*(\S+)", output)
        if not match:
            raise OmrError(f"Could not read the Audiveris version from:\n{output}")
        return match.group(1)

    def command(
        self,
        source: Path,
        out_dir: Path,
        language: str,
        sheets: list[int] | None = None,
    ) -> list[str]:
        constants = {"text.Language.defaultSpecification": language}
        for name, enabled in self.config.switches.items():
            constants[f"sheet.ProcessingSwitches.{name}"] = str(enabled).lower()

        args = ["-batch", "-transcribe", "-export"]
        for key, value in constants.items():
            args += ["-constant", f"{_CONSTANT_PREFIX}{key}={value}"]
        if sheets:
            args += ["-sheets", *map(str, sheets)]
        return args + ["-output", str(out_dir), "--", str(source)]

    def transcribe(self, source: Path, out_dir: Path, language: str) -> OmrResult:
        out_dir.mkdir(parents=True, exist_ok=True)
        # Remove earlier exports, so a failed run cannot pass off stale results.
        for stale in out_dir.glob("*.mxl"):
            stale.unlink()

        log = out_dir / "audiveris.log"
        log.write_text("", encoding="utf-8")
        sheets, dropped = None, []
        while True:
            try:
                run = self._run(
                    self.command(source, out_dir, language, sheets),
                    timeout=self.config.audiveris_timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise OmrError(
                    f"Audiveris did not finish within {exc.timeout} s"
                ) from exc
            with log.open("a", encoding="utf-8") as stream:
                stream.write(run.stdout)

            exports = sorted(out_dir.glob("*.mxl"), key=_natural_key)
            if exports:
                break
            # One page that crashes Audiveris stops the whole book from being
            # exported, so run again without it.
            failed = failed_sheets(run.stdout)
            remaining = [
                n for n in sheets or _page_numbers(source) if n not in failed
            ]
            if not failed or not remaining or remaining == sheets:
                raise OmrError(
                    f"Audiveris produced no MusicXML (exit code {run.returncode}). "
                    f"See {log}"
                )
            sheets = remaining
            dropped += sorted(failed)
            for project in out_dir.glob("*.omr"):
                project.unlink()

        warnings = [line.strip() for line in run.stdout.splitlines() if "WARN" in line]
        if run.returncode != 0:
            warnings.insert(0, f"Audiveris exit code {run.returncode}")
        for number in sorted(dropped, reverse=True):
            warnings.insert(
                0,
                f"PAGE {number} IS MISSING from the score: Audiveris crashed on it",
            )
        project = next(iter(out_dir.glob("*.omr")), None)
        return OmrResult(musicxml=exports, project=project, log=log, warnings=warnings)

    def _run(self, args: list[str], timeout: int) -> subprocess.CompletedProcess:
        if not self.config.audiveris.is_file():
            raise OmrError(f"Audiveris not found: {self.config.audiveris}")
        return subprocess.run(
            [str(self.config.audiveris), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )


def failed_sheets(output: str) -> set[int]:
    """Page numbers Audiveris reported as crashed."""
    pattern = r"\[[^\]\n]*#(\d+)\][^\n]*Error processing stub"
    return {int(n) for n in re.findall(pattern, output)}


def _page_numbers(source: Path) -> list[int]:
    with pymupdf.open(source) as document:
        return list(range(1, document.page_count + 1))


def _natural_key(path: Path) -> list:
    """Sort mvt2 before mvt10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.name)]

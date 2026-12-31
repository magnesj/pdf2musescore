"""MusicXML -> .mscz with the MuseScore CLI (pipeline step 6, without fix-ups yet)."""

import hashlib
import subprocess
from pathlib import Path

from .config import Config


class MuseScoreError(RuntimeError):
    pass


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def choose_target(target: Path, built_hash: str | None) -> Path:
    """Never overwrite a score that changed since this tool built it.

    A file with no recorded hash is also treated as hand-edited.
    """
    if not target.exists() or file_hash(target) == built_hash:
        return target
    return target.with_name(f"{target.stem}.rebuilt{target.suffix}")


_HIDE_EMPTY = Path(__file__).with_name("hide_empty_staves.mss")


def build_mscz(musicxml: Path, target: Path, config: Config, hide_empty: bool = False) -> list[str]:
    """Convert and re-open the result. Returns warnings."""
    target.parent.mkdir(parents=True, exist_ok=True)
    # Convert to a temporary name, so a failure leaves any earlier score alone.
    partial = target.with_name(f"{target.stem}.partial.mscz")
    partial.unlink(missing_ok=True)

    warnings = []
    style = ["-S", str(_HIDE_EMPTY)] if hide_empty else []
    run = run_musescore(config, [*style, "-o", str(partial), str(musicxml)])
    if run.returncode != 0 or not partial.is_file():
        # -f makes MuseScore accept a score it considers corrupted.
        run = run_musescore(config, ["-f", *style, "-o", str(partial), str(musicxml)])
        if run.returncode != 0 or not partial.is_file():
            partial.unlink(missing_ok=True)
            raise MuseScoreError(
                f"MuseScore could not convert {musicxml} (exit code {run.returncode})\n"
                f"{run.stdout[-2000:]}"
            )
        warnings.append(f"{target.name}: MuseScore needed -f, the score has errors")

    check = run_musescore(config, ["--score-meta", str(partial)])
    if check.returncode != 0:
        warnings.append(f"{target.name}: MuseScore could not re-open it cleanly")

    partial.replace(target)
    return warnings


def run_musescore(config: Config, args: list[str]) -> subprocess.CompletedProcess:
    if not config.musescore.is_file():
        raise MuseScoreError(f"MuseScore not found: {config.musescore}")
    try:
        return subprocess.run(
            [str(config.musescore), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=config.musescore_timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise MuseScoreError(f"MuseScore did not finish within {exc.timeout} s") from exc

"""Run the pipeline for one PDF. So far: OMR engine, then a raw .mscz."""

import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .check import check
from .cleanup import clean_pdf
from .compare import check_bar_numbers
from .config import Config
from .engines.audiveris import AudiverisEngine
from .engines.base import OmrEngine
from .engines.homr_engine import HomrEngine
from .flags import Flag
from .mscz import build_mscz, choose_target, file_hash
from .repair.jumps import set_jumps
from .repair.layout import set_layout
from .repair.parts import finish_parts
from .repair.ranges import clear_range_bar
from .repair.rhythm import fix_rhythm
from .repair.tempo import read_tempo, set_tempo
from .repair.words import fix_words
from .report import write_report


ENGINES = {engine.name: engine for engine in (HomrEngine, AudiverisEngine)}


@dataclass
class ConvertResult:
    scores: list[Path]
    musicxml: list[Path]
    warnings: list[str]
    manifest: Path
    flags: list[Flag]
    report: Path | None


def convert(
    pdf: Path,
    out_dir: Path,
    work_dir: Path,
    config: Config,
    language: str | None = None,
    engine: OmrEngine | None = None,
) -> ConvertResult:
    pdf = pdf.resolve()
    if not pdf.is_file():
        raise FileNotFoundError(pdf)
    engine = engine or ENGINES[config.engine](config)
    language = language or config.language
    name = pdf.stem
    work = (work_dir / name).resolve()
    out = out_dir.resolve()
    manifest_path = work / "manifest.json"
    previous = _read_manifest(manifest_path)
    _refuse_another_song(previous, pdf, work)
    origin = {"source": str(pdf), "source_hash": file_hash(pdf)}

    omr_dir = work / "omr"
    if engine.name == AudiverisEngine.name:
        _keep_edited_project(omr_dir, previous.get("project_hash"))

    started = time.monotonic()
    source = pdf
    if config.cleanup:
        source = work / "cleaned" / pdf.name  # the same name, so outputs are named alike
        clean_pdf(pdf, source)
    omr = engine.transcribe(source, omr_dir, language)
    warnings = list(omr.warnings)
    flags, bars, complete = [], 0, 0
    for musicxml in omr.musicxml:
        if musicxml.suffix == ".mxl":  # Audiveris output is left as it is
            continue
        finish_parts(musicxml)
        if clear_range_bar(musicxml):
            warnings.append("Bar 1 showed the voice ranges and was left as a rest")
        first = omr_dir / "homr" / "page-001.ocr.json"
        if tempo := read_tempo(first, first.with_name("page-001.heads.json")):
            if beat := set_tempo(musicxml, tempo):
                warnings.append(f"Tempo {tempo} was taken as {beat} a minute: check it")
        rhythm = fix_rhythm(musicxml)
        fix_words(musicxml)
        set_layout(musicxml, pdf, omr_dir, config.keep_breaks)
        flags += rhythm.flags + check(musicxml) + check_bar_numbers(musicxml, omr_dir)
        bars, complete = bars + rhythm.bars, complete + rhythm.complete
    if bars:
        warnings.append(
            f"{complete / bars:.0%} of bars had the right length, "
            f"{len(rhythm.flags)} were repaired: see the report"
        )

    built = dict(previous.get("scores", {}))
    scores = []
    for index, musicxml in enumerate(omr.musicxml, start=1):
        suffix = f".mvt{index}" if len(omr.musicxml) > 1 else ""
        wanted = out / f"{name}{suffix}.mscz"
        target = choose_target(wanted, built.get(wanted.name))
        if target != wanted:
            warnings.append(f"{wanted.name} was changed by hand, wrote {target.name}")
            target = choose_target(target, built.get(target.name))
            if target.name.endswith(".rebuilt.rebuilt.mscz"):
                raise FileExistsError(
                    f"Both {wanted.name} and its .rebuilt copy were changed by hand"
                )
        # The source hides a staff where it has nothing to do.
        hide = any("fewer staves" in w for w in omr.warnings)
        warnings += build_mscz(musicxml, target, config, hide_empty=hide)
        if musicxml.suffix != ".mxl":
            set_jumps(target)
        built[target.name] = file_hash(target)
        scores.append(target)
        # Saved at once: a later failure must not make this score look hand-edited.
        partial = {**previous, **origin, "scores": built}
        if omr.project:
            partial["project_hash"] = file_hash(omr.project)
        _write_manifest(manifest_path, partial)

    report = None
    if omr.musicxml[0].suffix != ".mxl":
        report = out / f"{name}.report.html"
        write_report(report, pdf, omr.musicxml[0], flags, warnings, omr_dir)

    manifest = {
        **origin,
        "engine": engine.name,
        "engine_version": engine.version(),
        "language": language,
        "seconds": round(time.monotonic() - started, 1),
        "musicxml": [str(p) for p in omr.musicxml],
        "project_hash": file_hash(omr.project)
        if omr.project
        else previous.get("project_hash"),
        "scores": built,
        "bars": bars,
        "complete_bars": complete,
        "flags": [[f.part, f.measure, f.reason] for f in flags],
        "warnings": warnings,
    }
    _write_manifest(manifest_path, manifest)
    return ConvertResult(scores, omr.musicxml, warnings, manifest_path, flags, report)


def _read_manifest(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


def _refuse_another_song(previous: dict, pdf: Path, work: Path) -> None:
    """Two PDFs with the same name would share a work folder and a score.

    A PDF that was only moved has the same content and is let through.
    """
    if "source" not in previous or Path(previous["source"]) == pdf:
        return
    built_from = previous.get("source_hash")
    old = Path(previous["source"])
    if not built_from and old.is_file():
        built_from = file_hash(old)
    if built_from != file_hash(pdf):
        raise FileExistsError(
            f"{work} was made from another PDF, {old}. Rename {pdf.name}, "
            "or choose other folders with --out and --work"
        )


def _keep_edited_project(omr_dir: Path, built_hash: str | None) -> None:
    """Copy aside an .omr file that may hold fixes made in the Audiveris GUI."""
    for project in omr_dir.glob("*.omr"):
        if file_hash(project) != built_hash:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            shutil.copy2(project, project.with_name(f"{project.name}.{stamp}.bak"))
        project.unlink()

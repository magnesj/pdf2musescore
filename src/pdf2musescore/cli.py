"""Command line interface: pdf2mscz."""

from dataclasses import replace
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from .check import check as run_check
from .config import load_config
from .corpus import format_results, run_corpus
from .doctor import run_checks
from .engines.base import OmrError
from .mscz import MuseScoreError
from .pipeline import convert as run_convert
from .synthetic import make_scan

app = typer.Typer(no_args_is_help=True, add_completion=False)

ConfigOption = Annotated[Path | None, typer.Option("--config", help="YAML config file")]


class Engine(StrEnum):
    homr = "homr"
    audiveris = "audiveris"


@app.command()
def doctor(config: ConfigOption = None) -> None:
    """Check homr, Audiveris, MuseScore and the OCR language files."""
    checks = run_checks(load_config(config))
    for check in checks:
        status = "ok" if check.ok else "FAIL" if check.required else "optional"
        typer.echo(f"[{status}] {check.name}: {check.detail}")
    if not all(check.ok for check in checks if check.required):
        raise typer.Exit(1)


@app.command()
def convert(
    pdf: Path,
    out: Annotated[Path, typer.Option("-o", "--out", help="Output folder")] = Path("out"),
    work: Annotated[Path, typer.Option(help="Folder for intermediate files")] = Path("work"),
    lang: Annotated[str | None, typer.Option(help="OCR languages, e.g. eng+nor")] = None,
    engine: Annotated[
        Engine | None,
        typer.Option(help="homr: better notes, no lyrics. audiveris: has lyrics"),
    ] = None,
    config: ConfigOption = None,
) -> None:
    """Convert a PDF score to .mscz."""
    try:
        settings = load_config(config)
        if engine:
            settings = replace(settings, engine=engine.value)
        result = run_convert(pdf, out, work, settings, language=lang)
    except (OmrError, MuseScoreError, FileNotFoundError, FileExistsError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    for path in result.scores:
        typer.echo(f"Score:    {path}")
    for path in result.musicxml:
        typer.echo(f"MusicXML: {path}")
    if result.report:
        typer.echo(f"Report:   {result.report} ({len(result.flags)} things to check)")
    typer.echo(f"Warnings: {len(result.warnings)} (see {result.manifest})")
    # Engine log lines stay in the manifest; problems with the score are shown.
    for warning in result.warnings:
        if not warning.startswith("WARN"):
            typer.echo(f"  ! {warning}")


@app.command()
def check(musicxml: Path) -> None:
    """List what looks wrong in a MusicXML score."""
    for flag in run_check(musicxml):
        typer.echo(f"Bar {flag.measure:>4}  {flag.part}: {flag.reason}")


@app.command()
def synth(
    score: Path,
    target: Path,
    dpi: int = 200,
    seed: int = 0,
    config: ConfigOption = None,
) -> None:
    """Make a fake scan of a score, for testing."""
    pages = make_scan(score, target, load_config(config), dpi=dpi, seed=seed)
    typer.echo(f"{target}: {pages} pages")


@app.command()
def score(
    corpus: Path = Path("tests/corpus/corpus.yaml"),
    work: Annotated[Path, typer.Option(help="Folder for results")] = Path("work/eval"),
    engine: Annotated[Engine | None, typer.Option()] = None,
    reuse: Annotated[bool, typer.Option(help="Score the last run again")] = False,
    config: ConfigOption = None,
) -> None:
    """Convert the test corpus and score it against the reference files."""
    settings = load_config(config)
    if engine:
        settings = replace(settings, engine=engine.value)
    typer.echo(format_results(run_corpus(corpus, work, settings, reuse=reuse)))

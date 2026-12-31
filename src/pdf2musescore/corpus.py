"""Convert every piece of a test corpus and score it (milestone M2).

The corpus file lists pieces:

    - name: My Song
      pdf: My Song scan.pdf        # relative to the corpus file
      reference: ref/my-song.mscz      # .mscz or MusicXML
      reference_parts: [0, 1]        # optional: vocal parts of the reference
      held_out: false                # optional: never used for tuning
"""

from pathlib import Path

import yaml

from .config import Config
from .evaluate import Score, evaluate
from .mscz import run_musescore
from .pipeline import convert


def run_corpus(corpus: Path, work: Path, config: Config, reuse: bool = False) -> list[tuple[dict, Score]]:
    """reuse scores the MusicXML of an earlier run without converting again."""
    base = corpus.resolve().parent
    work = work.resolve() / config.engine
    results = []
    for piece in yaml.safe_load(corpus.read_text(encoding="utf-8")):
        pdf = base / piece["pdf"]
        saved = work / "results" / f"{pdf.stem}.txt"
        if reuse and saved.is_file():
            outputs = [Path(p) for p in saved.read_text(encoding="utf-8").splitlines()]
        else:
            outputs = convert(pdf, work / "out", work, config).musicxml
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text("\n".join(map(str, outputs)), encoding="utf-8")

        reference = base / piece["reference"]
        if reference.suffix.lower() == ".mscz":
            exported = work / "reference" / f"{pdf.stem}.musicxml"
            exported.parent.mkdir(parents=True, exist_ok=True)
            run_musescore(config, ["-o", str(exported), str(reference)])
            reference = exported
        # Only the first movement is scored if the engine split the piece.
        results.append((piece, evaluate(reference, outputs[0], piece.get("reference_parts"))))
    return results


def format_results(results: list[tuple[dict, Score]]) -> str:
    def share(part: int, whole: int) -> str:
        return f"{part / whole:4.0%}" if whole else "   -"

    lines = [f"{'piece':32} {'notes':>6} {'measures':>9} {'lyrics':>7} {'on note':>8}"]
    for held_out in (False, True):
        group = [r for r in results if bool(r[0].get("held_out")) == held_out]
        if group and held_out:
            lines.append("held out:")
        for piece, score in group:
            lines.append(
                f"{piece['name'][:32]:32} {share(score.notes_right, score.notes):>6} "
                f"{f'{score.measures_out}/{score.measures}':>9} "
                f"{share(score.syllables_found, score.syllables):>7} "
                f"{share(score.syllables_on_note, score.syllables):>8}"
            )
    return "\n".join(lines)

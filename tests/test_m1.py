import struct
import subprocess
from pathlib import Path

import pymupdf
import pytest

from pdf2musescore import pipeline
from pdf2musescore.config import load_config
from pdf2musescore.doctor import has_legacy_model
from pdf2musescore.engines.audiveris import AudiverisEngine
from pdf2musescore.engines.base import OmrResult
from pdf2musescore.mscz import choose_target, file_hash


class FakeEngine:
    name = "audiveris"  # the engine whose project file is backed up

    def __init__(self, movements=1):
        self.movements = movements

    def version(self):
        return "0"

    def transcribe(self, source, out_dir, language):
        out_dir.mkdir(parents=True, exist_ok=True)
        exports = []
        for i in range(self.movements):
            path = out_dir / f"m{i}.mxl"
            path.write_bytes(b"xml")
            exports.append(path)
        project = out_dir / "book.omr"
        project.write_bytes(b"project")
        return OmrResult(exports, project, out_dir / "log")


@pytest.fixture
def run(tmp_path, monkeypatch):
    def fake_build(musicxml, target, config, hide_empty=False):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"built")
        return []

    monkeypatch.setattr(pipeline, "build_mscz", fake_build)
    pdf = tmp_path / "My Song.pdf"
    pdf.write_bytes(b"%PDF")

    def _run(movements=1):
        return pipeline.convert(
            pdf,
            tmp_path / "out",
            tmp_path / "work",
            load_config(),
            engine=FakeEngine(movements),
        )

    return _run


def test_command_sets_language_and_switches():
    args = AudiverisEngine(load_config()).command(
        Path("a.pdf"), Path("out"), "eng+nor"
    )
    assert "org.audiveris.omr.text.Language.defaultSpecification=eng+nor" in args
    assert "org.audiveris.omr.sheet.ProcessingSwitches.lyrics=true" in args
    assert args[-2:] == ["--", "a.pdf"]


def test_crashed_page_is_skipped_and_reported(tmp_path, monkeypatch):
    source = tmp_path / "book.pdf"
    with pymupdf.open() as document:
        for _ in range(3):
            document.new_page()
        document.save(source)
    engine = AudiverisEngine(load_config())
    calls = []

    def fake_run(args, timeout):
        calls.append(args)
        if len(calls) == 1:
            out = "WARN  [book#2]     Book 2044 | Error processing stub x\n"
            return subprocess.CompletedProcess(args, 1, out)
        (tmp_path / "omr" / "book.mxl").write_bytes(b"xml")
        return subprocess.CompletedProcess(args, 0, "")

    monkeypatch.setattr(engine, "_run", fake_run)
    result = engine.transcribe(source, tmp_path / "omr", "eng")
    assert calls[1][calls[1].index("-sheets") + 1 :][:2] == ["1", "3"]
    assert result.warnings[0].startswith("PAGE 2 IS MISSING")


def test_changed_score_is_not_overwritten(tmp_path):
    target = tmp_path / "a.mscz"
    assert choose_target(target, None) == target
    target.write_bytes(b"built")
    built = file_hash(target)
    assert choose_target(target, built) == target
    target.write_bytes(b"edited by hand")
    assert choose_target(target, built).name == "a.rebuilt.mscz"


def test_rerun_overwrites_own_output_but_keeps_hand_edits(run):
    first = run().scores[0]
    assert run().scores == [first]

    first.write_bytes(b"edited by hand")
    assert run().scores[0].name == "My Song.rebuilt.mscz"
    assert run().scores[0].name == "My Song.rebuilt.mscz"
    assert first.read_bytes() == b"edited by hand"


def test_one_score_per_movement(run):
    assert [p.name for p in run(movements=2).scores] == [
        "My Song.mvt1.mscz",
        "My Song.mvt2.mscz",
    ]


def test_edited_project_file_is_backed_up(run, tmp_path):
    run()
    omr_dir = tmp_path / "work" / "My Song" / "omr"
    run()
    assert not list(omr_dir.glob("*.bak"))

    (omr_dir / "book.omr").write_bytes(b"fixed in the GUI")
    run()
    [backup] = omr_dir.glob("*.bak")
    assert backup.read_bytes() == b"fixed in the GUI"


@pytest.mark.parametrize(("offset", "expected"), [(200, True), (-1, False)])
def test_legacy_model_detection(tmp_path, offset, expected):
    path = tmp_path / "x.traineddata"
    path.write_bytes(struct.pack("<i4q", 24, -1, -1, -1, offset))
    assert has_legacy_model(path) is expected

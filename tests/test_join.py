import subprocess
import xml.etree.ElementTree as ET

import pymupdf

from pdf2musescore.config import load_config
from pdf2musescore.engines.homr_engine import HomrEngine
from pdf2musescore.repair.join import join_pages


def part(part_id, sign, step, measures=1, staves=1, divisions=2):
    xml = f'<part id="{part_id}">'
    for number in range(1, measures + 1):
        xml += f'<measure number="{number}">'
        if number == 1:
            extra = "<staves>2</staves>" if staves == 2 else ""
            xml += (
                f"<attributes><divisions>{divisions}</divisions>"
                "<time><beats>2</beats><beat-type>4</beat-type></time>"
                f"{extra}<clef><sign>{sign}</sign></clef></attributes>"
            )
        xml += (
            f"<note><pitch><step>{step}</step><octave>4</octave></pitch>"
            f"<duration>{2 * divisions}</duration></note></measure>"
        )
    return xml + "</part>"


def page(path, *parts):
    names = "".join(
        f'<score-part id="P{i}"><part-name>V</part-name></score-part>'
        for i in range(1, len(parts) + 1)
    )
    path.write_text(
        f"<score-partwise><part-list>{names}</part-list>{''.join(parts)}</score-partwise>",
        encoding="utf-8",
    )
    return path


def steps(score):
    return [
        [m.findtext("note/pitch/step") or "-" for m in p.findall("measure")]
        for p in score.findall("part")
    ]


def test_parts_are_matched_by_kind_and_missing_staves_get_rests(tmp_path):
    # Page 1: one upper voice and piano. Page 2 adds a voice above and one below.
    one = page(
        tmp_path / "1.xml",
        part("P1", "G", "A", measures=2),
        part("P2", "G", "C", measures=2, staves=2),
    )
    two = page(
        tmp_path / "2.xml",
        part("P1", "G", "B"),
        part("P2", "G", "D"),
        part("P3", "F", "E"),
        part("P4", "G", "F", staves=2, divisions=4),
    )
    target = tmp_path / "out.musicxml"
    warnings = join_pages([(1, one), (2, two)], target)
    score = ET.parse(target).getroot()

    assert steps(score) == [
        ["-", "-", "B"],
        ["A", "A", "D"],
        ["-", "-", "E"],
        ["C", "C", "F"],
    ]
    assert [p.get("id") for p in score.iter("score-part")] == ["P1", "P2", "P3", "P4"]
    assert len(warnings) == 1 and warnings[0].startswith("Page 1")
    # A padded measure is as long as the real ones, and time is not restated.
    padded = score.find("part/measure")
    assert padded.findtext("note/duration") == "4"
    assert len(list(score.find("part").iter("time"))) == 1


def test_page_without_singers_is_called_out(tmp_path):
    one = page(tmp_path / "1.xml", part("P1", "G", "A"), part("P2", "G", "C", staves=2))
    two = page(tmp_path / "2.xml", part("P1", "G", "B", staves=2))
    [warning] = join_pages([(1, one), (2, two)], tmp_path / "out.musicxml")
    assert warning.startswith("CHECK PAGE 2")


def test_failed_homr_page_is_reported(tmp_path, monkeypatch):
    engine = HomrEngine(load_config())
    result_page = page(tmp_path / "book.musicxml", part("P1", "G", "A"))

    def fake_run(args, timeout):
        out = f"@page 1 ok {result_page}\n@page 2 failed boom\n"
        return subprocess.CompletedProcess(args, 0, out)

    monkeypatch.setattr(engine, "_run", fake_run)
    source = tmp_path / "Blåbær.pdf"
    with pymupdf.open() as document:
        document.new_page()
        document.save(source)
    result = engine.transcribe(source, tmp_path / "omr", "eng")

    assert any(w.startswith("PAGE 2 IS MISSING") for w in result.warnings)
    assert result.musicxml[0].name == "Blåbær.musicxml"

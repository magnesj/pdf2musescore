"""Regressions found in a review of the whole code base."""

import json
import shutil

import pymupdf
import pytest
from lxml import etree

from pdf2musescore import doctor, pipeline
from pdf2musescore.cleanup import clean_pdf
from pdf2musescore.config import load_config
from pdf2musescore.repair.join import join_pages
from pdf2musescore.repair.lyrics import add_lyrics
from pdf2musescore.repair.rhythm import fix_rhythm
from pdf2musescore.repair.textlayer import is_born_digital
from pdf2musescore.repair.words import correct, fix_words

from test_join import page, part, steps
from test_lyrics import note as placed_note
from test_m1 import FakeEngine
from test_rhythm import durations, note, score


def convert(tmp_path, pdf, engine=None):
    return pipeline.convert(
        pdf, tmp_path / "out", tmp_path / "work", load_config(), engine=engine or FakeEngine()
    )


@pytest.fixture
def built(monkeypatch):
    """Stands in for MuseScore. Names in the returned set fail to build."""
    failing: set[str] = set()

    def fake_build(musicxml, target, config, hide_empty=False):
        if target.name in failing:
            raise RuntimeError("MuseScore failed")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(musicxml.name.encode())
        return []

    monkeypatch.setattr(pipeline, "build_mscz", fake_build)
    return failing


def make_pdf(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_another_pdf_with_the_same_name_does_not_replace_the_score(tmp_path, built):
    first = make_pdf(tmp_path / "a" / "Sang.pdf", b"%PDF one")
    second = make_pdf(tmp_path / "b" / "Sang.pdf", b"%PDF two")
    convert(tmp_path, first)

    with pytest.raises(FileExistsError, match="another PDF"):
        convert(tmp_path, second)


def test_a_moved_pdf_is_still_the_same_song(tmp_path, built):
    first = make_pdf(tmp_path / "a" / "Sang.pdf", b"%PDF one")
    convert(tmp_path, first)
    moved = tmp_path / "Sang.pdf"
    shutil.move(first, moved)

    assert [s.name for s in convert(tmp_path, moved).scores] == ["Sang.mscz"]


def test_a_score_built_before_a_failure_is_not_taken_as_edited(tmp_path, built):
    pdf = make_pdf(tmp_path / "Sang.pdf", b"%PDF")
    built.add("Sang.mvt2.mscz")
    with pytest.raises(RuntimeError):
        convert(tmp_path, pdf, FakeEngine(movements=2))
    built.clear()

    result = convert(tmp_path, pdf, FakeEngine(movements=2))

    assert [s.name for s in result.scores] == ["Sang.mvt1.mscz", "Sang.mvt2.mscz"]


@pytest.mark.parametrize(
    "full",
    [
        # S, A, T and B each on their own staff.
        [("G", "A"), ("G", "C"), ("F", "D"), ("F", "E")],
        # S, A and B, told by the label of the second staff.
        [("G", "A"), ("G", "C", "Alto"), ("F", "E")],
    ],
)
def test_a_lone_melody_goes_to_soprano(tmp_path, full):
    parts = [part(f"P{i}", sign, step) for i, (sign, step, *_) in enumerate(full, 1)]
    one = page(tmp_path / "1.xml", *parts)
    for i, (*_, label) in enumerate(full, 1):
        if label == "Alto":
            text = one.read_text(encoding="utf-8")
            one.write_text(
                text.replace(f'"P{i}"><part-name>V<', f'"P{i}"><part-name>Alto<'), encoding="utf-8"
            )
    two = page(tmp_path / "2.xml", part("P1", "G", "B"))

    join_pages([(1, one), (2, two)], tmp_path / "out.musicxml")

    result = steps(etree.parse(str(tmp_path / "out.musicxml")).getroot())
    assert [bars[1] for bars in result[:2]] == ["B", "-"]


def test_pickup_in_a_single_voice_is_left_alone(tmp_path):
    xml = score(tmp_path / "a.musicxml", [note(2), note(8), note(6)])

    assert fix_rhythm(xml).flags == []
    assert durations(xml, 0, 0) == [2]


def test_a_short_last_bar_without_a_pickup_is_still_repaired(tmp_path):
    xml = score(tmp_path / "a.musicxml", [note(8), note(6)])

    assert [f.measure for f in fix_rhythm(xml).flags] == [2]


def test_duplets_in_compound_time_are_kept(tmp_path):
    duplet = (
        "<note><pitch><step>C</step><octave>4</octave></pitch><duration>9</duration><voice>1</voice>"
        "<time-modification><actual-notes>2</actual-notes><normal-notes>3</normal-notes>"
        "</time-modification></note>"
    )
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        "<score-partwise><part id='P1'><measure><attributes><divisions>12</divisions>"
        "<time><beats>6</beats><beat-type>8</beat-type></time></attributes>"
        f"{duplet * 4}</measure></part></score-partwise>",
        encoding="utf-8",
    )

    assert fix_rhythm(xml).flags == []
    assert durations(xml, 0, 0) == [9, 9, 9, 9]


def voice_positions(path, bar):
    """Where each voice of a bar starts and ends, and how far the bar reaches."""
    measure = etree.parse(str(path)).getroot().findall(".//measure")[bar]
    position = reach = 0
    spans: dict = {}
    for element in measure:
        duration = int(element.findtext("duration") or 0)
        if element.tag == "note":
            start, end = spans.get(element.findtext("voice"), (position, 0))
            spans[element.findtext("voice")] = (start, position + duration)
        position += -duration if element.tag == "backup" else duration
        reach = max(reach, position)
    return spans, reach


def test_padding_takes_up_a_trailing_forward(tmp_path):
    back = "<backup><duration>8</duration></backup>"
    end = "<forward><duration>2</duration></forward><barline location='right'/>"
    xml = score(tmp_path / "a.musicxml", [note(8) + back + note(6, voice=2) + end])

    fix_rhythm(xml)

    assert voice_positions(xml, 0) == ({"1": (0, 8), "2": (0, 8)}, 8)


def test_padding_the_first_voice_does_not_move_the_second(tmp_path):
    back = "<backup><duration>6</duration></backup>"
    xml = score(tmp_path / "a.musicxml", [note(6) + back + note(8, voice=2)])

    fix_rhythm(xml)

    assert voice_positions(xml, 0) == ({"1": (0, 8), "2": (0, 8)}, 8)


def test_a_known_word_keeps_its_letters():
    assert correct("fôr", "nb") == "fôr"
    assert correct("vêr", "nb") == "vêr"


def titled(path, title, notes=""):
    path.write_text(
        f"<score-partwise><work><work-title>{title}</work-title></work>"
        f"<part><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("title", ["Äpplen och päron", "Qzxâ Wvkö"])
def test_a_title_without_lyrics_is_not_taken_as_norwegian(tmp_path, title):
    xml = titled(tmp_path / "a.musicxml", title)

    assert fix_words(xml) == 0


def test_text_from_the_pdf_is_not_corrected(tmp_path):
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part id='P1'><measure>{placed_note(100, 200)}</measure></part>"
        "</score-partwise>",
        encoding="utf-8",
    )
    ocr = tmp_path / "a.ocr.json"
    words = [["sprâket", 60, 270, 140, 290]]
    ocr.write_text(
        json.dumps({"size": [1000, 2000], "words": words, "exact": True}), encoding="utf-8"
    )
    assert add_lyrics(xml, ocr) == 1

    assert fix_words(xml) == 0
    assert etree.parse(str(xml)).findtext(".//lyric/text") == "sprâket"


@pytest.mark.parametrize(
    ("row", "added"),
    [
        (["og", "alt"], 2),
        (["a", "star"], 2),
        (["a", "a"], 2),
        (["a", "tempo"], 0),
        (["Sopran", "Alt"], 0),
        (["poco", "rit."], 0),
    ],
)
def test_only_markings_are_dropped(tmp_path, row, added):
    xml = tmp_path / "a.musicxml"
    notes = placed_note(100, 200) + placed_note(200, 200)
    xml.write_text(
        f"<score-partwise><part id='P1'><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [[row[0], 80, 270, 130, 290], [row[1], 180, 270, 230, 290]]
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": words}), encoding="utf-8")

    assert add_lyrics(xml, ocr) == added


def test_cleanup_keeps_the_text_of_digital_pages(tmp_path):
    source, target = tmp_path / "a.pdf", tmp_path / "cleaned" / "a.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text((50, 50), "Plenty of ordinary words printed on this page, well over forty")
        document.new_page().draw_line((50, 50), (300, 50))  # no text: cleaned
        document.save(source)

    clean_pdf(source, target)

    with pymupdf.open(target) as cleaned:
        assert [is_born_digital(p) for p in cleaned] == [True, False]
        assert len(cleaned[1].get_image_info()) == 1


@pytest.mark.parametrize(("engine", "required"), [("homr", False), ("audiveris", True)])
def test_doctor_needs_audiveris_only_as_the_engine(tmp_path, engine, required):
    config = load_config()
    config.engine, config.audiveris, config.tessdata = engine, tmp_path / "no", tmp_path
    config.homr_python = tmp_path / "no"

    checks = {c.name: c for c in doctor.run_checks(config)}

    assert checks["Audiveris"].required is required
    assert checks["tessdata eng"].required is required
    assert checks["homr"].required

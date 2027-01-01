import json

from lxml import etree

from pdf2musescore.repair.layout import _composer
from pdf2musescore.repair.ranges import clear_range_bar
from pdf2musescore.repair.tempo import read_tempo, set_tempo


def whole(step, octave, extra=""):
    return (f"<note>{extra}<pitch><step>{step}</step><octave>{octave}</octave></pitch>"
            "<duration>4</duration><type>whole</type></note>")


def score(tmp_path, first_bar):
    parts = "".join(f"<part id='P{i}'><measure>{first_bar}</measure></part>" for i in (1, 2))
    xml = tmp_path / "a.musicxml"
    xml.write_text(f"<score-partwise>{parts}</score-partwise>", encoding="utf-8")
    return xml


DOUBLE = "<barline><bar-style>light-light</bar-style></barline>"


def test_a_range_bar_becomes_a_rest(tmp_path):
    xml = score(tmp_path, whole("C", 4) + whole("C", 5, "<chord/>") + DOUBLE)

    assert clear_range_bar(xml)

    for bar in etree.parse(str(xml)).getroot().iter("measure"):
        assert bar.find(".//pitch") is None
        assert bar.find("note/rest").get("measure") == "yes"


def test_sung_whole_notes_are_left(tmp_path):
    assert not clear_range_bar(score(tmp_path, whole("C", 4) + whole("C", 5, "<chord/>")))


def page(tmp_path, words):
    ocr, heads = tmp_path / "page-001.ocr.json", tmp_path / "page-001.heads.json"
    ocr.write_text(json.dumps({"size": [2000, 3000], "words": words}), encoding="utf-8")
    heads.write_text(json.dumps([{"lines": [800, 815, 830, 845, 860]}]), encoding="utf-8")
    return ocr, heads


def test_tempo_above_the_first_staff(tmp_path):
    ocr, heads = page(tmp_path, [["=", 300, 700, 320, 740], ["96", 330, 700, 390, 740]])
    xml = score(tmp_path, whole("C", 4))

    assert read_tempo(ocr, heads) == 96
    set_tempo(xml, 96)

    assert etree.parse(str(xml)).getroot().find(".//sound").get("tempo") == "96"


def test_no_tempo_from_text_below_the_staff(tmp_path):
    assert read_tempo(*page(tmp_path, [["=96", 300, 900, 390, 940]])) is None


def test_a_centred_line_is_not_part_of_the_composer(tmp_path):
    page(tmp_path, [
        ["From", 800, 200, 930, 240], ["SOME", 940, 200, 1080, 240], ["FILM", 1090, 200, 1200, 240],
        ["Ann", 1600, 200, 1700, 240], ["Example", 1710, 200, 1900, 240],
    ])
    (tmp_path / "homr").mkdir()
    for name in ("page-001.ocr.json", "page-001.heads.json"):
        (tmp_path / name).rename(tmp_path / "homr" / name)

    assert _composer(tmp_path) == "Ann Example"


def test_tempo_in_compound_time_counts_dotted_quarters(tmp_path):
    xml = score(tmp_path, "<attributes><time><beats>12</beats><beat-type>8</beat-type></time>"
                          "</attributes>" + whole("C", 4))

    assert set_tempo(xml, 53) == "dotted quarter notes"

    root = etree.parse(str(xml)).getroot()
    assert root.find(".//sound").get("tempo") == "79.5"
    assert root.find(".//beat-unit-dot") is not None

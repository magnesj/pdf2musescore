import json

from lxml import etree

from pdf2musescore.repair.parts import finish_parts, read_labels, split_brace, voices_in


def test_labels():
    assert voices_in("Sopran") == {"Soprano"}
    assert voices_in("S/A") == {"Soprano", "Alto"}
    assert voices_in("BASS") == {"Bass"}
    assert voices_in("a") == set()
    assert voices_in("Solo") == set()


def part(part_id, sign, octave):
    return (
        f"<part id='{part_id}'><measure><attributes><clef><sign>{sign}</sign><line>2</line></clef>"
        f"</attributes><note><pitch><step>D</step><octave>{octave}</octave></pitch></note></measure></part>"
    )


def test_unnamed_parts_are_named_and_tenor_lowered(tmp_path):
    names = "".join(f"<score-part id='P{i}'><part-name>Voice</part-name></score-part>" for i in (1, 2, 3))
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part-list>{names}</part-list>"
        + part("P1", "G", 5) + part("P2", "G", 4) + part("P3", "G", 5)
        + "</score-partwise>",
        encoding="utf-8",
    )

    finish_parts(xml)

    root = etree.parse(str(xml)).getroot()
    assert [p.findtext("part-name") for p in root.iter("score-part")] == ["Soprano", "Alto", "Tenor"]
    assert [p.findtext(".//octave") for p in root.findall("part")] == ["5", "4", "4"]
    assert root.findall("part")[2].findtext(".//clef-octave-change") == "-1"


def test_a_voice_named_twice_falls_back_to_the_layout(tmp_path):
    names = "".join(f"<score-part id='P{i}'><part-name>Soprano</part-name></score-part>" for i in (1, 2))
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part-list>{names}</part-list>"
        + part("P1", "G", 5) + part("P2", "G", 4) + "</score-partwise>",
        encoding="utf-8",
    )

    finish_parts(xml)

    root = etree.parse(str(xml)).getroot()
    assert [p.findtext("part-name") for p in root.iter("score-part")] == ["Soprano", "Alto"]


def test_a_missed_label_on_a_shared_staff_is_filled_in(tmp_path):
    names = "".join(
        f"<score-part id='P{i}'><part-name>{n}</part-name></score-part>"
        for i, n in ((1, "Soprano"), (2, "Tenor Bass"))
    )
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part-list>{names}</part-list>"
        + part("P1", "G", 4) + part("P2", "F", 3) + "</score-partwise>",
        encoding="utf-8",
    )

    finish_parts(xml)

    root = etree.parse(str(xml)).getroot()
    assert [p.findtext("part-name") for p in root.iter("score-part")] == ["Soprano Alto", "Tenor Bass"]


def test_numbered_labels_keep_two_sopranos_apart():
    assert voices_in("S1") == {"Soprano"}
    assert voices_in("ten") == set()


def test_a_label_names_only_the_nearest_staff(tmp_path):
    def staff(part_id, y):
        return (f"<part id='{part_id}'><measure><note><pitch><step>B</step><octave>4</octave></pitch>"
                f"<!-- imgpos: 500, {y} --></note></measure></part>")

    names = "".join(f"<score-part id='P{i}'><part-name>Voice</part-name></score-part>" for i in (1, 2))
    xml = tmp_path / "a.musicxml"
    xml.write_text(f"<score-partwise><part-list>{names}</part-list>" + staff("P1", 195)
                   + staff("P2", 300) + "</score-partwise>", encoding="utf-8")
    ocr = tmp_path / "a.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": [
        ["Sopran", 50, 140, 200, 160], ["1", 210, 140, 220, 160], ["Alt", 50, 290, 200, 310]]}),
        encoding="utf-8")

    assert read_labels(xml, ocr) == 2

    root = etree.parse(str(xml)).getroot()
    assert [p.findtext("part-name") for p in root.iter("score-part")] == ["Soprano 1", "Alto"]


def test_a_lone_braced_pair_becomes_two_parts(tmp_path):
    def note(step, staff, extra=""):
        return (f"<note>{extra}<pitch><step>{step}</step><octave>4</octave></pitch>"
                f"<duration>4</duration><voice>{staff}</voice><staff>{staff}</staff></note>")

    xml = tmp_path / "a.musicxml"
    xml.write_text(
        "<score-partwise><part-list><score-part id='P1'><part-name>Piano</part-name></score-part>"
        "</part-list><part id='P1'><measure number='1'><attributes><staves>2</staves>"
        "<clef number='1'><sign>G</sign></clef><clef number='2'><sign>F</sign></clef></attributes>"
        + note("E", 1) + note("C", 1, "<chord/>") + "<backup><duration>4</duration></backup>"
        + note("G", 2) + "</measure></part></score-partwise>", encoding="utf-8")

    assert split_brace(xml)

    parts = etree.parse(str(xml)).getroot().findall("part")
    assert [[n.findtext(".//step") for n in p.iter("note")] for p in parts] == [["E", "C"], ["G"]]
    assert [p.findtext(".//clef/sign") for p in parts] == ["G", "F"]
    assert not parts[1].findall(".//backup")
    assert not split_brace(xml)


def test_labels_beside_a_silent_first_system(tmp_path):
    def staff(part_id, y):
        return (f"<part id='{part_id}'><measure><note><pitch><step>B</step><octave>4</octave></pitch>"
                f"<!-- imgpos: 500, {y} --></note></measure></part>")

    names = "".join(f"<score-part id='P{i}'><part-name>Voice</part-name></score-part>" for i in (1, 2))
    xml = tmp_path / "a.musicxml"
    xml.write_text(f"<score-partwise><part-list>{names}</part-list>" + staff("P1", 900)
                   + staff("P2", 1100) + "</score-partwise>", encoding="utf-8")
    ocr, heads = tmp_path / "a.json", tmp_path / "heads.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": [
        ["Solo", 50, 130, 200, 150], ["Sopran", 50, 315, 200, 335], ["Alt", 50, 365, 200, 385]]}),
        encoding="utf-8")
    heads.write_text(json.dumps([
        {"lines": [top + 20 * i for i in range(count)], "notes": []}
        for top, count in ((100, 5), (300, 5), (500, 10))
    ]), encoding="utf-8")

    assert read_labels(xml, ocr, heads) == 2

    root = etree.parse(str(xml)).getroot()
    assert [p.findtext("part-name") for p in root.iter("score-part")] == ["Solo", "Soprano Alto"]

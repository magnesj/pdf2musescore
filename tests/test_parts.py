from lxml import etree

from pdf2musescore.repair.parts import finish_parts, voices_in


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

from lxml import etree

from pdf2musescore.repair.rhythm import fix_rhythm


def note(duration, voice=1, rest=False):
    body = "<rest/>" if rest else "<pitch><step>C</step><octave>4</octave></pitch>"
    return f"<note>{body}<duration>{duration}</duration><voice>{voice}</voice></note>"


def score(path, *parts):
    attributes = "<attributes><divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
    xml = "".join(
        f"<part id='P{i}'>"
        + "".join(
            f"<measure number='{n}'>{attributes if n == 1 else ''}{bar}</measure>"
            for n, bar in enumerate(bars, 1)
        )
        + "</part>"
        for i, bars in enumerate(parts, 1)
    )
    path.write_text(f"<score-partwise>{xml}</score-partwise>", encoding="utf-8")
    return path


def durations(path, part, bar):
    measure = etree.parse(str(path)).getroot().findall("part")[part].findall("measure")[bar]
    return [int(n.findtext("duration")) for n in measure.findall("note")]


def test_short_voice_is_padded_and_long_rest_dropped(tmp_path):
    xml = score(tmp_path / "a.musicxml", [note(8), note(4) + note(1), note(8) + note(2, rest=True)])

    result = fix_rhythm(xml)

    assert durations(xml, 0, 1) == [4, 1, 2, 1]  # 3 missing: a quarter and an eighth
    assert durations(xml, 0, 2) == [8]
    assert [(f.measure, f.reason) for f in result.flags] == [
        (2, "voice 1 was 1.5 beats short"),
        (3, "voice 1 was 1 beats too long"),
    ]
    assert (result.complete, result.bars) == (1, 3)


def test_pickup_bar_that_all_parts_share_is_left_alone(tmp_path):
    bars = [note(2), note(8)]
    xml = score(tmp_path / "a.musicxml", bars, bars, bars)

    assert fix_rhythm(xml).flags == []
    assert durations(xml, 0, 0) == [2]


def test_piano_inner_voice_may_stop_early(tmp_path):
    staves = "<attributes><staves>2</staves></attributes>"
    xml = score(tmp_path / "a.musicxml", [staves + note(8) + "<backup><duration>8</duration></backup>" + note(4, voice=2)])

    assert fix_rhythm(xml).flags == []


def test_a_broken_triplet_is_repaired(tmp_path):
    triplet = "<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>"
    note = lambda ticks, extra="": f"<note><pitch><step>E</step><octave>4</octave></pitch><duration>{ticks}</duration><voice>1</voice>{extra}</note>"
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        "<score-partwise><part-list><score-part id='P1'><part-name>S</part-name></score-part></part-list>"
        "<part id='P1'><measure number='1'><attributes><divisions>12</divisions>"
        "<time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
        + note(24) + note(8, triplet) + "<forward><duration>4</duration></forward>"
        + note(8, triplet) + note(8, triplet) + "</measure>"
        "<measure number='2'>" + note(36) + note(8, triplet) + "</measure></part></score-partwise>",
        encoding="utf-8",
    )

    fix_rhythm(xml)

    first, second = etree.parse(str(xml)).getroot().iter("measure")
    assert first.find("forward") is None
    assert [n.findtext("duration") for n in first.findall("note")] == ["24", "8", "8", "8"]
    assert [n.findtext("duration") for n in second.findall("note")] == ["36", "12"]
    assert second.find(".//time-modification") is None


def test_a_lone_rest_fills_the_bar(tmp_path):
    xml = score(tmp_path / "a.musicxml", [note(8), note(4, rest=True)], [note(8), note(8)])

    result = fix_rhythm(xml)

    assert durations(xml, 0, 1) == [8]
    assert result.flags == []

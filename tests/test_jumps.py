import json
import zipfile

from lxml import etree

from pdf2musescore.repair.jumps import add_jumps, set_jumps


def bar(x, y):
    return f"<measure><note><duration>4</duration><!-- imgpos: {x}, {y} --></note></measure>"


def page(tmp_path, words, above=()):
    """Two systems of one staff and a piano each, two bars to a system."""
    xs = [(100, 220), (600, 220), (100, 720), (600, 720)]
    voice = "".join(bar(x, y) for x, y in xs)
    xml = tmp_path / "page-001.musicxml"
    xml.write_text(f"<score-partwise><part id='P1'>{voice}</part></score-partwise>", encoding="utf-8")

    def staff(top, count=5):
        return {"lines": [top + 10 * i for i in range(count)], "notes": []}

    staves = [staff(200), staff(300, 10), staff(700), staff(800, 10)]
    xml.with_suffix(".heads.json").write_text(json.dumps(staves))
    data = {"size": [1000, 1000], "words": words, "above": list(above)}
    xml.with_suffix(".ocr.json").write_text(json.dumps(data), encoding="utf-8")
    joined = tmp_path / "joined.musicxml"
    joined.write_text(xml.read_text(encoding="utf-8"), encoding="utf-8")
    return joined, xml


def sounds(path):
    return [
        (number, dict(sound.attrib))
        for number, measure in enumerate(etree.parse(str(path)).iter("measure"), 1)
        for sound in measure.iter("sound")
    ]


def test_ds_al_coda_goes_to_the_bars_it_is_printed_at(tmp_path):
    words = [
        ["%", 80, 155, 100, 175],  # the segno, over the first bar
        ["D.S.", 800, 640, 850, 660], ["al", 860, 640, 880, 660], ["Coda", 890, 640, 940, 660],
        ["Coda", 90, 740, 150, 760],
    ]
    above = [["To", 620, 160, 650, 180], ["Coda", 660, 160, 720, 180]]
    joined, xml = page(tmp_path, words[:1] + words[1:4], above)
    # "D.S." stands over the second system, and so does the coda below it.
    data = json.loads(xml.with_suffix(".ocr.json").read_text(encoding="utf-8"))
    data["words"].append(["Coda", 620, 665, 680, 680])
    xml.with_suffix(".ocr.json").write_text(json.dumps(data), encoding="utf-8")

    warnings = add_jumps(joined, [xml])

    assert sounds(joined) == [
        (1, {"segno": "segno"}),
        (2, {"tocoda": "coda"}),
        (4, {"coda": "codab"}),
        (4, {"dalsegno": "segno"}),
    ]
    assert "D.S. al Coda in bar 4" in warnings[0]


def test_a_jump_without_its_target_is_only_reported(tmp_path):
    words = [["D.S.", 800, 640, 850, 660]]
    joined, xml = page(tmp_path, words)

    warnings = add_jumps(joined, [xml])

    assert sounds(joined) == []
    assert "segno" in warnings[0]


def test_staff_texts_become_markers_and_jumps(tmp_path):
    def measure(text):
        return f"<Measure><voice><StaffText><text>{text}</text></StaffText><Rest/></voice></Measure>"

    score = tmp_path / "a.mscz"
    mscx = (
        "<museScore><Score><Staff>"
        + measure("<sym>segno</sym>") + measure("D.S. al Fine") + measure("dolce")
        + "</Staff></Score></museScore>"
    )
    with zipfile.ZipFile(score, "w") as archive:
        archive.writestr("a.mscx", mscx)

    assert set_jumps(score) == 2
    with zipfile.ZipFile(score) as archive:
        root = etree.fromstring(archive.read("a.mscx"))
    assert root.findtext(".//Marker/markerType") == "segno"
    assert root.findtext(".//Jump/jumpTo") == "segno"
    assert root.findtext(".//Jump/playUntil") == "fine"
    assert root.findtext(".//StaffText/text") == "dolce"

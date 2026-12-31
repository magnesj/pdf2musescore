import pymupdf

from pdf2musescore.check import check
from pdf2musescore.flags import Flag
from pdf2musescore.report import write_report

XML = (
    "<score-partwise><part-list><score-part id='P1'><part-name>Bass</part-name></score-part></part-list>"
    "<part id='P1'><measure><print page-number='1'/><note><pitch><step>C</step><octave>6</octave></pitch>"
    "<duration>1</duration><lyric><syllabic>single</syllabic><text>qzxv</text></lyric>"
    "<!-- imgpos: 10, 100 --></note></measure></part></score-partwise>"
)


def test_check_and_report(tmp_path):
    xml = tmp_path / "a.musicxml"
    xml.write_text(XML, encoding="utf-8")
    flags = check(xml)
    assert flags == [
        Flag("Bass", 1, "a note is outside the voice's range"),
        Flag("Bass", 1, 'unknown word "qzxv"'),
    ]

    pdf = tmp_path / "a.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(pdf)
    report = tmp_path / "a.report.html"

    write_report(report, pdf, xml, flags, ["a warning"], tmp_path)

    text = report.read_text(encoding="utf-8")
    assert "Bar 1" in text and "qzxv" in text and "a warning" in text

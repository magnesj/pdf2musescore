import pytest
from lxml import etree

from pdf2musescore.repair.words import correct, fix_words


@pytest.mark.parametrize(
    ("read", "language", "fixed"),
    [
        ("SPRÂKET", "sv", "SPRÅKET"),
        ("scm", "sv", "som"),
        ("sānk", "sv", "sänk"),
        ("ō-ver", "sv", "ö-ver"),
        ("blå-bær", "nb", "blå-bær"),
        ("skogen.", "nb", "skogen."),
        ("har", "nb", "har"),
        ("qzx", "en", "qzx"),
    ],
)
def test_correct(read, language, fixed):
    assert correct(read, language) == fixed


def test_word_is_repaired_across_syllables(tmp_path):
    def note(kind, text):
        return (
            f"<note><lyric number='1'><syllabic>{kind}</syllabic>"
            f"<text>{text}</text></lyric></note>"
        )

    xml = tmp_path / "a.musicxml"
    notes = note("single", "och") + note("begin", "sprâ") + note("middle", "ke")
    notes += note("end", "t,") + note("single", "över")
    xml.write_text(
        f"<score-partwise><part><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    assert fix_words(xml) == 1
    texts = [e.text for e in etree.parse(str(xml)).iter("text")]
    assert texts == ["och", "språ", "ke", "t,", "över"]

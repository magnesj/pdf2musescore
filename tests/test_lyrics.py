import json

import pytest
from lxml import etree

from pdf2musescore.repair.lyrics import _syllables, _extend, _unglue, add_lyrics, _is_chord_row


def note(x, y, voice=1, extra="", step="C", duration=1):
    return (
        f"<note><pitch><step>{step}</step><octave>4</octave></pitch><duration>{duration}</duration>"
        f"<voice>{voice}</voice>{extra}<!-- imgpos: {x}, {y} --></note>"
    )


def lyrics_of(path):
    return [
        (n.findtext("lyric/text"), n.findtext("lyric/syllabic"))
        for n in etree.parse(str(path)).iter("note")
    ]


def test_syllables_follow_positions_across_two_voices(tmp_path):
    # Upper voice first, then the lower voice back at the left, as in homr.
    notes = note(100, 200) + note(200, 195) + note(300, 205)
    notes += note(101, 240, voice=2) + note(201, 240, voice=2)
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part id='P1'><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [
        ["Sopran", 0, 190, 40, 210],  # a label, left of the music
        ["Blå-bær", 80, 270, 220, 290],
        ["te!", 280, 270, 320, 290],
        ["poco", 90, 320, 140, 340],  # a direction, not a second verse
        ["rit.", 150, 320, 190, 340],
        ["C#m", 90, 370, 130, 390],  # chord symbols, not lyrics
        ["Bsus", 250, 370, 300, 390],
    ]
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": words}), encoding="utf-8")

    assert add_lyrics(xml, ocr) == 3
    assert lyrics_of(xml)[:3] == [("Blå", "begin"), ("bær", "end"), ("te!", "single")]


def test_text_between_staves_goes_to_both_when_rhythm_matches(tmp_path):
    def part(y, xs, durations):
        notes = (note(x, y, duration=d) for x, d in zip(xs, durations))
        return "<part><measure>" + "".join(notes) + "</measure></part>"

    xml = tmp_path / "a.musicxml"
    xml.write_text(
        "<score-partwise>"
        + part(200, (100, 200, 300), (1, 1, 2))
        + part(340, (150, 260, 301), (1, 1, 2))  # same rhythm: shares the text
        + part(480, (100, 300), (2, 2))  # other rhythm: stays empty
        + "</score-partwise>",
        encoding="utf-8",
    )
    ocr = tmp_path / "a.ocr.json"
    words = [["en", 90, 260, 110, 280], ["to", 190, 260, 210, 280], ["00", 290, 260, 310, 280]]
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": words}), encoding="utf-8")

    assert add_lyrics(xml, ocr) == 6
    assert [found[0] for found in lyrics_of(xml) if found[0]] == ["en", "to", "Oo"] * 2


def test_detected_noteheads_replace_rough_positions(tmp_path):
    # homr places the notes about one note too far to the right.
    notes = "".join(note(x, 200, step=s) for s, x in zip("EGFA", (230, 330, 420, 450)))
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [["en", 90, 260, 110, 280], ["to", 190, 260, 210, 280], ["tre", 290, 260, 310, 280]]
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": words}), encoding="utf-8")
    heads = tmp_path / "a.heads.json"
    found = [[100, 215, 1], [200, 195, 3], [300, 205, 2], [400, 185, 4]]
    heads.write_text(json.dumps([{"lines": [170, 185, 200, 215, 230], "notes": found}]))

    assert add_lyrics(xml, ocr, heads) == 3
    assert [text for text, _ in lyrics_of(xml)] == ["en", "to", "tre", None]


def test_line_of_only_tied_notes_is_ignored(tmp_path):
    notes = note(100, 200, extra="<tie type='stop'/>")
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": [["la", 90, 260, 110, 280]]}), encoding="utf-8")

    assert add_lyrics(xml, ocr) == 0


def test_words_the_ocr_ran_together_are_split():
    assert [w[0] for w in _unglue(["heart,I", 0, 0, 70, 10], "en")] == ["heart,", "I"]
    assert [w[0] for w in _unglue(["findingmyself", 0, 0, 130, 10], "en")] == ["finding", "myself"]
    assert [w[0] for w in _unglue(["ling", 0, 0, 40, 10], "en")] == ["ling"]


def test_several_glued_words_are_split():
    assert [w[0] for w in _unglue(["onyouandbe", 0, 0, 100, 10], "en")] == ["on", "you", "and", "be"]
    assert [w[0] for w in _unglue(["up-onyou,", 0, 0, 90, 10], "en")] == ["up", "-", "on", "you,"]


def test_a_held_syllable_gets_an_extender_line():
    part = etree.fromstring(
        "<part><measure>"
        "<note><voice>1</voice><lyric number='1'><syllabic>single</syllabic><text>oh</text></lyric>"
        "<notations><slur type='start'/></notations></note>"
        "<note><voice>1</voice><notations><slur type='stop'/></notations></note>"
        "<note><voice>1</voice></note>"
        "</measure></part>"
    )

    _extend(part)

    assert [e.get("type") for e in part.iter("extend")] == ["start", "stop"]
    assert part.findall(".//note")[2].find("lyric") is None


@pytest.mark.parametrize(("exact", "added"), [(True, 4), (False, 6)])
def test_a_page_footer_is_not_another_verse(tmp_path, exact, added):
    notes = note(100, 200) + note(200, 200)
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part id='P1'><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [
        ["one", 80, 270, 120, 290], ["two", 180, 270, 220, 290],
        ["and", 80, 300, 120, 320], ["more", 180, 300, 220, 320],  # a second verse
        ["Printed", 80, 390, 140, 410], ["by", 180, 390, 220, 410],  # a footer
    ]
    ocr = tmp_path / "a.ocr.json"
    data = {"size": [1000, 4000], "words": words, "exact": exact}
    ocr.write_text(json.dumps(data), encoding="utf-8")

    assert add_lyrics(xml, ocr) == added


def test_a_chord_row_far_above_does_not_cut_the_lyrics(tmp_path):
    notes = note(100, 200) + note(200, 200)
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part id='P1'><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [
        ["C", 80, 230, 100, 250], ["G7", 180, 230, 210, 250],  # chords
        ["one", 80, 330, 120, 350], ["two", 180, 330, 220, 350],
    ]
    data = {"size": [1000, 4000], "words": words, "exact": True}
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps(data), encoding="utf-8")

    assert add_lyrics(xml, ocr) == 2


def test_numbered_chords_are_not_sung():
    row = [["Bb7", 10, 0, 40, 10], ["stars", 50, 0, 90, 10], ["Dadd9", 100, 0, 140, 10], ["Am", 150, 0, 170, 10]]
    assert [s.text for s in _syllables(row, 0)] == ["stars", "Am"]


def test_a_misread_chord_row_above_the_piano_is_not_lyrics():
    found = [{"lines": [100, 110, 120, 130, 140]}, {"lines": list(range(300, 400, 10))}]
    row = [["Cm''", 10, 270, 40, 290], ["Fu", 50, 270, 70, 290], ["Bb7", 90, 270, 120, 290]]

    assert _is_chord_row(row, 280, found)
    assert not _is_chord_row(row, 170, found)


def test_word_above_the_staff_goes_to_the_held_note_when_it_is_repeated(tmp_path):
    # The upper voice holds a whole note while the lower one comes in later.
    notes = note(100, 200, duration=4, step="E") + "<backup><duration>4</duration></backup>"
    notes += "<note><rest/><duration>2</duration><voice>2</voice></note>"
    notes += note(300, 210, voice=2, duration=2)
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part><measure>{notes}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    words = [
        ["Brass", 90, 140, 130, 160],  # not repeated below: a direction
        ["Home,", 90, 170, 130, 190],
        ["home,", 280, 260, 320, 280],
    ]
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": words}), encoding="utf-8")

    assert add_lyrics(xml, ocr) == 2
    assert [text for text, _ in lyrics_of(xml) if text] == ["Home,", "home,"]


def test_a_lone_letter_is_not_a_word(tmp_path):
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        f"<score-partwise><part><measure>{note(100, 200)}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [1000, 2000], "words": [["b", 90, 260, 110, 280]]}))

    assert add_lyrics(xml, ocr) == 0


def test_line_after_punctuation_does_not_join_words():
    row = [["Stay,-", 0, 0, 60, 10], ["here", 100, 0, 140, 10]]

    assert [(s.before, s.after) for s in _syllables(row, 0)] == [(False, False)] * 2

from pdf2musescore.evaluate import compare, vocal_notes


def note(step, lyric=None, chord=False, duration=2):
    text = f'<lyric number="1"><text>{lyric}</text></lyric>' if lyric else ""
    return (
        f"<note>{'<chord/>' if chord else ''}<pitch><step>{step}</step>"
        f"<octave>4</octave></pitch><duration>{duration}</duration>{text}</note>"
    )


def score(path, *notes, piano=""):
    path.write_text(
        "<score-partwise><part-list><score-part id='P1'><part-name>Voice</part-name>"
        "</score-part><score-part id='P2'><part-name>Piano</part-name></score-part>"
        "</part-list><part id='P1'><measure><attributes><divisions>2</divisions>"
        f"</attributes>{''.join(notes)}</measure></part>"
        f"<part id='P2'><measure>{piano}</measure></part></score-partwise>",
        encoding="utf-8",
    )
    return vocal_notes(path)


def test_piano_is_left_out_and_chord_notes_share_the_beat(tmp_path):
    notes, measures = score(
        tmp_path / "a.musicxml", note("E"), note("C", chord=True), note("G"), piano=note("A")
    )
    assert [(n.onset, n.pitch) for n in notes] == [(0, 60), (0, 64), (1, 67)]
    assert measures == 1


def test_notes_and_lyrics_are_scored(tmp_path):
    reference, _ = score(tmp_path / "r.musicxml", note("C", "Blå-"), note("D", "de"), note("E", "sol!"))
    # Second syllable sits on a wrong note, third is misread.
    output, _ = score(tmp_path / "o.musicxml", note("C", "blå"), note("F", "de"), note("E", "sel"))
    result = compare(reference, output, 1, 1)
    assert (result.notes_right, result.notes) == (2, 3)
    assert (result.syllables_found, result.syllables_on_note, result.syllables) == (2, 1, 3)

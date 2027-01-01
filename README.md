# pdf2musescore

Turns a PDF of a choir score (scanned or not) into a MuseScore 4 file (`.mscz`), and lists what a
person should check. It gets most notes right on readable scans; **always proofread the result**.

The notes are recognised by [homr](https://github.com/liebharc/homr) (AGPL-3.0), an optical music
recognition engine by Christian Liebhardt and contributors. It is not part of this repository:
`scripts\setup-homr.ps1` installs it.

[`example/`](example/README.md) has a source PDF and the score made from it.

## Setup (Windows)

Needs Python 3.13, [uv](https://docs.astral.sh/uv/) and MuseScore 4. An NVIDIA GPU makes it much faster.

```powershell
uv venv
uv pip install -r requirements.txt
uv pip install -e ".[dev]"   # dev adds pytest
scripts\setup-homr.ps1        # the recognition engine, in its own environment
.venv\Scripts\pdf2mscz doctor  # check that everything is found
```

Tool paths are set in `config/default.yaml`. Audiveris is optional (`--engine audiveris`).

## Use

```powershell
.venv\Scripts\pdf2mscz convert "My song.pdf"
```

gives

| File | What it is |
|---|---|
| `out\My song.mscz` | the score |
| `out\My song.report.html` | flagged bars next to the original scan |
| `work\My song\` | intermediate files and `manifest.json` |

A score you have edited by hand is never overwritten: a new run writes `My song.rebuilt.mscz`.

Other commands: `check file.musicxml` lists suspicious bars, `synth score.mscz scan.pdf` makes a fake
scan for testing, and `score` converts the local test set and compares it with its references.

The PDF's line and page breaks are not forced on the score; set `keep_breaks: true` to keep them.

Set `cleanup: true` in the configuration to straighten pages and even out the paper first.

[humanvoices](https://github.com/magnesj/humanvoices) takes the `.mscz` further: it makes choir
rehearsal tracks that sing the lyrics, one MP3 per voice (English lyrics only).

## How it works

1. homr reads the notes, one page at a time. The pages are then joined.
2. For scans, the text is read by OCR and placed under the notes by position.
3. The result is repaired: part names and clefs (from the labels, keeping "Sopran 1" and "Sopran 2" apart), a score on two braced staves with nothing else is split into two singing parts, bars that do not add up, and misread letters in the lyrics.
   D.S., D.C., segno, coda, "To Coda" and "fine" are read from the text around the staves and become markers and jumps that MuseScore plays. A word printed above a staff for the upper voice is used when the lower voice repeats it. A bar showing the voice ranges is emptied, a lone rest is made to fill its bar, and a tempo such as "= 96" is read as beats a minute: dotted quarters in 6/8, 9/8 and 12/8, otherwise quarter notes.
4. It is checked for notes out of range, large leaps, unknown words and unexpected bar numbers.
5. MuseScore builds the `.mscz`, and the HTML report is written.

## Accuracy

Measured on 30 December 2026 against reference scores for 13 choir pieces, vocal parts only:

| | Median | Worst | Best |
|---|---|---|---|
| Notes right in pitch and length | 99% | 73% | 100% |
| Syllables on the right note | 69% | 37% | 93% |

Poor photocopies give the most errors.

## What to check in the result

- Lyrics: they are placed by position. Scans are read by OCR; digital PDFs give their own text.
- Bars in the report: a bar that did not add up was filled with hidden rests or trimmed.
- Which part the music went to, on pages where empty staves are hidden.
- Chord symbols are not carried over, and dynamics and other markings only partly.
- Tenor parts: homr does not see the small 8 under a treble clef, so check the clef and octave.
- Time signatures: 6/8 is sometimes read as 3/4.
- Faint lines of lyrics may be missing, and so may one-letter words such as "O".
- D.S., segno and codas: listen or look through that the jumps are right; a warning says when a target was not found. Second endings are often lost.
- A title or composer may be wrong, for instance taken from a dedication.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

The test set for `score` lives in `tests/corpus/` and is not in git (the music is copyrighted).
The pieces and their reference files are listed in `tests/corpus/corpus.yaml`.

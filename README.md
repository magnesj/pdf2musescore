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

## What to check in the result

- Lyrics: they are placed by position. Scans are read by OCR; digital PDFs give their own text.
- Bars in the report: a bar that did not add up was filled with hidden rests or trimmed.
- Which part the music went to, on pages where empty staves are hidden.
- Chord symbols are not carried over, and dynamics and other markings only partly.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

The test set for `score` lives in `tests/corpus/` and is not in git (the music is copyrighted).
`PLAN.md` holds the design, the results and what remains.

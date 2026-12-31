# Plan: SATB + piano PDF → MuseScore (.mscz)

## Goal
Turn a PDF of a choir score (SATB, with or without piano accompaniment) into a correct, well-structured
**MuseScore 4 file (`.mscz`)**. MusicXML is used only as an in-between format inside the pipeline. The OMR
engine produces it, and the repair steps work on it. The finished `.mscz` can go straight into the existing
rehearsal-track skills, but running those is not part of this tool.

## Decisions (2026-12-30)
| Question | Answer | What it changes |
|---|---|---|
| Source type | **Scanned** PDFs | Cleaning up the scans is core work and comes early (M2). Born-digital PDFs are a bonus, not the target. |
| Lyric languages | **English and Norwegian** | OCR runs with `eng+nor`, and æ/ø/å must survive end to end. Both language files have to be installed. |
| Part layout | **Keep the PDF's layout** | Closed score stays closed: S/A on one staff as voices 1/2, T/B the same. No splitting into separate parts. |
| Output | **MuseScore `.mscz`** (changed from MusicXML) | Step 6 builds the `.mscz` with the MuseScore CLI and fixes its settings. The repaired `.musicxml` is kept in the work folder for debugging. No MP3 step. |

"Correct" means: every part is present and named, the measure count matches, every measure's rhythm adds up,
pitches and clefs are right (including the tenor's treble-8vb clef), lyrics sit under the right notes, and
anything the tool isn't sure about gets flagged for a person to check instead of being silently guessed.

## What's on this machine (checked 2026-12-30)
| Tool | Status | Role |
|---|---|---|
| Audiveris (`C:\Program Files\Audiveris`, bundled JRE) | installed | main OMR engine, CLI batch mode, exports MusicXML |
| MuseScore 4 (`C:\Program Files\MuseScore 4\bin\MuseScore4.exe`) | installed | render-back for checking, `.mscz` export, manual fixing |
| Python 3.13 | installed | pipeline glue, pre/post-processing |
| Java on PATH | missing | not needed if we call `Audiveris.exe` (it brings its own runtime) |

Python packages are installed in `.venv` (created with `uv`, versions in `requirements.txt`): `pymupdf`
(PDF → images), `opencv-python` + `numpy` (image cleanup), `music21` and `lxml` (MusicXML repair and checks),
`musicdiff` (accuracy scoring against reference files), `typer` (CLI), `pyyaml`. The Audiveris language files
for `eng`, `nor` and `swe` are installed, and the project is a git repository.

## Pipeline

```
PDF ──► 1. Ingest & classify ──► 2. Render & clean images ──► 3. OMR (Audiveris)
                                                                    │
   6. Build .mscz ◄── 5. Check ◄── 4. Repair & normalize (MusicXML)
        │
        └──► 7. Render back & compare ──► 8. Report + review
                                              │
                                              └──► out/<name>.mscz + out/<name>.report.html
                                                   (work/<name>/repaired.musicxml kept for debugging)
```

### 1. Ingest & classify
- Open the PDF with PyMuPDF. Work out whether it was made by notation software (vector glyphs, embedded
  music fonts such as Bravura/Emmentaler/Opus) or scanned (one raster image per page).
- Born-digital PDFs only: read the metadata and first-page text (title, composer, lyricist, tempo text).
  Scanned pages have no text layer, so for them this comes from the OCR text in step 3's output, with
  command-line options to override it.
- Write `manifest.json`: pages, source type and image DPI. The score layout is **not** decided here. It needs
  image processing, so it comes from Audiveris's output (step 4).

### 2. Get the page images & clean up the scans (main path)
- **Pull out the embedded scan images at their original resolution** (`page.get_images()` / `extract_image`)
  instead of re-rendering the page. This avoids blurring the image a second time. Only rasterize (at 400 DPI)
  when a page isn't a single image.
- **Normalize the staff-line gap**: measure the distance between staff lines (vertical run-length histogram)
  and scale each page so the gap is about 20 px, which suits Audiveris best. Low-resolution scans
  (< 200 DPI) get upscaled with Lanczos, and the report flags them as low quality.
- **Cleanup chain** (OpenCV), each step can be turned on or off in the config:
  1. grayscale; remove the color cast from yellowed paper
  2. remove dark scanner borders and the binding shadow; crop margins
  3. **deskew** using staff-line angle (Hough)
  4. even out the background (subtract a large-kernel median) to remove show-through and uneven lighting
  5. adaptive (Sauvola) binarization; remove small specks but keep dots, staccatos and ledger-line ends
  6. check for broken staff lines; if too many are broken, retry with gentler thresholds
- **Deferred until the M2 results show they matter:** local **dewarp** for curved pages near the binding
  (fit each staff's lines to a curve and straighten them), and **pencil-mark removal** (see the survey below).
  Pencil removal can also erase real notation.
- Combine the cleaned pages of a piece into **one multi-page TIFF or PDF**. Audiveris treats each input file as
  its own book.
- Keep the original and the cleaned image for each page, plus quality numbers (DPI, skew, noise). The review
  step needs them.
- Tune it as a loop: test different cleanup settings on the test pieces and keep whatever gives the best
  OMR accuracy, not whatever looks best.

### 3. OMR with Audiveris
- Run headless: `Audiveris.exe -batch -transcribe -export -output <work>\omr -- <work>\pages.tif`
- Settings:
  - OCR languages: `eng+nor` by default, with `swe` as an optional third, or one of them per piece. Set it
    with `-constant` (check the key name against the installed version, which appears to be 5.11.0).
  - `eng`, `nor` and `swe` `.traineddata` are installed in
    `%APPDATA%\AudiverisLtd\audiveris\config\tessdata`, from **`tesseract-ocr/tessdata`**, which includes the
    legacy model that Audiveris needs. **Not** `tessdata_best` or `tessdata_fast` (LSTM only). `doctor` checks
    for them and stops if they're missing.
  - Turn on processing of lyrics, chord names and text. Turn off tablature/drums.
  - Bigger books can be split into movements, one `.mxl` per sheet/movement.
- Output: one `.mxl` per movement, plus the `.omr` project file. The `.omr` file lets someone reopen a
  piece in the Audiveris GUI and fix it there if needed.
- **Fallback engines**, chosen through an engine interface so they can be swapped later:
  - `homr` / `oemer` (open-source deep learning): fine for simple piano-only or single-staff pages, weak on full SATB systems.
  - Commercial (PlayScore 2, SmartScore, PhotoScore): a manual path for pieces Audiveris badly fails on.
    The pipeline accepts their MusicXML output at step 4.

### 4. Repair & normalize (the main value we add)
Audiveris output is close but has predictable choir/piano errors. Fix them with music21 + lxml.

First find the score layout from Audiveris's output, **for each system** (empty staves may be hidden), using
labels, clefs and bracket groups. This sorts the score into one of:
- **Open score**: 4 vocal staves + 2 piano staves
- **Closed score**: S/A on one staff, T/B on one staff (+ piano)
- **Vocal only** (a cappella), or **piano reduction for rehearsal**

1. **Part structure**: rename and re-instrument parts as Soprano, Alto, Tenor, Bass and Piano. Piano becomes
   **one part with 2 staves** (`<staves>2</staves>`), not two separate parts. Use the staff labels Audiveris read. If there
   are no labels, use staff order and range.
2. **Tenor clef**: OMR often reads treble-8vb as plain treble. Set clef G2 with `<clef-octave-change>-1`
   when the staff is labelled tenor, or when its notes sit about an octave too high for a tenor.
3. **Keep the PDF's layout.** Open score stays 4 parts. Closed score stays as 2 staves, each with **two
   voices**: stems up = voice 1 (S/T), stems down = voice 2 (A/B). Chords with shared stems become voice 1 +
   voice 2 with the same rhythm. Unisons get one notehead per voice. The part name copies the PDF's label
   (e.g. "Soprano Alto" / "S A"). Nothing gets split into separate parts.
4. **Rhythm check per measure**: the durations in each voice must add up to the time signature. Fix the
   usual causes (a missed augmentation dot, a missed tuplet, a missing rest). If there's no single clean fix,
   pad with a hidden rest and **flag** the measure.
5. **Measures line up across parts**: same count, same barlines, same key and time changes in every part.
   Copy key and time signatures across systems where OMR dropped them.
6. **Lyrics**: attach syllables to the right notes, fix hyphens and syllabic values (begin/middle/end),
   handle melismas (extend lines), and number the verses when there are several. Lyrics should only appear on
   vocal parts. Language-specific fixes for English and Norwegian:
   - repair æ/ø/å that OCR misread (e.g. `0`/`o/`→`ø`, `ae`→`æ`, `a°`→`å`) using a Norwegian word list
     and an English word list; check UTF-8 in the output
   - spell-check each reassembled word (syllables joined) against both word lists, and flag words that
     appear in neither
7. **Ties vs slurs, pickup measures, repeats, voltas, D.S./Coda**: check them, and fix where the evidence is clear.
8. **Header data**: title, composer, lyricist and tempo from step 1 (or the OCR text), written as MusicXML
   credits.
9. **Names and layout**: write part names and abbreviations as in the PDF, and system breaks
   (`<print new-system="yes">`, optional, on by default), into the MusicXML so MuseScore imports them.

### 5. Check (automatic QA)
- Validate against the MusicXML 4.0 XSD and check that music21 loads the file.
- Range check per voice (S C4–A5, A G3–E5, T C3–A4, B E2–E4, with some slack). Notes outside the range get
  flagged, since that usually means a wrong clef or octave.
- Leap check: a jump bigger than an octave in a vocal line gets flagged.
- Harmony check (optional): vertical sonorities that clash badly between the four voices at the same beat.
  This is a sign of a misread accidental.
- Every flag records page, system, measure, part and reason.

### 6. Build the MuseScore file
- `MuseScore4.exe -o out\<name>.mscz work\<name>\repaired.musicxml`. MuseScore's own MusicXML import does the conversion.
- Part names, system breaks and title credits already come from the MusicXML (step 4). Edit the `.mscx` inside
  the `.mscz` (it's a zip) **only for what MuseScore's import gets wrong**. Candidates to check:
  - **Instruments**: vocal staves should be MuseScore's choir instruments (Soprano/Alto/Tenor/Bass, or
    Women/Men for closed score) so ranges and the tenor's 8vb clef behave. Piano is the Piano instrument with 2 staves.
  - **Layout**: page size (A4 or Letter, read from the PDF), "Hide empty staves" turned on when the source does that.
  - **Title frame** and **chord symbols** above the piano (pop arrangements).
- Use the `.mscx` format of the installed MuseScore 4 version. A test opens the result again with
  `MuseScore4.exe --score-meta` / re-export to catch corrupted files.
- Record a hash of the `.mscz` as built. If the file on disk has changed since, it holds hand corrections:
  never overwrite it, write `<name>.rebuilt.mscz` instead.

### 7. Render back & compare
- `MuseScore4.exe -o <work>\render.pdf out\<name>.mscz`, then line it up page by page with the original images.
- Compare system by system (measure counts per system, and optionally a rough pixel/structure difference)
  to find dropped or duplicated measures.
- Optional: export MIDI to the work folder so you can listen and spot-check by ear. It's not a deliverable.

### 8. Report + review
- `out/<name>.report.html`: original page image and re-rendered page side by side, with flagged measures highlighted.
- A short summary: parts found, measure count, how many measures were flagged, and how confident the OMR was.
- People fix the remaining errors directly in the `.mscz` in MuseScore. If a piece is badly misread, fix it in
  Audiveris using the `.omr` project file and run `pdf2mscz rebuild`, which re-exports MusicXML from the
  `.omr` (end of step 3) and then runs steps 4–8. It does not overwrite a hand-edited `.mscz` (step 6).

## Project layout
```
pdf2musescore/
  pyproject.toml
  config/default.yaml          # DPI, OCR language, voice ranges, engine choice, tool paths
  src/pdf2musescore/
    cli.py                     # pdf2mscz convert|check|report
    ingest.py                  # step 1
    render.py                  # step 2
    engines/base.py            # OMR engine interface
    engines/audiveris.py       # step 3
    engines/external.py        # import MusicXML from other OMR tools
    repair/parts.py  clefs.py  voices.py  rhythm.py  lyrics.py  align.py   # step 4
    check.py                   # step 5
    compare.py                 # step 7 (MuseScore CLI)
    report.py                  # step 8
    mscz.py                    # step 6: MusicXML -> .mscz + .mscx fix-ups
  tests/
    corpus/                    # PDF + reference MusicXML pairs
    test_repair_*.py           # unit tests on small hand-made MusicXML snippets
```

CLI:
```
pdf2mscz convert score.pdf -o out/ --lang eng+nor      # -> out/score.mscz + report
pdf2mscz rebuild work/score/                            # re-export from .omr, then steps 4-8
pdf2mscz doctor                 # checks Audiveris, MuseScore, eng/nor/swe tessdata
pdf2mscz check out/score.mscz
pdf2mscz batch in_dir/ -o out/
```

## Test corpus & how we measure accuracy
- Collect 10–15 pieces (the test set below has only about seven so far) with **both a scanned PDF and a reference MusicXML file**. Two ways to get them:
  - **Real scans**: your own scanned scores, with a reference typed in by hand (or OMR output corrected by
    hand) for a few pages each. These are the pieces that count most.
  - **Synthetic scans**: take clean MusicXML (CPDL, your own MuseScore files), render it to PDF, print and scan
    it, or fake scan damage (blur, noise, skew, warping, low DPI). This makes lots of references cheaply.
- Cover: open vs closed score, with/without piano, single vs multiple verses, English and Norwegian lyrics,
  and good vs poor scan quality.
- Score with `musicdiff` and music21: note accuracy (pitch + duration), measure accuracy, lyric syllable accuracy,
  and the share of measures that come out clean.
- Run the corpus in CI/locally after every change to the repair rules, so we can see if accuracy drops.
- **Hold out 3–4 referenced pieces** that are never used to tune cleanup or repair rules, and report their
  scores separately.

## Milestones
| # | Deliverable | Done when |
|---|---|---|
| M1 | Skeleton + `doctor` + Audiveris wrapper (eng/nor/swe tessdata installed) | A scanned SATB+piano PDF goes through end-to-end headless and produces raw `.mxl` |
| M2 | Test corpus (real + synthetic scans) + accuracy scoring | Baseline numbers for raw Audiveris on the scans are recorded, and the go/no-go check below is passed |
| M3 | Scan cleanup chain (image extraction, staff-gap scaling, deskew, binarization) + tuning loop | Clear improvement in note accuracy over the M2 baseline |
| M4 | Repair: parts and labels as in the PDF, piano grand staff, tenor clef, measure alignment | Every corpus file opens in MuseScore with the same staff layout as the PDF |
| M5 | Repair: rhythm completeness, two-voice handling for closed score | ≥90% of measures rhythmically complete on good-quality scans, counted **before** hidden rests are added |
| M6 | Lyrics: eng+nor OCR, æøå repair, syllable alignment, word-list check | Lyric syllable accuracy measured and improved over baseline for both languages |
| M7 | Build `.mscz` + `.mscx` fix-ups (names, instruments, layout, title frame) | Every corpus file is a `.mscz` that opens in MuseScore 4 without warnings and with the PDF's staff layout |
| M8 | Checks + render-back + HTML review report | Flagged measures shown next to the original scan |

**Go/no-go after M2:** on a few pieces, time correcting the output against typing the piece in by hand, and
try one commercial engine (PlayScore 2, SmartScore or PhotoScore) on the same pages. Continue with M3–M8 on
Audiveris only if it compares well.

M1 already writes a basic `.mscz` (raw Audiveris → MuseScore CLI), so there is a usable file from day one.
M7 makes it tidy.

## Risks
- **Dense piano writing** (cross-staff beams, many voices, small notes) is the weakest area for OMR. Expect manual fixes there.
- **Lyrics OCR** in languages other than English, and with æøå/diacritics, depends on Tesseract language data.
  Hyphenation is often wrong.
- **Closed score** with shared stems and unisons is ambiguous. That's why flagging beats guessing.
- **Scanned, low-quality** sources may need a commercial OMR engine. The engine interface keeps that option open.
- Audiveris CLI options change between versions, so pin the version and record it in the report.

## Survey of the test folder (2026-12-30)
330 PDFs: **144 scanned**, 167 born-digital, 19 other. Scan resolution: 22 files < 150 DPI, 81 at 150–249
(most ~212), 30 at 250–349, 11 at ≥ 350. There are 167 `.mscz` and 8 `.xml` files, and 11 scanned PDFs have a
`.mscz`/`.xml` with a matching name.

What the scans show, and what that changes in the plan:
- **The number of staves changes from system to system** (empty staves hidden; T/B written as "Unis." on one staff).
  The layout can't be taken from the first system only. Step 4 matches staves to parts **for each system**,
  using labels, clefs and the bracket groups.
- **Pencil marks** (corrected lyrics, circles, crosses) appear in real photocopies (Piece B). A cleanup step
  that removes faint gray strokes off the staff before binarization (flagging the measures where marks were
  removed) is deferred until the M2 results show it matters.
- **Swedish lyrics** (å/ä/ö). Add `swe`
  as a third optional OCR language, and add ä/ö to the special-letter repair.
- **Chord symbols** above the piano in pop arrangements: keep them.
- **Clean "raster-born" PDFs** (purchased sheet music saved as images, e.g. Piece C 452 DPI, Piece K
  96 DPI). These are easy apart from resolution, so they make a good easier test group.
- **The reference files are not exact copies of the PDFs**: they may be vocal-only (Piece B: no piano), have
  repeats written out (Piece A: 40 measures), or have other part names (Piece C). Accuracy is therefore
  scored **only on vocal parts**, matched by pitch content and not by part name, with measure alignment through musicdiff.

### Test set
The pieces and their files are listed in `tests/corpus/corpus.yaml`, which is not in git.

Copy the test PDFs into `tests/corpus/` and keep it out of version control. They are copyrighted, and some
carry a buyer's name.

## M1 results (2026-12-30)
M1 is done: `pdf2mscz doctor` and `pdf2mscz convert` work, and a scanned SATB+piano PDF goes through headless.
The raw quality is the starting point for M2 and M3.

| Piece | Result |
|---|---|
| Piece A (scan, 1 p) | converts; clef errors, merged measures, many lyric errors (run with `eng+nor`, the text is Swedish) |
| Piece B (scan, 6 p) | Audiveris crashes on page 6, so the wrapper retries without it: 25 measures of 54; MuseScore reports errors |
| Piece B (clean export, 4 p) | 54 measures of 54, but 3 staves became 5 parts |
| Piece C (452 and 220 DPI, 13 p) | 96 measures of 96, piano as one 2-staff part; MuseScore reports errors in both |

Found along the way:
- A page that crashes Audiveris stops the export of the whole book. The wrapper skips it and reports it as missing.
- MuseScore rejects some raw output (incomplete measures). `.mscz` is then written with `-f` and a warning.
  Fixing this is M5.

## Engine change: homr (2026-12-30)
homr 1.0.0 is now the default engine; `--engine audiveris` selects Audiveris. This replaces the "Audiveris is the
main OMR engine" assumption above, including parts of steps 2, 3 and 8.

Share of vocal notes right in pitch and length, against the reference scores:

| Piece | Audiveris | homr | Note |
|---|---|---|---|
| Piece A (photocopy, 1 p) | 22% | 78-80% | |
| Piece B (photocopy, 6 p) | 15% (pages 1-2) | 91% (all pages), 70% (pages 1-2) | Audiveris crashes on page 6 |
| Piece C (raster-born, 13 p) | 88% | 85% | homr misreads pages 2 and 9 |

- **Step 3:** homr runs in its own environment (`.venv-homr`, `scripts/setup-homr.ps1`) on the GPU. It reads one
  page at a time. `repair/join.py` joins the pages, because homr's own join drops parts.
- **homr's limits:** no lyrics, no chord names, no octave clefs (tenor treble-8vb), no `.omr`-style project file
  to fix by hand. It sometimes reads 6/8 as 3/4, and sometimes takes two vocal staves for a piano.
- **Steps 2 / M3:** enlarging and cleaning the images made no difference to homr (one recipe, three pages).
  M3 is on hold.
- **Lyrics (M6):** must come from a second source (Audiveris or Tesseract) and be attached to homr's notes.
- **Step 8 `rebuild`:** only applies to Audiveris.

## Lyrics and scoring (2026-12-30)
**Lyrics with homr** (first version of M6): RapidOCR, from homr's environment, reads the same page image homr
uses, so words and note positions share coordinates. `repair/lyrics.py` gives each text line to the vocal staff
above it, treats stacked lines as verses and matches syllables to notes from left to right.

**Scoring** (core of M2): `pdf2mscz score` converts the pieces in `tests/corpus/corpus.yaml` (local, not in git)
and compares vocal notes and lyrics with the references. Baseline:

The current numbers are under "Milestone status" below.

**Pages homr gave up on:** when its systems did not fit each other (a staff missed, or a descant only in some
systems), homr read every staff as one part. The runner now retries the page with side margins, and if that fails
takes the extra staves to be on top (with a warning). This took Piece C from 85% to 95% of notes.
Piece B's measure count is above the reference mainly because the scan has a piano intro the reference lacks.

**Word repair:** `repair/words.py` detects the language (nb, sv or en) and, using `wordfreq`, fixes letters the
OCR mixes up (å/â, ö/ō, o/c ...). **Shared text:** in each bar, a staff with no text of its own takes that of the staff
above when both have the same rhythm (compared by onset in the bar, because homr's note positions are too rough).

**Known lyric gaps:** the OCR misses faint lines; bars where homr gets the rhythm of one staff wrong get no shared
text; `--lang` has no effect with homr.

**Scoring limit:** syllables are compared part by part. From bar 70 the Piece C reference has the shared text
in another part than our output, and it leaves out text that tenor/bass share with soprano/alto, so the score
says little about tenor/bass lyrics.

## Milestone status (2026-12-30)

| Milestone | Status | What is left |
|---|---|---|
| M1 skeleton and wrapper | Done | |
| M2 corpus and scoring | 13 pieces, 4 of them synthetic scans, 5 held out | **The go/no-go check needs a person:** time correcting against typing in, and try a commercial engine |
| M3 scan cleanup | `cleanup.py`, off by default | **Target not met:** no gain with homr on six pieces, and Piece A got worse |
| M4 parts and labels | Names from the labels, else from the layout; tenor clef; a lone staff goes to the top part | Which part a hidden staff belongs to is still a guess without labels. Piece I gets a spare empty part |
| M5 rhythm | 12 of 13 pieces have at least 90% of bars right before repair | Piece A (81%): real misreadings on a poor photocopy |
| M6 lyrics | OCR, detected noteheads, glued words split, extender lines, unknown words flagged | Piece A, Piece B and Piece F are at 50-56% on the right note. Chord symbols are not carried over: the OCR reads too few of them |
| M7 `.mscz` polish | Instruments, staff size and page breaks from the PDF, title and composer, empty staves hidden. Page count matches the PDF on 12 of 13 (Piece G: 7 for 5). No score needs MuseScore's force flag | A dedication can end up in the title or as composer (Piece E) |
| M8 checks and report | Range, leap, rhythm, word and printed-bar-number checks; HTML report | Bar numbers are compared with those printed on the page, not with a rendered copy |

Tried for M6 and not adopted: running the OCR on enlarged pages. Alone it gained up to 9 points on some pieces and
lost up to 4 on others; merged with the normal reading it gained 0-4 points and lost 1 on Piece E.

| Piece (homr) | Notes | Measures | Syllables found | On the right note |
|---|---|---|---|---|
| Piece A (photocopy) | 77% | 16/16 | 76% | 56% |
| Piece B (photocopy) | 90% | 60/54 | 57% | 50% |
| Piece C (raster PDF) | 96% | 96/96 | 85% | 79% |
| Piece D (raster PDF) | 95% | 109/109 | 78% | 72% |
| Piece E (scan) | 99% | 64/64 | 95% | 93% |
| Piece F (scan) | 73% | 71/68 | 55% | 50% |
| Piece G (synthetic) | 100% | 45/45 | 75% | 75% |
| Piece H (synthetic) | 100% | 40/40 | 87% | 87% |
| *Held out:* Piece I (scan) | 73% | 29/32 | 41% | 61% |
| *Held out:* Piece J (raster PDF) | 100% | 82/82 | 55% | 51% |
| *Held out:* Piece K (scan) | 100% | 91/91 | 82% | 80% |
| *Held out:* Piece L (synthetic) | 99% | 54/54 | 71% | 69% |
| *Held out:* Piece M (synthetic) | 100% | 41/41 | 88% | 37% |

Audiveris was last measured on the first three pieces only, with an earlier scorer. Piece I has more
syllables "on the right note" than "found" because the first compares note by note and the second the order of
the text part by part.

## Next step
1. The go/no-go check (M2), by a person.
2. Proofread a few converted scores and note which kinds of error cost most time.
3. Lyrics on Piece A, Piece B and Piece F.
4. Match hidden staves to parts per system using clefs (M4); that needs a change inside homr.

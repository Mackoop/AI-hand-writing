# Collecting letters

A note is assembled from your letters (glyphs). You collect them once, in one of
three places (UI labels are quoted in Polish, as they appear in the app):

| Method | Screen | When |
|---|---|---|
| Drawing on screen | “Pisz litery” (Write letters) | you have a tablet with a stylus, or a mouse is enough |
| Printable sheet | “Arkusz do druku” (Printable sheet) | you prefer pen and paper; one sheet covers the whole alphabet |
| Cutting from scans | “Skany notatek” (Note scans) | you have notebooks written in print letters (advanced) |

All letters go into one profile library (“Biblioteka liter”, Letter library).
The files live in `data/profiles/<id>/` and the database `data/handwriting.db` —
this is your private data, do not put it in the repository.

## Pisz litery (Write letters)

The **“Pisz litery”** screen fills the library without printing. It works with a
stylus (e.g. Apple Pencil), a finger and a mouse. The “tylko rysik” (stylus only)
option ignores a palm resting on the screen; it is on by default only on touch
screens.

On an iPad: start the app on the computer with `--host 0.0.0.0` and open
`http://COMPUTER_IP_ADDRESS:8501` on the iPad (same Wi‑Fi). The interface has no
login — do this only on a trusted network.

```bash
python -m handwriting.cli app --host 0.0.0.0
```

How the screen works:

- **“Uzupełniaj braki”** (Fill gaps) mode offers the next character with the
  fewest variants used for generation (target: 3 for lowercase letters and
  digits, 2 for the rest); set the range with categories, and “Pomiń znak”
  (Skip character) moves a character to the end of the queue;
  **“Wybrany znak”** (Chosen character) mode lets you pick any character or type your own;
- the canvas is split into **cells** — you write one variant in each, so one
  save adds several variants. The baseline and x-height are taken exactly from
  the canvas guide lines, and stroke width is matched to the rest of the
  library (stylus pressure changes it only slightly). Raw strokes go to
  `data/profiles/<id>/captures/`;
- below the canvas are **all variants of the character** at one scale, with the
  baseline and x-height line. Variants skipped during generation (outliers —
  see `docs/GENERATION.md`) are marked with the reason. “✅ Użyj” (Use) /
  “Nie używaj” (Don't use) changes the status in one tap, and “✏️ Edytuj” (Edit)
  lets you fix the character (e.g. an “o” saved as “ę”), the baseline, the
  x-height and the status, or delete the variant permanently;
- the **in-text preview** shows right away how the character looks in words,
  with the current generation settings.

The same variant panel is in “Biblioteka liter”.

## Arkusz do druku (Printable sheet)

In the app: the **“Arkusz do druku”** screen — download the PDF and upload the
filled-in scan in one place. The sheet (`handwriting/data/template_sheet.py`) is
an A4 PDF with:

- cells for every letter of the Polish alphabet (lowercase and uppercase, in
  several variants to fill in), digits, punctuation, brackets,
- optionally maths symbols and Greek letters,
- lines for copying short words (including a pangram with Polish characters)
  and sentences,
- optionally sample LaTeX equations to copy by hand.

Next to each maths exercise the sheet shows a large, typeset 2D formula (with a
real fraction bar, sub/superscripts, limits, root etc.). Beside it there is only
a smaller LaTeX source; the sheet does not print verbal descriptions like
“integral from 0 to 1”.

Every page has **four black square markers** in the corners and a binary
**page code** (20 bits: 12-bit sheet id + 5-bit page number + 3-bit checksum).
After printing, filling in and scanning (`handwriting/data/sheet_reader.py`), the
app recognises which sheet and page it is, corrects the perspective from the
markers and cuts out every cell/line with a known character or text —
**no manual transcription is needed**, because the sheet layout is stored in the
database (`sheet_layouts`) when the sheet is generated.

```bash
python -m handwriting.cli sheet --profile my_handwriting --out sheet.pdf
python -m handwriting.cli sheet --profile my_handwriting --out sheet.pdf --pages 2
```

Print, fill in with a dark pen (each character in its own frame, on the marked
baseline), scan at min. 200 DPI (300 recommended) and upload the scan on the
“Arkusz do druku” screen (or in “Skany notatek” — `kind: auto` in
`configs/data.yaml` detects the sheet automatically).

An empty cell (nothing written) is skipped without an error; a cell where the
character touches the frame edge is flagged as suspicious (it may have been
clipped) — check it by hand.

At the bottom of every page, above the page code, there is a line with the sheet
number and a request to star the project on GitHub. It does not interfere with
reading.

## Skany notatek (Note scans, advanced)

You can cut letters out of your own notebooks: upload scans, transcribe the line
text (by hand or with Claude), approve the lines, then in “Biblioteka liter”
click **“Wytnij znaki z zatwierdzonych linii”** (Cut characters from approved
lines). It works for print letters; joined-up writing cuts poorly — use the
sheet instead.

### Scanning — recommendations

- **Resolution**: 300 DPI (minimum 200 DPI). PDF import renders pages at this
  DPI (`configs/data.yaml` → `import.pdf_dpi`, default 300).
- **Light**: even, without the shadow of the phone/camera and without flash
  reflections on the paper — preprocessing evens out lighting, but strong
  shadows and reflections can distort segmentation.
- **Paper**: lying flat; for a phone photo (not a flatbed scan) the app tries to
  detect the page outline and correct the perspective
  (`preprocessing.perspective: auto`).
- **Pen**: dark ink with good contrast against the paper — navy or black is
  best. Very light pens (pastel gel pens) reduce binarisation quality.
- Scans/photos may be in any orientation — automatic 90°/180° rotation
  detection (`preprocessing.auto_orient`) tries to fix it.

### Formats and import validation

Supported: **PNG, JPG/JPEG, multi-page PDF** and folders containing these files
(recursively, option `import.recursive`). Import (`handwriting/data/importer.py`)
checks in order:

1. the file extension (unsupported → a clear error),
2. that the file exists and is not empty, and the size limit
   (`import.max_file_size_mb`, default 300 MB),
3. **magic bytes** — the content must match the extension (a `.png` file with
   other content is rejected as corrupted),
4. that the image/PDF can be opened (PDF also: no password, at least one page).

Duplicates (the same file by SHA-256, within a profile) are detected and skipped
on re-import. **Original files are never modified or deleted** — they are copied
unchanged to `data/profiles/<id>/raw/`; PDF pages are also rendered to PNG in
`data/profiles/<id>/pages/`.

### Preprocessing

A step run on every page (`handwriting/data/preprocessing.py`), configured in
`configs/data.yaml` → `preprocessing`:

| Option | Default | What it does |
|---|---|---|
| `auto_orient` | `true` | detects 90° rotation (vertical text lines) and upside-down pages (heuristic: Latin script has more ink above the line than below it) |
| `rotation` | `0` | extra, manually forced rotation: `0`/`90`/`180`/`270` |
| `deskew` | `true` | straightens a slight page skew (searches for the angle that maximises the sharpness of the horizontal projection) |
| `max_skew_deg` | `8.0` | maximum skew angle searched |
| `perspective` | `auto` | `auto`: detects the page outline in a photo and corrects perspective; `off`: disabled (not needed for flatbed scans) |
| `normalize_contrast` | `true` | evens out uneven lighting (divides by the estimated background) and stretches contrast |
| `denoise` | `true` | denoising (Non-Local Means) + removal of isolated noise dots |
| `denoise_strength` | `5` | denoising strength (0 = off) |
| `remove_ruled_lines` | `false` | removes notebook lines/grid |
| `ruled_line_mode` | `horizontal` | `horizontal` (lined notebook) or `grid` (squared — also removes vertical lines) |
| `detect_text_area` | `true` | detects the rectangle containing the writing (to crop scan margins) |

#### What ruled-line removal deliberately keeps

Line removal (`remove_ruled_lines`) is deliberately conservative: only a
**long** (≥ 50% of page width/height) and **thin** segment counts as a notebook
line. Everything handwriting puts across such a line — **fraction bars, minus
signs, underlines, horizontal parts of letters** (e.g. the cross-bar of “t”,
“f”) — is detected as ink crossing it and is **never removed with the line**;
only the line itself is removed where nothing crosses it. In addition, where the
line is clearly darker than typical printing (close to the ink colour), that part
is kept too. The option is **off** by default (`false`) — turn it on deliberately
for notes written on lined or squared paper.

### Segmentation

`handwriting/data/segmentation.py` splits the processed page into:

- **text lines** — connected ink components assigned to lines from a smoothed
  horizontal projection profile (not by cutting rectangles), so descenders,
  ascenders and Polish diacritics stay with the right line, and pixels of
  neighbouring lines are whitened in the crop;
- **words** — within a line, from gaps between ink columns; if the line
  transcription is already known, the number of gaps is matched to the number of
  words, and the split is marked as *confident* only when the boundary gaps are
  clearly wider than the others. The word split is used for comparisons in
  evaluation (`evaluate`); letters are cut from whole lines
  (`segmentation.split_words`).

Parameters: `min_line_height_px` (10), `line_padding_px` (6),
`min_component_area` (8), `split_words` (`true`), `word_gap_factor` (0.45).

**Joined-up (cursive)** writing, where letters touch, cannot be split
automatically into single glyphs (the number of detected shapes differs from the
number of characters in the transcription) — for such writing collect glyphs
with the **printable sheet** (above), where every character is written
separately in a frame.

### Transcribing and approving lines

Letters are cut only from **approved** lines. The fastest path:
“Skany notatek” → “2. Przepisz linie” (Transcribe lines) → **“Szybkie
zatwierdzanie”** (Quick approval):

1. **Rozpoznaj tekst** (Recognise text; optional, must be enabled in Settings
   and needs an Anthropic API key) — images of lines without a transcription are
   sent to Claude, and the recognised text is saved as a suggestion (`notes`:
   “Claude: propozycja do sprawdzenia”). Lines where Claude found no writing
   (drawings, crossings-out) can be rejected with one button. Module:
   `handwriting/data/transcription.py`.
2. **Check and approve** — each line is shown with word boxes and the text above
   each box, so you see both the transcription and the split at a glance. Fix the
   text in the field under the image (Enter saves and re-cuts the line).
   “Zatwierdź zaznaczone” (Approve selected) approves the lines **together with
   the word split**. The list also includes already approved lines whose word
   split has not been confirmed.

In the **“Edytor linii”** (Line editor), “Zatwierdź i dalej” (Approve and next)
also approves the split shown in the image. When the number of cut words does not
match the transcription (or the split is wrong), the **“Popraw podział na
słowa”** (Fix word split) section shows numbered gaps between ink columns — click
the numbers of the gaps that separate words and save
(`DataPreparation.set_word_boundaries`). Lines with no empty column between
words (words overlap) cannot be cut this way — use “Podziel fragment” (Split
fragment) or reject the line.

### Sample format and JSONL export

Each line sample has these fields (`handwriting/data/repository.py`, `Sample.export_record`):

```json
{
  "sample_id": "s_ab12cd34",
  "writer_id": "my_handwriting",
  "source_page_id": "pg_9f8e7d6c",
  "image_path": "profiles/my_handwriting/lines/....png",
  "transcription": "Wynik: 12,5 ± 0,3.",
  "content_type": "text",
  "approved": true
}
```

For maths, `content_type` is `"math"` and `transcription` holds the LaTeX code
(without surrounding `$`):

```json
{
  "sample_id": "s_11aa22bb",
  "writer_id": "my_handwriting",
  "source_page_id": "pg_9f8e7d6c",
  "image_path": "profiles/my_handwriting/lines/....png",
  "transcription": "\\frac{x}{2}",
  "content_type": "math",
  "approved": false
}
```

Export a profile's whole dataset to JSONL (one JSON record per line):

```bash
python -m handwriting.cli samples export --profile my_handwriting --out dataset.jsonl
python -m handwriting.cli samples export --profile my_handwriting --out dataset_all.jsonl --all   # including unapproved/rejected
```

#### Statuses and filters

A line sample has the status `pending` (default after segmentation), `approved`
or `rejected`. Filters available in the editor (“Skany notatek” → “2. Przepisz
linie”) and in `samples list --filter ...`:

| Filter | Meaning |
|---|---|
| `all` | all samples |
| `unapproved` | status ≠ `approved` (i.e. `pending` or `rejected`) |
| `missing` | empty transcription |
| `text` | `content_type = text` |
| `math` | `content_type = math` |
| `problem` | the transcription contains a character outside the supported set (`handwriting.core.charset.SUPPORTED_CHARS`) or an uncertainty marker (`?`, `□`, `[?]`, `�`) |

CLI: `samples list --profile P [--filter ...]`,
`samples set SAMPLE_ID [--text T] [--type text|math] [--approve|--reject]`.

### Glyph extraction

Besides the sheet, single-character glyphs can also be obtained automatically
from transcribed lines of **print** (separated) writing
(`handwriting/data/glyph_extraction.py`): ink components are grouped into
character “blobs” (dots over i/j, diacritics and letter parts stay with their
letter) and — **only if the number of blobs exactly matches the number of
characters in the transcription** — each blob is assigned to a character.
Otherwise (typically: joined-up writing) the extraction is rejected with a
message that it is probably cursive and the sheet should be used. Glyphs can
also be added by hand from a single image of one character (`glyphs extract`,
`glyphs list` in the CLI). In the app: “Biblioteka liter” → “Wytnij znaki z
zatwierdzonych linii”. Without a given baseline, the app estimates it from the
bottom of the ink (with a correction for letters with descenders: g, j, p, y,
ą, ę…).

## Alphabet coverage categories

Coverage analysis (`handwriting/core/charset.py`, `handwriting/data/coverage.py`)
counts occurrences in approved transcriptions and the number of approved glyphs
in the library, in these categories:

| Category | Characters |
|---|---|
| Lowercase letters | `aąbcćdeęfghijklłmnńoóprsśtuwyzźż` |
| Uppercase letters | `AĄBCĆDEĘFGHIJKLŁMNŃOÓPRSŚTUWYZŹŻ` |
| Letters outside the Polish alphabet | `q v x Q V X` (foreign words, variable names, units) |
| Digits | `0123456789` |
| Punctuation | `. , : ; ! ? - ' " … / ` |
| Brackets | `( ) [ ] { }` |
| Maths symbols | `+ − = < > ≤ ≥ ≠ ≈ ± × ÷ · ∞ ∫ ∑ ∏ √ ∂ ∇ ∈ ∉ ⊂ ⊆ ∪ ∩ ∀ ∃ → ← ⇒ ⇔ \| % °` |
| Greek letters | `αβγδεζηθικλμνξπρστυφχψω ΓΔΘΛΞΠΣΦΨΩ` |

A character with no occurrences is “missing”, below the rarity threshold
(default 3) it is “rare”, above it “ok”. The report also shows how many of each
character are only in transcriptions and how many are ready glyphs. Glyphs are
what counts for notes: every character needs at least one variant, otherwise it
is reported as missing. Occurrences in transcriptions only show what letters can
still be cut out.

## How many letters to collect

- Minimum: all lowercase and uppercase letters of the Polish alphabet, digits
  and basic punctuation.
- Best: 2–3 variants per character (sheet defaults: lowercase 3, uppercase 2,
  digits 3, others 2). More variants = more natural handwriting.
- For formulas: maths symbols and Greek letters (the “Pokrycie alfabetu”
  (Alphabet coverage) tab shows what is missing).

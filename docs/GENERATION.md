# Generating notes

UI labels are quoted in Polish, as they appear in the app.

## Note format

A note is a plain text file in a small, documented subset of Markdown
(`handwriting/generation/document.py`). Supported elements:

| Syntax | Meaning |
|---|---|
| `# Text`, `## Text`, `### Text` | heading, level 1–3 |
| plain lines of text | paragraph — consecutive non-empty lines are joined with a space into one paragraph |
| line ending with a single `\` (not at the end of a paragraph) | forced line break inside a paragraph |
| `- text`, `* text`, `+ text` | list item; indent ≥ 2 spaces = sub-item (nesting) |
| `1. text`, `2) text` | numbered list |
| `$...$` | **inline** formula; `\$` gives a literal dollar sign |
| `` $$ ... $$ `` (on one line or several) | **display** formula (centred, larger) |
| `\newpage` or `<!-- pagebreak -->` (whole line) | manual page break |
| `---`, `***`, `___` (line on its own, outside a paragraph) | hand-drawn horizontal rule |
| empty line | end of paragraph |

Everything else is plain paragraph text. Text is normalised before generation
(NFC; typographic quotes, dashes and ellipses mapped to simpler equivalents).

### Full example (`examples/notatka.md`)

The example is in Polish, like the app.

```markdown
# Analiza matematyczna — wykład 3

## Granica funkcji

Mówimy, że funkcja $f$ ma w punkcie $x_0$ granicę $g$, jeżeli dla każdego
ciągu $x_n \to x_0$ zachodzi $f(x_n) \to g$.

Najważniejsze granice:

- $\lim_{x \to 0} \frac{\sin x}{x} = 1$
- $\lim_{n \to \infty} \left(1 + \frac{1}{n}\right)^n = e$
  - liczba $e \approx 2,718$
- granica sumy to suma granic

1. Sprawdź dziedzinę funkcji.
2. Podstaw wartość graniczną.
3. Gdy wychodzi symbol $\frac{0}{0}$, przekształć wyrażenie.

---

## Całka oznaczona

Pole pod wykresem funkcji $f(x) = x^2$ na przedziale $[0, 1]$:

$$
\int_0^1 x^2\,dx = \frac{1}{3}
$$

\newpage

## Szeregi

Szereg harmoniczny jest rozbieżny, ale szereg odwrotności kwadratów jest zbieżny:

$$
\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}
$$

Zadanie domowe: udowodnij, że $\sqrt{2}$ nie jest liczbą wymierną.\
Termin: przyszły czwartek.
```

## Page settings (`configs/generate.yaml` → `page`)

| Field | Default | Description |
|---|---|---|
| `size` | `A4` | `A4` / `A5` / `custom` |
| `width_mm`, `height_mm` | `210`, `297` | dimensions for `size: custom` |
| `orientation` | `portrait` | `portrait` / `landscape` |
| `dpi` | `200` | render resolution (300 for print, 150–200 for preview/tablet) |
| `margin_top_mm` / `_bottom_mm` / `_left_mm` / `_right_mm` | `20` / `18` / `22` / `15` | margins |
| `line_height_mm` | `8.0` | distance between baselines (a typical lined notebook: ~8 mm) |
| `x_height_mm` | `2.4` | writing size (height of a lowercase x) |
| `line_spacing` | `1.0` | line spacing multiplier |
| `max_text_width_mm` | `null` | optional extra limit on text width |
| `paper` | `white` | `white` / `lined` / `grid` |
| `paper_color`, `ink_color`, `line_color`, `margin_line_color` | see file | `#RRGGBB` colours |
| `grid_size_mm` | `5.0` | grid cell size for `paper: grid` |
| `margin_line` | `false` | vertical red margin line (as in a notebook) |
| `paragraph_spacing` | `0.5` | extra space after a paragraph, in lines |
| `list_indent_mm` | `6.0` | indent per list nesting level |
| `star_footer` | `true` | footer at the bottom of every page: “★ Wygenerowano w AI-hand-writing · Przydało się? Zostaw gwiazdkę: github.com/Mackoop/AI-hand-writing” (“Generated with AI-hand-writing · Useful? Leave a star”; small, grey, in the bottom margin; in the app: Notatka → “Stopka…” checkbox) |

## Controlled natural variation (`variation`)

`enabled` turns all effects on or off at once. Each effect also has its own
switch (`*_on`) and strength — a disabled effect keeps its strength, so you can
compare “with” and “without” in one click (in the app: Notatka →
“Naturalność pisma”).

| Switch | Strength (default) | Description |
|---|---|---|
| `slant_on` | `slant_jitter_deg` (`0.5`) | random deviation of letter slant |
| `size_on` | `size_jitter` (`0.02`) | random change in character size |
| `letter_spacing_on` | `letter_spacing_jitter` (`0.12`) | random change in spacing between letters |
| `vertical_on` | `vertical_jitter` (`0.024`) | vertical jitter of character position (relative to x-height) |
| `warp_on` | `glyph.elastic_warp` (`0.035`) | subtle deformation of each letter's shape; **off by default**, because letters look bent |
| `word_spacing_on` | `word_spacing_jitter` (`0.15`) | random change in spacing between words |
| `baseline_drift_on` | `baseline_drift_mm` (`0.45`) | amplitude of the baseline “wave” |
| `line_angle_on` | `line_angle_deg` (`0.35`) | random tilt of the whole line |
| `line_end_raggedness_on` | `line_end_raggedness_mm` (`6.0`) | irregular line ends when wrapping |

Variation is deliberately small and deterministic for a given seed —
regenerating the same line or page with the same seed gives an identical
result; it changes only after “Regeneruj” (Regenerate). Letter-variant choice
and each effect use separate random streams, so with the same seed toggling one
effect changes only that effect — same letters, same other effects.

Slant, size change, deformation and offset are computed as a single transform
at scan resolution, and only then is the letter scaled down to its target size.
Strokes stay sharp even with small writing, and letters sit on the line with
sub-pixel accuracy.

Variation is hierarchical, as in real handwriting: most of `size_jitter`,
`slant_jitter_deg` and `letter_spacing_jitter` is drawn once per word (one hand
movement), and only a smaller part per letter. `vertical_jitter` changes
smoothly along a word, so letters don't “jump” independently.

## Glyph composition (`glyph`)

| Field | Default | Description |
|---|---|---|
| `harmonize` | `true` | before composing, tidies an in-memory copy of the library (nothing changes on disk): puts letters without descenders on the baseline, places punctuation and operators at the right height (period, colon, “!”, “?” and “…” on the line, comma slightly below it, hyphen, “+”, “=”, “→” at half letter height — in sheet cells such characters often “float”), matches the scale of glyphs cut from lines to sheet glyphs, reduces extreme size differences between x-height letters and skips outlier variants |
| `stroke_normalization` | `0.8` | how strongly to even out stroke width towards the profile median (0 = as scanned) |
| `elastic_warp` | `0.035` | strength of a subtle, smooth deformation of each letter (× x-height) — the same variant never looks like a copy; switch: `variation.warp_on` (off by default) |
| `ink_texture` | `0.1` | uneven ink saturation (0 = uniform colour) |

Outlier variants are, for example, a glyph cut automatically from a line that
looks completely different from the other variants of the character, “ę”
without its tail or “i” without its dot. At least one variant of every
character is always kept. Glyphs cut from lines are also picked less often if
the character has at least two variants from a sheet or added by hand. The
number of skipped variants goes to the log (`logs/app.log`); to get rid of a bad
glyph permanently, delete it in “Biblioteka liter”.

## How text is produced

Every word is assembled from your letters (glyphs) in the profile library — no
neural network. For each character one of its variants is picked, then a small,
controlled variation is applied (table above).

**Honest limitations:**
- The result is only as good as the letter library. With one variant per
  character the repetition is easy to spot — write 2–3 variants of every character.
- Letters are not joined with a stroke as in cursive; print or semi-print
  writing looks best.
- Formulas are composed structurally from the same glyphs (fractions,
  sub/superscripts, roots etc. — see below).

## Missing-character policy — never silent

`glyph.missing_glyph_policy` (`configs/generate.yaml`):

| Value | Behaviour |
|---|---|
| `font` (default) | character drawn in a regular TrueType font + warning “this is NOT handwriting” |
| `placeholder` | an empty placeholder rectangle + warning |
| `skip` | character skipped + warning |
| `error` | generation stops with an error |

Polish letters with diacritics that are missing from the library are, where
possible, **composed** from the base letter and a drawn diacritic
(`compose_diacritics: true`) — always with a warning that this happened. None of
these paths replaces a character silently: every deviation goes into the list of
warnings attached to the result and shown in the UI/CLI.

## Regeneration

“Regeneruj linię” (Regenerate line) and “Regeneruj stronę” (Regenerate page) draw
a new variant of the same content (a new seed derived from the previous one —
`derive_seed(seed, "regen", n)`), keeping the layout of the rest of the
document; further clicks give further deterministic variants. CLI equivalent:
`generate --seed N` (whole document) — regenerating a single line or page is
available on the “Notatka” screen.

## Export

```bash
python -m handwriting.cli generate --profile my_handwriting --input examples/notatka.md --out outputs/note.pdf
python -m handwriting.cli generate --profile my_handwriting --input examples/notatka.md --out outputs/page.png
python -m handwriting.cli generate --profile my_handwriting --input examples/notatka.md --out outputs/pages/
python -m handwriting.cli generate --profile my_handwriting --text "A short note." --out outputs/test.png --seed 7
```

- `.pdf` → one multi-page PDF file (good enough for printing, reading on a
  tablet and archiving — pages are embedded at the original `dpi`).
- `.png` with one page → a single file; with several pages → `<name>_001.png`, `<name>_002.png`, …
- a folder (no extension) → one PNG per page in that folder.

## Supported LaTeX subset

**This is not full LaTeX** — only the documented subset below is supported
(`handwriting/math/symbols.py`, `handwriting/math/parser.py`). In the “Pojedynczy
wzór” (Single formula) mode and the CLI `math` command, type the formula without
surrounding `$`/`$$`; inside a note, put it between `$...$` or `$$...$$`.

### Structure (layout first, then glyphs)

The parser builds a tree of the mathematical structure (fractions,
sub/superscripts, roots, operators with limits, delimiters), and only the 2D
layout (`handwriting/math/layout.py`) places the glyphs — a formula is **never**
generated as a flat sequence of characters.

- **Sub/superscripts**: `x^2`, `x_i`, `x_i^2`, `x''` (apostrophes → prime); a
  double superscript/subscript (`x^2^3`) is an error — group with braces.
- **Fractions**: `\frac{numerator}{denominator}`, `\dfrac{...}{...}` (display
  style), `\tfrac{...}{...}` (text style), `\cfrac{...}{...}` (treated like
  `\frac` — no real continued-fraction layout).
- **Binomial coefficient**: `\binom{n}{k}`.
- **Roots**: `\sqrt{x}`, `\sqrt[n]{x}` (n-th root).
- **Large operators with limits** (`\sum`, `\prod`, `\coprod`, `\bigcup`,
  `\bigcap` — limits above/below the symbol in display mode) and **integrals**
  (`\int`, `\iint`, `\iiint`, `\oint` — limits as super/subscripts next to the
  symbol, not above/below it): `\sum_{n=1}^{\infty}`, `\int_0^1 ... \,dx`.
- **Functions** (upright, spaced like an operator): `\sin \cos \tan \tg \cot
  \ctg \sec \csc \arcsin \arccos \arctan \arctg \sinh \cosh \tanh \log \ln
  \lg \exp \det \dim \ker \deg \arg` (no limits) and `\gcd \lim \max \min
  \sup \inf \limsup \liminf` (limits below the symbol in display mode,
  e.g. `\lim_{x \to 0}`).
- **Delimiters**: `\left` / `\right` paired with any of: `( ) [ ] \{ \} | \|`
  (full vertical bar), `.` (empty/invisible delimiter), `\langle \rangle`,
  `\lfloor \rfloor`, `\lceil \rceil` — the height adapts to the content.
- **Accents**: `\overline \bar \vec \hat \widehat \underline \dot \tilde`
  (drawn as strokes above/below the content, not as separate glyphs).
- **Upright text**: `\text{...} \mathrm{...} \textrm{...}
  \operatorname{...} \mathit{...} \textit{...} \mathbf{...} \textbf{...}
  \mbox{...}` — the content is rendered in the profile's handwriting (no real
  bold/italic — it is still the same handwriting).
- **Spacing**: `\,` (0.17em), `\:` (0.22em), `\;` (0.28em), `\!` (negative,
  0.17em), `\quad` (1em), `\qquad` (2em), `~` (non-breaking space),
  `\enspace`, `\thinspace`.
- Commands accepted with no visual effect (so a formula pasted from elsewhere
  does not fail): `\displaystyle \textstyle \limits \nolimits \left. \right.
  \big \Big \bigg \Bigg`.

### Symbols (full tables — `handwriting/math/symbols.py`)

**Greek letters** — lowercase: `\alpha \beta \gamma \delta \epsilon \varepsilon
\zeta \eta \theta \vartheta \iota \kappa \lambda \mu \nu \xi \pi \rho \sigma
\tau \upsilon \phi \varphi \chi \psi \omega`; uppercase (only those that look
different from Latin letters): `\Gamma \Delta \Theta \Lambda \Xi \Pi \Sigma
\Phi \Psi \Omega`.

**Binary operators** (binary spacing): `\cdot \times \div \pm \mp \cup \cap
\setminus \circ \ast` → `· × ÷ ± ∓ ∪ ∩ ∖ ∘ ∗`.

**Relations** (relation spacing, wider): `\leq \le \geq \ge \neq \ne \approx
\equiv \sim \to \rightarrow \leftarrow \gets \Rightarrow \implies \Leftarrow
\Leftrightarrow \iff \mapsto \in \notin \subset \subseteq \supset \supseteq
\perp \parallel \propto \ll \gg` → `≤ ≥ ≠ ≈ ≡ ∼ → ← ⇒ ⇐ ⇔ ↦ ∈ ∉ ⊂ ⊆ ⊃ ⊇ ⊥ ∥ ∝
≪ ≫`.

**Ordinary symbols**: `\infty \partial \nabla \forall \exists \emptyset
\varnothing \prime \degree \angle \triangle \neg \ldots \dots \cdots \hbar
\ell` → `∞ ∂ ∇ ∀ ∃ ∅ ∅ ′ ° ∠ △ ¬ … … ⋯ ħ ℓ`; and literal `\% \$ \# \& \_ \{
\} \|` → `% $ # & _ { } ‖`.

**Characters typed directly** (without `\`) are also recognised and spaced
correctly: `+ − = < > ≤ ≥ ≠ ≈ ≡ ∼ → ← ⇒ ⇐ ⇔ ↦ ∈ ∉ ⊂ ⊆ ⊃ ⊇ ⊥ ∥ ∝ ≪ ≫ : ( ) [ ]
{ } ⟨ ⌊ ⌈ ⟩ ⌋ ⌉ , ;`. A plain `-` is read as minus (`−`) and `*` as `·`; a
minus/plus at the start of an expression or after another operator is
automatically treated as unary (no extra spacing).

### What this subset does NOT support

- environments (`\begin{...}...\end{...}`) — matrices, `align`, `cases` etc.,
- custom macros (`\newcommand`), packages, colours, fonts other than the text
  commands listed above,
- `\overbrace`, `\underbrace`, `\boxed`, `\cancel` and other decorations,
- automatic bracket sizing without `\left`/`\right` (a bare `(` does not grow
  with its content),
- arbitrary Unicode symbols outside the tables above typed directly into LaTeX
  (they are treated as ordinary “ord” characters, with no guarantee that the
  profile has a glyph for them).

If the profile library has no glyph for a symbol or bracket used, the formula
is still generated: large operators, brackets and unrecognised symbols have a
procedural stroke drawing as a fallback — always with a warning like
“Symbol „∑” narysowano kreskami (brak odręcznego glifu w bibliotece)” (symbol
drawn with strokes, no handwritten glyph in the library).

### Handwriting variation in formulas

A formula has no separate randomness of its own. Its handwritten glyphs vary
exactly like the letters of a word, with the same switches (`variation`,
`glyph.elastic_warp`, `glyph.ink_texture`; in “Pojedynczy wzór” mode: the
“Zmienność pisma i glify” panel). A whole formula is one hand movement: most of
the size, slant and spacing change is shared by the whole formula, and a smaller
part is drawn per character. The vertical position changes smoothly from
character to character, and `letter_spacing_jitter` changes the spacing between
formula elements. The fraction bar, root sign, tall brackets and stroke-drawn
symbols are clean: no jitter, tilt or variable width. With the same seed,
toggling an effect changes only that effect, and the formula keeps the same
character variants.

In “Notatka → Pojedynczy wzór” mode, the “Zmienność pisma i glify” panel shows
the same settings as the note (writing size, dpi and colours are shared too), so
the formula looks the same as in a note. Word and line effects (baseline wave,
line tilt) apply to formulas inside notes and are set in “Notatka” mode.

### Errors and their messages

Parse errors (`LatexParseError`) always give the **position** of the character
in the source (counted from 1) and a hint pointing to this document. Messages
are in Polish, e.g.:

```
Nieobsługiwane polecenie „\begin” (pozycja 12)
Wskazówka: Obsługiwany podzbiór LaTeX opisano w docs/GENERATION.md (sekcja „Supported LaTeX subset”).
```

Other typical messages: missing argument after `\frac`/`\sqrt`/`\binom`, double
superscript/subscript without braces, missing closing `}`, `\right` without a
matching `\left`, unsupported delimiter after `\left`/`\right`, empty formula.
If a formula in a note (`$...$`/`$$...$$`) fails to parse, the document is not
rejected — that one formula is inserted as plain source text with a warning; a
separate `cli math` call on a bad formula ends with an error and exit code 1.

```bash
python -m handwriting.cli math --profile my_handwriting "\frac{x+1}{2}" --out formula.png
python -m handwriting.cli math --profile my_handwriting "a^2 + b^2 = c^2" --out formula_inline.png --inline
```

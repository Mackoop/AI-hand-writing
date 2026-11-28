**English** | [Polski](README.pl.md)

# ✍️ AI-hand-writing

Notes in **your own handwriting**. Collect your letters (glyphs) once, then turn
any text and LaTeX formulas into handwritten pages you can download as PDF or PNG.
Runs locally on your computer. No neural network, no GPU, no account.

> ⭐ **Useful? Leave a star.** The project is free; a star helps other students
> find it. How: [“Star” section](#-star).

The app interface is in Polish and is tuned for the Polish alphabet (ą, ć, ę, ł, ń, ó, ś, ź, ż),
but any text you can write letter by letter works.

## Features

| Feature | Description |
|---|---|
| Letter collection | Draw on screen (stylus, finger, mouse) or fill in a printable sheet and upload a scan |
| Notes | Markdown: headings, paragraphs, lists, rules, page breaks |
| Formulas | LaTeX subset: fractions, sub/superscripts, roots, sums, integrals, limits, Greek letters |
| Natural look | Several variants per letter, small variation in size, slant and spacing |
| Paper | Plain, lined, grid; A4, A5 or custom size |
| Export | PDF (multi-page) and PNG |
| Honesty | A missing character is never replaced silently — you always get a warning |

What it is **not**: it is not a font, and this version has no neural network.
Text is assembled from your letters, so the result is only as good as your letters.
Cursive (joined-up) writing comes out worse than print.

## Quick start

**Don't want to install anything?** Create your own handwriting and generate notes online at
**https://handwriting.aiegio.com**. The steps below are for the local version.

You need Python 3.10 or newer ([python.org](https://www.python.org/downloads/)).

**1. Download the project** — no GitHub account needed:
- in the browser: green **Code** button → **Download ZIP**, then unzip, or
- in a terminal: `git clone https://github.com/Mackoop/AI-hand-writing.git`

**2. Install** (in the project folder):

```bash
python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Faster with [uv](https://docs.astral.sh/uv/): `uv venv --python 3.11 && uv pip install -e ".[dev]"`.

**3. Run:**

```bash
python -m handwriting.cli app
```

The browser opens at http://127.0.0.1:8501. Stop with `Ctrl+C` in the terminal.
Details and install problems: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## How to use

Screen names are shown as they appear in the app (Polish), with a translation.

1. **Start** — create a handwriting profile (e.g. “My handwriting”).
2. **Collect letters** — one way is enough:
   - **Pisz litery** (Write letters) — draw characters on screen; a queue suggests the missing ones.
   - **Arkusz do druku** (Printable sheet) — download a PDF, fill it in with a pen, upload a scan or photo.
3. **Biblioteka liter** (Letter library) — delete bad letters, check what is missing.
4. **Notatka** (Note) — type text and formulas, click **Generuj** (Generate), download the PDF.

Write every character 2–3 times — then the text does not look like a font.

Example note:

```markdown
# Limit of a function

We say that $f$ has the limit $g$ at $x_0$ if $f(x_n) \to g$.

- $\lim_{x \to 0} \frac{\sin x}{x} = 1$
- the derivative of a sum is the sum of the derivatives

$$
\int_0^1 x^2\,dx = \frac{1}{3}
$$
```

Full syntax, page settings and LaTeX: [docs/GENERATION.md](docs/GENERATION.md).

## ⭐ Star

You can use the project without a GitHub account. If it helped you, leave a star:

1. Open https://github.com/Mackoop/AI-hand-writing in your browser.
2. Sign in to GitHub (the account is free).
3. Click the **☆ Star** button in the top-right corner of the repository page.

The app reminds you at startup and in the sidebar, and generated pages and
sheets have a small footer with the project address. Clicking
“Gwiazdka już jest ⭐” (I already starred) in the app hides the reminders. You can
turn off the footer on notes in **Notatka** → “Stopka…” (Footer).

## Working with an AI agent (Claude Code, Codex, Cursor…)

The repository has instructions for agents: [AGENTS.md](AGENTS.md) (Claude Code reads
them through [CLAUDE.md](CLAUDE.md)). You can simply ask the agent to
“install and run this project” or “add support for the `\oint` symbol”.

## Privacy

- Your letters, scans and notes stay on your computer, in `data/` and `outputs/`.
- These folders are in `.gitignore` — do not upload them to the repository or anywhere else.
- The online version (https://handwriting.aiegio.com) is a separate service: there your letters are stored on its server.
- In the local version, the only exception, off by default: recognising text on scans with Claude
  (Ustawienia (Settings) → “Rozpoznawanie pisma”). It sends only the images of the selected lines.

## Documentation

| File | Contents |
|---|---|
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Installation (Windows, macOS, Linux), extras, tests |
| [docs/USAGE.md](docs/USAGE.md) | App screens, iPad on the local network, command line |
| [docs/COLLECTING_LETTERS.md](docs/COLLECTING_LETTERS.md) | Collecting letters: screen, printable sheet, note scans |
| [docs/GENERATION.md](docs/GENERATION.md) | Note syntax, page settings, variation, LaTeX |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common problems and fixes |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md) — **non-commercial** use only.

| Allowed | Not allowed without the author's permission |
|---|---|
| Use for learning, notes, university projects | Selling the app or notes as a service |
| Modify the code and share changes (non-commercially) | Use in a company or a paid product |
| Use at a university, school or non-profit | Removing the license or the `Required Notice` line |

Want to use it commercially? Contact the author through GitHub
([Issues](https://github.com/Mackoop/AI-hand-writing/issues)).

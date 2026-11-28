# Troubleshooting

First: `python -m handwriting.cli diagnose`. Every error comes with a hint.

UI labels are quoted in Polish, as they appear in the app.

## Installation and startup

| Symptom | Fix |
|---|---|
| `python: command not found` / `py` does not work | Install Python 3.10+ from python.org; on Windows tick “Add python.exe to PATH” |
| `No module named handwriting` | Activate the environment (`source .venv/bin/activate` / `.venv\Scripts\Activate.ps1`) and run `pip install -e ".[dev]"` in the project folder |
| `Port 8501 is already in use` | The app is already running in another terminal, or use `--port 8502` |
| The browser does not open | Open http://127.0.0.1:8501 manually |
| Blank page in the browser | Refresh (F5); check that the terminal with the app is still running |
| PowerShell won't activate `.venv` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |

## Letters and the printable sheet

| Symptom | Fix |
|---|---|
| The sheet is not read | All 4 black squares in the corners must be visible. Print at 100 % scale (no “fit to page”), scan at 300 dpi or photograph from straight above, without shadows |
| Some sheet cells are empty in the library | The character touched the frame or was too faint — write with a dark pen in the middle of the frame |
| The mouse does not draw on “Pisz litery” | Untick “tylko rysik” (stylus only) above the canvas |
| A letter has the wrong baseline or character | “Biblioteka liter” → pick the character → “✏️ Edytuj” (Edit) |
| “Wytnij znaki z zatwierdzonych linii” skips lines | Joined-up writing, or the number of shapes ≠ the number of characters in the transcription — use the sheet |

## Notes

| Symptom | Fix |
|---|---|
| Characters in a regular font, or □ boxes | They are missing from the library. The list is under “⚠️ Ostrzeżenia” (Warnings) below the preview — add them in “Pisz litery” |
| The text looks like a font | Too few variants: write every character 2–3 times |
| Letters of different sizes or “jumping” | Delete outlier variants in “Biblioteka liter”; keep “Ujednolić bibliotekę” (Harmonise the library) on (Notatka → “Naturalność pisma”) |
| Writing too regular or too chaotic | Notatka → “Naturalność pisma” (Naturalness): every effect has its own switch and slider |
| A formula written as plain text with a warning | The formula is outside the supported LaTeX subset — see [GENERATION.md](GENERATION.md#supported-latex-subset) |
| I don't want the footer with the project address | Untick Notatka → “Stopka…” (or `page.star_footer: false` in `configs/generate.yaml`) |

## Recognition with Claude (optional)

| Symptom | Fix |
|---|---|
| No “✨ Rozpoznaj tekst” (Recognise text) button | Turn it on in Ustawienia → “Rozpoznawanie pisma (Claude)” and install `pip install -e ".[claude]"` |
| Authentication error | Paste an API key from console.anthropic.com in Settings (it is saved in `configs/local.yaml`) |
| Rate-limit errors | Lower “Równoległe zapytania” (Parallel requests) in Settings |

## Still not working

Open an issue: https://github.com/Mackoop/AI-hand-writing/issues — include the `diagnose` output and an
excerpt of `logs/app.log`. Don't attach photos of your handwriting unless you want them public.

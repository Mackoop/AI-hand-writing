# Running and screens

## Start

```bash
python -m handwriting.cli app
```

The browser opens at http://127.0.0.1:8501. Stop: `Ctrl+C` in the terminal.

| Option | Effect |
|---|---|
| `--port 8502` | different port (when 8501 is taken) |
| `--headless` | do not open the browser |
| `--host 0.0.0.0` | access from other devices on the same network (e.g. an iPad) |

Directly with Streamlit: `streamlit run handwriting/app/main.py` — then open the address yourself.

## Screens

The interface is in Polish. Screen names as shown in the sidebar:

| Screen | English | Purpose |
|---|---|---|
| 🏠 Start | Start | First profile, progress (which characters you have, what is missing) and three steps |
| ✏️ Pisz litery | Write letters | Draw letters with a stylus, finger or mouse; queue of missing characters; fix variants |
| 🖨️ Arkusz do druku | Printable sheet | Download a PDF sheet and upload the filled-in scan — letters go into the library automatically |
| 🔤 Biblioteka liter | Letter library | All character variants, delete bad ones, alphabet coverage |
| 📝 Notatka | Note | Text → handwritten pages; paper, size, colour, naturalness; PDF/PNG. “Pojedynczy wzór” mode for a single LaTeX formula |
| 🗂️ Skany notatek | Note scans | Advanced: cut letters out of your own notebooks (import, transcribe lines, export) |
| ⚙️ Ustawienia | Settings | Profiles (name, delete), recognition with Claude, folders, diagnostics |
| ❓ Pomoc | Help | Getting started, note syntax, star, privacy, problems |

On the first start in a browser session a dialog asks for a GitHub star. “Później” (Later) closes it until
the next start; “Gwiazdka już jest ⭐” (I already starred) turns the requests off permanently
(`ui.star_acknowledged: true` in `configs/local.yaml`).

## iPad or tablet on the local network

1. On the computer: `python -m handwriting.cli app --host 0.0.0.0`.
2. The terminal shows an address, e.g. `http://192.168.1.20:8501` — open it on the tablet (same Wi‑Fi).
3. **Pisz litery** screen: on a tablet the “tylko rysik” (stylus only) option is on by default and ignores your palm.

The interface has no login. Use `--host 0.0.0.0` only on a trusted network (home, not a dorm or café).

## Command line

The same operations without the UI. Details: `python -m handwriting.cli <command> --help`.

```bash
python -m handwriting.cli profile create "My handwriting"
python -m handwriting.cli sheet --profile my_handwriting --out sheet.pdf                # printable sheet
python -m handwriting.cli prepare --profile my_handwriting --input sheet_scan.jpg       # upload and read the sheet
python -m handwriting.cli coverage --profile my_handwriting                             # what is missing
python -m handwriting.cli generate --profile my_handwriting --input examples/notatka.md --out outputs/note.pdf
python -m handwriting.cli math --profile my_handwriting "\frac{a}{b}" --out formula.png
python -m handwriting.cli star                                                          # how to star
```

The profile id is printed by `profile create` and shown by `profile list`. After finishing, `generate` prints
warnings (missing characters) and the star request.

## Where the files are

| Path | Contents |
|---|---|
| `data/handwriting.db` | database: profiles, letters, scans, lines |
| `data/profiles/<id>/` | letter images, scans, lines, raw strokes |
| `outputs/<id>/` | saved notes (“Zapisz w folderze wyników” button) |
| `logs/app.log` | app log |
| `configs/local.yaml` | your settings (including the Claude API key) — not in git |

Moving to another computer: copy the whole `data/` folder (paths in the database are relative).

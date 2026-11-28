# Installation

Requires Python 3.10 or newer (tested on 3.10–3.12). No GPU, no PyTorch — installation takes a few minutes.

Don't want to install anything? Use the online version: https://handwriting.aiegio.com.

## 1. Get the project

No GitHub account needed.

| Method | How |
|---|---|
| ZIP | https://github.com/Mackoop/AI-hand-writing → green **Code** button → **Download ZIP** → unzip |
| git | `git clone https://github.com/Mackoop/AI-hand-writing.git` |

## 2. Environment and packages

Run all commands in the project folder.

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Windows (PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

If PowerShell blocks activation: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then run
`.venv\Scripts\Activate.ps1` again.

### With uv (faster, any OS)

```bash
uv venv --python 3.11
uv pip install -e ".[dev]"
```

`uv` downloads Python 3.11 itself if you don't have it. Without activating, run programs with `uv run`,
e.g. `uv run python -m handwriting.cli app`.

## 3. Check

```bash
python -m handwriting.cli diagnose
```

Shows package versions, folders, the database and fonts. Every `[BŁĄD]` (error) comes with a hint.

## Extras (`pyproject.toml`)

| Extra | Contents | When |
|---|---|---|
| `dev` | `pytest`, `pytest-timeout`, `ruff` | tests and linting |
| `ocr` | `pytesseract` | optional CER/WER in `evaluate` (also needs the Tesseract program with the `pol` language) |
| `claude` | `anthropic` | optional text recognition on scans with Claude (sends line images to the API) |
| `all` | all of the above | `pip install -e ".[all]"` |

Core dependencies: `numpy`, `pillow`, `opencv-python-headless`, `pypdfium2`, `matplotlib`, `pydantic`,
`pyyaml`, `streamlit`, `tqdm`. All under permissive licenses (MIT/BSD/Apache/PSF/HPND).

## Tests

```bash
python -m pytest -q          # ~20 s, no internet needed
python -m ruff check handwriting tests
```

Claude recognition tests are skipped when the `anthropic` package is not installed.

## Updating

- ZIP: download the new ZIP and copy your `data/` folder and `configs/local.yaml` into it.
- git: `git pull`, then `pip install -e ".[dev]"`.

Your data (`data/`, `outputs/`, `configs/local.yaml`) is outside git, so an update does not overwrite it.

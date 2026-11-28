# Contributing

Fixes and ideas are welcome. The simplest way: open an
[issue](https://github.com/Mackoop/AI-hand-writing/issues).

## Pull requests

1. Fork the repository (**Fork** button on GitHub) and create a branch.
2. Install: `pip install -e ".[dev]"` (details: `docs/INSTALLATION.md`).
3. Make the change + a test in `tests/`. A generation change also updates `docs/GENERATION.md`.
4. Check:
   ```bash
   python -m ruff check handwriting tests
   python -m pytest -q
   ```
5. Open a pull request to the `main` branch of `Mackoop/AI-hand-writing`.

## Rules

- Nothing from `data/`, `outputs/` or `configs/local.yaml` in commits — that is private data.
- Dependencies with permissive licenses only (MIT, BSD, Apache, PSF, MPL, HPND). No GPL/AGPL.
- No heavy dependencies (PyTorch etc.) — the project must install in minutes on an ordinary laptop.
- Language: UI and app messages in Polish; documentation and commit messages in English. When you change
  `README.md`, update `README.pl.md` too.

## Rights to contributions

The project uses a non-commercial license (PolyForm Noncommercial 1.0.0). By submitting a pull request you
confirm that you wrote the change (or have the right to submit it) and you grant the project author a
perpetual, royalty-free license to use, modify and distribute the change under any terms, including
commercial ones. Without this grant the author could not, for example, offer a commercial license for the
whole project.

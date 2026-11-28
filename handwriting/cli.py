"""Command line interface: ``python -m handwriting.cli <polecenie>``.

The main way to use the application is the web UI (``app``); the other
commands cover the same pipeline for scripting: data preparation, glyphs,
generation and evaluation. Run ``python -m handwriting.cli <polecenie> -h``
for details of each command.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from handwriting import __version__
from handwriting.core.config import DataConfig, GenerationConfig, load_config, read_yaml, validate_config
from handwriting.core.context import AppContext, load_app_config, load_app_context
from handwriting.core.errors import ConfigError, HandwritingError
from handwriting.core.paths import PACKAGE_DIR, project_root
from handwriting.project import star_message

APP_SCRIPT = PACKAGE_DIR / "app" / "main.py"
FILTERS = ("all", "unapproved", "missing", "text", "math", "problem")
MAX_WARNINGS = 25


# ----------------------------------------------------------------------------- helpers
def _out(text: str = "") -> None:
    print(text, flush=True)


def _err(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def _confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        _err("Brak potwierdzenia (tryb nieinteraktywny) — dodaj opcję --yes.")
        return False
    return input(f"{question} [t/N]: ").strip().lower() in ("t", "tak", "y", "yes")


def _table(rows: list[list[Any]], headers: list[str]) -> str:
    cells = [[str(h) for h in headers]] + [["" if v is None else str(v) for v in row] for row in rows]
    widths = [min(60, max(len(r[i]) for r in cells)) for i in range(len(headers))]
    lines = []
    for n, row in enumerate(cells):
        lines.append("  ".join(v[:60].ljust(widths[i]) for i, v in enumerate(row)).rstrip())
        if n == 0:
            lines.append("  ".join("-" * w for w in widths))
    return "\n".join(lines)


def _progress_printer(prefix: str) -> Callable[[float, str], None]:
    state = {"last": -1}

    def report(fraction: float, message: str) -> None:
        percent = int(fraction * 100)
        if percent != state["last"]:
            state["last"] = percent
            sys.stderr.write(f"\r{prefix}: {percent:3d}% {message[:60]:<60}")
            sys.stderr.flush()
            if fraction >= 1.0:
                sys.stderr.write("\n")

    return report


def _config_path(ctx: AppContext, explicit: str | None, name: str) -> Path | None:
    """Explicit path (relative to cwd), else ``configs/<name>`` of the workspace, else built-in defaults."""
    if explicit:
        path = Path(explicit)
        if not path.exists():
            raise ConfigError(f"Plik konfiguracji nie istnieje: {path}")
        return path
    path = ctx.workspace.configs_dir / name
    return path if path.exists() else None


def _print_warnings(warnings: list[str]) -> None:
    if not warnings:
        return
    _out(f"\nOstrzeżenia ({len(warnings)}):")
    for w in warnings[:MAX_WARNINGS]:
        _out(f"  ! {w}")
    if len(warnings) > MAX_WARNINGS:
        _out(f"  … i {len(warnings) - MAX_WARNINGS} kolejnych")


def _timestamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


# ----------------------------------------------------------------------------- app
def cmd_app(args: argparse.Namespace) -> int:
    try:
        import streamlit  # noqa: F401
    except ImportError as exc:
        raise HandwritingError("Brak pakietu streamlit.", hint='pip install -e ".[dev]"') from exc
    env = dict(os.environ, PYTHONIOENCODING="utf-8", HANDWRITING_HOME=str(args.root_path))
    if args.config:
        env["HANDWRITING_CONFIG"] = str(Path(args.config).resolve())
    cmd = [sys.executable, "-m", "streamlit", "run", str(APP_SCRIPT),
           "--server.port", str(args.port), "--server.address", args.host,
           "--browser.gatherUsageStats", "false", "--server.maxUploadSize", "500"]
    cmd += ["--server.headless", "true"]  # no first-run e-mail prompt; the browser is opened below
    if not args.headless:
        import threading
        import webbrowser

        url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
        threading.Timer(2.5, webbrowser.open, args=(url,)).start()
    _out(f"Uruchamianie interfejsu: http://{args.host}:{args.port}  (zatrzymanie: Ctrl+C)")
    _out("")
    _out(star_message())
    _out("")
    if args.host not in ("127.0.0.1", "localhost"):
        _err("UWAGA: aplikacja będzie dostępna w sieci lokalnej — nie ma logowania, a dane są prywatne.")
        try:
            lan_ip = socket.gethostbyname(socket.gethostname())
            if lan_ip and not lan_ip.startswith("127."):
                _out(f"Na iPadzie otwórz: http://{lan_ip}:{args.port}")
        except OSError:
            _out(f"Na iPadzie otwórz: http://ADRES-IP-KOMPUTERA:{args.port}")
    try:
        return subprocess.call(cmd, cwd=str(args.root_path), env=env)
    except KeyboardInterrupt:
        return 0


# ----------------------------------------------------------------------------- profiles
def cmd_profile(ctx: AppContext, args: argparse.Namespace) -> int:
    pm = ctx.profiles
    if args.action == "list":
        rows = []
        for p in pm.list():
            stats = ctx.repo.stats(p.id)
            rows.append([p.id, p.name, stats["glyphs"], stats["pages"], f"{stats['approved']}/{stats['samples']}"])
        if not rows:
            _out("Brak profili. Utwórz: python -m handwriting.cli profile create \"Moje pismo\"")
            return 0
        _out(_table(rows, ["id", "nazwa", "glify", "strony", "linie zatw./wsz."]))
    elif args.action == "create":
        p = pm.create(args.name, args.description or "")
        _out(f"Utworzono profil „{p.name}” (id: {p.id}).")
    elif args.action == "rename":
        p = pm.rename(pm.find(args.id).id, args.name)
        _out(f"Zmieniono nazwę profilu {p.id} na „{p.name}”.")
    elif args.action == "delete":
        p = pm.find(args.id)
        if args.permanent and not _confirm(
                f"Trwale usunąć profil „{p.name}” razem ze skanami, próbkami i glifami?", args.yes):
            _out("Anulowano.")
            return 1
        trash = pm.delete(p.id, permanent=args.permanent)
        _out(f"Usunięto profil „{p.name}”." + (f" Pliki przeniesiono do kosza: {trash}" if trash else ""))
    return 0


# ----------------------------------------------------------------------------- data
def cmd_import(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.pipeline import DataPreparation

    profile = ctx.profiles.find(args.profile)
    results = DataPreparation(ctx).import_paths(profile.id, [Path(p) for p in args.paths])
    new_pages = 0
    for r in results:
        if r.skipped:
            _out(f"  pominięto  {r.path.name}: {r.message}")
        else:
            new_pages += len(r.pages)
            _out(f"  dodano     {r.path.name}: stron {len(r.pages)}")
    _out(f"Zaimportowano {new_pages} nowych stron do profilu „{profile.name}”. Oryginały skopiowano do {ctx.workspace.profile_paths(profile.id).raw}.")
    _out(f"Następny krok: python -m handwriting.cli prepare --profile {profile.id}")
    return 0


def cmd_prepare(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.pipeline import DataPreparation

    path = _config_path(ctx, args.config, "data.yaml")
    data = read_yaml(path) if path else {}
    if args.profile:
        data["profile"] = args.profile
    if not data.get("profile"):
        raise ConfigError("Nie wskazano profilu.", hint="Użyj --profile ID albo ustaw 'profile' w configs/data.yaml.")
    if args.input:
        data["inputs"] = [str(Path(p).resolve()) for p in args.input]
    else:  # inputs from the config file are relative to the project root; missing folders are skipped
        inputs = []
        for item in data.get("inputs") or []:
            p = Path(item) if Path(item).is_absolute() else ctx.workspace.root / item
            if p.exists():
                inputs.append(str(p))
            else:
                _out(f"(pomijam nieistniejące wejście z konfiguracji: {item})")
        data["inputs"] = inputs
    config = validate_config(DataConfig, data, source=str(path or "domyślne"))
    config.profile = ctx.profiles.find(config.profile).id
    if args.no_preprocess:
        pre = config.preprocessing
        pre.auto_orient = pre.deskew = pre.normalize_contrast = pre.denoise = False
        pre.remove_ruled_lines = pre.detect_text_area = False
        pre.perspective = "off"
    if args.remove_lines != "auto":
        config.preprocessing.remove_ruled_lines = args.remove_lines == "on"
    report = DataPreparation(ctx).prepare(config, _progress_printer("Przetwarzanie"))
    for page in report.pages:
        if page.error:
            _out(f"  strona {page.page_id}: BŁĄD — {page.error}")
    _out(report.summary())
    _out("Następny krok: przepisz i zatwierdź linie (UI → „Skany notatek” → „2. Przepisz linie” albo `samples set`).")
    return 0 if not any(p.error for p in report.pages) else 1


def _sample_filter(name: str):
    from handwriting.data.repository import SampleFilter

    return {
        "all": SampleFilter(), "unapproved": SampleFilter(status="unapproved"),
        "missing": SampleFilter(missing_transcription=True), "text": SampleFilter(content_type="text"),
        "math": SampleFilter(content_type="math"), "problem": SampleFilter(problem_chars=True),
    }[name]


def cmd_samples(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    if args.action == "list":
        profile = ctx.profiles.find(args.profile)
        samples = ctx.repo.list_samples(profile.id, _sample_filter(args.filter))
        rows = [[s.id, s.status, s.content_type, s.line_index, s.transcription or "(brak transkrypcji)"]
                for s in samples[: args.limit]]
        _out(_table(rows, ["id", "status", "typ", "linia", "transkrypcja"]) if rows else "Brak próbek.")
        if len(samples) > args.limit:
            _out(f"… pokazano {args.limit} z {len(samples)} (--limit)")
    elif args.action == "set":
        sample = ctx.repo.get_sample(args.sample_id)
        if args.text is not None:
            sample = prep.set_transcription(sample.id, args.text, args.type)
        elif args.type:
            sample = prep.set_content_type(sample.id, args.type)
        if args.approve:
            sample = prep.set_status(sample.id, "approved")
        elif args.reject:
            sample = prep.set_status(sample.id, "rejected")
        _out(f"{sample.id}: status={sample.status}, typ={sample.content_type}, tekst=„{sample.transcription}”")
    elif args.action == "export":
        profile = ctx.profiles.find(args.profile)
        count = prep.export_jsonl(profile.id, args.out, only_approved=not args.all, include_words=args.include_words)
        _out(f"Zapisano {count} rekordów do {args.out}")
    return 0


def cmd_coverage(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.coverage import analyze_coverage

    profile = ctx.profiles.find(args.profile)
    report = analyze_coverage(ctx.repo, profile.id, rare_threshold=args.rare)
    _out(f"Pokrycie alfabetu profilu „{profile.name}” (zatwierdzone próbki + glify): {report.overall_percent():.0f}%\n")
    rows = []
    for cat in report.categories:
        missing = [c.char for c in cat.chars if c.total == 0]
        rows.append([cat.label, f"{cat.percent():.0f}%", " ".join(missing[:30]) + (" …" if len(missing) > 30 else "")])
    _out(_table(rows, ["kategoria", "pokrycie", "brakujące znaki"]))
    rare = report.rare()
    if rare:
        _out(f"\nRzadkie (< {args.rare} wystąpień): {' '.join(rare)}")
    glyph_missing = [c for c in report.glyph_missing() if c.isalnum()]
    if glyph_missing:
        _out(f"Litery/cyfry bez glifów (backend glifowy użyje czcionki zastępczej): {' '.join(glyph_missing[:60])}")
    _out(f"\nArkusz uzupełniający: python -m handwriting.cli sheet --profile {profile.id} --only-missing --out arkusz.pdf")
    return 0


def cmd_sheet(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.template_sheet import SheetOptions, create_sheet

    profile = ctx.profiles.find(args.profile)
    options = SheetOptions(max_pages=args.pages, include_greek=not args.no_greek, include_math=not args.no_math)
    if args.only_missing:
        options.existing_counts = ctx.repo.glyph_counts(profile.id)
    out = Path(args.out) if args.out else ctx.workspace.sheets_dir / f"arkusz_{profile.id}_{_timestamp()}.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    layout, _ = create_sheet(ctx.db, options, profile.id, profile.name, out)
    cells = sum(len(p["cells"]) for p in layout["pages"])
    lines = sum(len(p["lines"]) for p in layout["pages"])
    _out(f"Zapisano arkusz {out} (stron: {len(layout['pages'])}, pól na znaki: {cells}, linii: {lines}).")
    _out("Wydrukuj w skali 100% (bez dopasowania do strony), wypełnij, zeskanuj i zaimportuj — arkusz zostanie rozpoznany automatycznie.")
    return 0


def cmd_glyphs(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.data.pipeline import DataPreparation

    profile = ctx.profiles.find(args.profile)
    if args.action == "extract":
        stats = DataPreparation(ctx).extract_glyphs_from_samples(profile.id)
        _out(f"Linie z transkrypcją: {stats['lines']}, pocięte na znaki: {stats['extracted_lines']}, "
             f"pominięte (pismo łączone / niezgodna liczba znaków): {stats['skipped']}.")
        _out(f"Nowe kandydaty glifów: {stats['glyphs']} (status „do sprawdzenia” — zatwierdź je w UI: „Biblioteka liter”).")
    else:
        approved = ctx.repo.glyph_counts(profile.id)
        pending = ctx.repo.glyph_counts(profile.id, status="pending")
        chars = sorted(set(approved) | set(pending))
        rows = [[c, approved.get(c, 0), pending.get(c, 0)] for c in chars]
        _out(_table(rows, ["znak", "zatwierdzone", "do sprawdzenia"]) if rows else "Profil nie ma glifów.")
    return 0


# ----------------------------------------------------------------------------- diagnostics
def cmd_diagnose(args: argparse.Namespace) -> int:
    from handwriting.diagnostics import ERROR, format_report, run_diagnostics

    try:
        config = load_app_config(args.root_path, args.config)
    except HandwritingError as exc:
        _err(f"Nie można wczytać konfiguracji: {exc.describe()} — używam domyślnej.")
        config = None
    checks = run_diagnostics(config, args.root_path)
    if args.json:
        _out(json.dumps([c.__dict__ for c in checks], ensure_ascii=False, indent=2))
    else:
        _out(format_report(checks))
    return 1 if any(c.status == ERROR for c in checks) else 0


# ----------------------------------------------------------------------------- evaluation
def cmd_evaluate(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.evaluation.compare import ocr_error_rates, original_vs_generated
    from handwriting.evaluation.ocr import create_engine
    from handwriting.evaluation.ratings import summarize
    from handwriting.models.registry import create_backend

    profile = ctx.profiles.find(args.profile)
    out_dir = Path(args.out) if args.out else ctx.workspace.profile_outputs_dir(profile.id) / f"ocena_{_timestamp()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"profile": profile.id, "backend": "glyph"}

    backend = create_backend(ctx, "glyph")
    backend.load_model()
    try:
        backend.load_writer_profile(profile.id)
        image, items = original_vs_generated(ctx, profile.id, backend, count=args.count, seed=args.seed)
    finally:
        backend.unload_model()
    image.save(out_dir / "oryginal_vs_generacja.png")
    _out(f"Porównanie oryginał/generacja ({len(items)} słów): {out_dir / 'oryginal_vs_generacja.png'}")
    report["compared_words"] = [i.text for i in items]

    if args.ocr:
        engine = create_engine(args.ocr)
        texts = [i.text for i in items]
        generated = ocr_error_rates(engine, [i.generated for i in items], texts)
        original = ocr_error_rates(engine, [i.original for i in items], texts)
        _out(f"OCR ({engine.name}) generacje: {generated.summary()}")
        _out(f"OCR ({engine.name}) oryginalne skany (punkt odniesienia): {original.summary()}")
        report["ocr"] = {"engine": engine.name, "generated": generated.__dict__, "original": original.__dict__,
                         "note": "CER/WER mierzą poprawność treści, nie podobieństwo charakteru pisma"}

    ratings = summarize(ctx.db, profile.id)
    if ratings:
        _out("Oceny ręczne (1–5): " + ", ".join(f"{r.model_ref}: {r.mean:.2f} (n={r.count})" for r in ratings))
    report["ratings"] = [r.__dict__ for r in ratings]
    (out_dir / "raport.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _out(f"Raport: {out_dir / 'raport.json'}")
    _out("Uwaga: o podobieństwie stylu decyduje ocena wizualna — CER/WER mierzą tylko czytelność treści.")
    return 0


# ----------------------------------------------------------------------------- generation
def _generation_config(ctx: AppContext, args: argparse.Namespace) -> GenerationConfig:
    path = _config_path(ctx, args.config, "generate.yaml")
    config = load_config(GenerationConfig, path) if path else GenerationConfig()
    if args.seed is not None:
        config.seed = args.seed
    return config


def cmd_generate(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.generation.service import GenerationService

    profile = ctx.profiles.find(args.profile or "")
    if args.input:
        source = Path(args.input).read_text(encoding="utf-8")
    elif args.text is not None:
        source = args.text.replace("\\n", "\n")
    else:
        raise ConfigError("Podaj treść: --input PLIK.md albo --text \"…\".")
    config = _generation_config(ctx, args)
    service = GenerationService(ctx)
    started = time.time()
    try:
        doc, composer = service.compose(profile.id, source, config, _progress_printer("Generowanie"))
        images = service.render_all(doc, composer)
    finally:
        service.unload()
    out = Path(args.out) if args.out else service.output_dir(profile.id) / f"notatka_{_timestamp()}.pdf"
    paths = service.export(images, config.page.dpi, out, title=Path(args.input).stem if args.input else "Notatki")
    _out(f"Wygenerowano {len(images)} stron(y) w {time.time() - started:.1f} s (backend: {doc.backend}).")
    for p in paths:
        _out(f"  zapisano: {p}")
    _print_warnings(doc.all_warnings())
    _out("")
    _out(star_message())
    return 0


def cmd_math(ctx: AppContext, args: argparse.Namespace) -> int:
    from handwriting.export.png import export_page_png
    from handwriting.generation.service import GenerationService, ink_to_image

    profile = ctx.profiles.find(args.profile)
    path = _config_path(ctx, args.config, "generate.yaml")
    config = load_config(GenerationConfig, path) if path else GenerationConfig()
    if args.seed is not None:
        config.seed = args.seed
    ink = GenerationService(ctx).render_formula(profile.id, args.latex, config, display=not args.inline)
    out = Path(args.out) if args.out else ctx.workspace.profile_outputs_dir(profile.id) / f"wzor_{_timestamp()}.png"
    export_page_png(ink_to_image(ink, config), out, config.page.dpi)
    _out(f"Zapisano wzór: {out} ({ink.width}×{ink.height} px)")
    _print_warnings(list(dict.fromkeys(ink.warnings)))
    return 0


# ----------------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="handwriting", description="AI-hand-writing — notatki Twoim pismem odręcznym (glify + LaTeX → PNG/PDF).",
        epilog="Główny sposób użycia: python -m handwriting.cli app (interfejs w przeglądarce).")
    parser.add_argument("--version", action="version", version=f"ai-hand-writing {__version__}")
    parser.add_argument("--config", help="plik ustawień aplikacji (domyślnie configs/app.yaml + configs/local.yaml)")
    parser.add_argument("--root", help="katalog projektu/danych (domyślnie: HANDWRITING_HOME lub katalog projektu)")
    sub = parser.add_subparsers(dest="command", metavar="POLECENIE")
    sub.required = True

    p = sub.add_parser("app", help="uruchom interfejs w przeglądarce (Streamlit)")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--host", default="127.0.0.1", help="adres nasłuchu (domyślnie tylko ten komputer)")
    p.add_argument("--headless", action="store_true", help="nie otwieraj przeglądarki automatycznie")

    p = sub.add_parser("profile", help="profile pisma")
    ps = p.add_subparsers(dest="action", metavar="AKCJA")
    ps.required = True
    ps.add_parser("list", help="lista profili")
    q = ps.add_parser("create", help="utwórz profil")
    q.add_argument("name")
    q.add_argument("--description", default="")
    q = ps.add_parser("rename", help="zmień nazwę profilu")
    q.add_argument("id")
    q.add_argument("name")
    q = ps.add_parser("delete", help="usuń profil (domyślnie pliki trafiają do data/trash)")
    q.add_argument("id")
    q.add_argument("--permanent", action="store_true", help="usuń pliki trwale (wymaga potwierdzenia)")
    q.add_argument("--yes", action="store_true", help="nie pytaj o potwierdzenie")

    p = sub.add_parser("import", help="importuj skany (PDF/PNG/JPG, pliki lub foldery)")
    p.add_argument("--profile", required=True)
    p.add_argument("paths", nargs="+", metavar="ŚCIEŻKA")

    p = sub.add_parser("prepare", help="import + preprocessing + segmentacja linii")
    p.add_argument("--config", dest="data_config", metavar="PLIK", help="domyślnie configs/data.yaml")
    p.add_argument("--profile")
    p.add_argument("--input", nargs="+", metavar="ŚCIEŻKA", help="pliki/foldery zamiast 'inputs' z konfiguracji")
    p.add_argument("--no-preprocess", action="store_true", help="bez prostowania, kontrastu i odszumiania")
    p.add_argument("--remove-lines", choices=["auto", "on", "off"], default="auto",
                   help="usuwanie linii zeszytu (auto = wartość z konfiguracji)")

    p = sub.add_parser("samples", help="próbki linii (lista, edycja, eksport JSONL)")
    ps = p.add_subparsers(dest="action", metavar="AKCJA")
    ps.required = True
    q = ps.add_parser("list")
    q.add_argument("--profile", required=True)
    q.add_argument("--filter", choices=FILTERS, default="all")
    q.add_argument("--limit", type=int, default=200)
    q = ps.add_parser("set")
    q.add_argument("sample_id")
    q.add_argument("--text")
    q.add_argument("--type", choices=["text", "math"])
    group = q.add_mutually_exclusive_group()
    group.add_argument("--approve", action="store_true")
    group.add_argument("--reject", action="store_true")
    q = ps.add_parser("export")
    q.add_argument("--profile", required=True)
    q.add_argument("--out", required=True, metavar="PLIK.jsonl")
    q.add_argument("--all", action="store_true", help="także niezatwierdzone")
    q.add_argument("--include-words", action="store_true", help="dołącz podział na słowa")

    p = sub.add_parser("coverage", help="pokrycie alfabetu (brakujące i rzadkie znaki)")
    p.add_argument("--profile", required=True)
    p.add_argument("--rare", type=int, default=3, help="próg „rzadkiego” znaku")

    p = sub.add_parser("sheet", help="wygeneruj arkusz PDF do ręcznego wypełnienia")
    p.add_argument("--profile", required=True)
    p.add_argument("--out", metavar="PLIK.pdf")
    p.add_argument("--pages", type=int, help="maksymalna liczba stron")
    p.add_argument("--only-missing", action="store_true", help="tylko znaki, których brakuje w bibliotece glifów")
    p.add_argument("--no-greek", action="store_true")
    p.add_argument("--no-math", action="store_true")

    p = sub.add_parser("glyphs", help="biblioteka glifów (znaków) profilu")
    ps = p.add_subparsers(dest="action", metavar="AKCJA")
    ps.required = True
    for name, text in (("extract", "wytnij znaki z zatwierdzonych linii"), ("list", "liczba glifów na znak")):
        q = ps.add_parser(name, help=text)
        q.add_argument("--profile", required=True)

    p = sub.add_parser("evaluate", help="ocena: oryginał vs generacja, opcjonalnie OCR (CER/WER)")
    p.add_argument("--profile", required=True)
    p.add_argument("--count", type=int, default=12, help="liczba słów oryginał/generacja")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", metavar="KATALOG")
    p.add_argument("--ocr", choices=["tesseract"], help="wymaga programu Tesseract i pakietu .[ocr]")

    p = sub.add_parser("generate", help="wygeneruj notatkę (PDF/PNG)")
    p.add_argument("--profile", required=True)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", metavar="PLIK.md")
    src.add_argument("--text")
    p.add_argument("--out", metavar="PLIK.pdf|PLIK.png|KATALOG")
    p.add_argument("--config", dest="gen_config", metavar="PLIK", help="domyślnie configs/generate.yaml")
    p.add_argument("--seed", type=int)

    p = sub.add_parser("math", help="wygeneruj pojedynczy wzór LaTeX jako PNG")
    p.add_argument("--profile", required=True)
    p.add_argument("latex")
    p.add_argument("--out", metavar="PLIK.png")
    p.add_argument("--inline", action="store_true", help="styl w tekście (mniejsze granice sum/całek)")
    p.add_argument("--config", dest="gen_config", metavar="PLIK")
    p.add_argument("--seed", type=int)

    p = sub.add_parser("diagnose", help="sprawdź środowisko (Python, pakiety, katalogi, baza, czcionki)")
    p.add_argument("--json", action="store_true")

    sub.add_parser("star", help="jak zostawić gwiazdkę projektowi na GitHubie (w przeglądarce)")
    return parser


COMMANDS: dict[str, Callable[[AppContext, argparse.Namespace], int]] = {
    "profile": cmd_profile, "import": cmd_import, "prepare": cmd_prepare, "samples": cmd_samples,
    "coverage": cmd_coverage, "sheet": cmd_sheet, "glyphs": cmd_glyphs, "evaluate": cmd_evaluate,
    "generate": cmd_generate, "math": cmd_math,
}


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.root:
        os.environ["HANDWRITING_HOME"] = str(Path(args.root).resolve())
    args.root_path = Path(args.root).resolve() if args.root else project_root()
    try:
        if args.command == "app":
            return cmd_app(args)
        if args.command == "diagnose":
            return cmd_diagnose(args)
        if args.command == "star":
            _out(star_message())
            return 0
        ctx = load_app_context(args.root_path, args.config)
        # per-command YAML (data/generate) replaces the global --config inside handlers
        args.config = getattr(args, "data_config", None) or getattr(args, "gen_config", None)
        return COMMANDS[args.command](ctx, args)
    except HandwritingError as exc:
        _err(f"BŁĄD: {exc.describe()}")
        problems = getattr(exc, "problems", None) or getattr(exc, "missing", None)
        for problem in problems or []:
            _err(f"  - {problem}")
        return 1
    except KeyboardInterrupt:
        _err("Przerwano.")
        return 130


if __name__ == "__main__":
    sys.exit(main())

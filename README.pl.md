[English](README.md) | **Polski**

# ✍️ AI-hand-writing

Notatki **Twoim pismem odręcznym**. Raz zbierasz swoje litery (glify), a potem
każdy tekst i wzór LaTeX zamieniasz w odręczne strony do pobrania jako PDF lub PNG.
Działa lokalnie, na Twoim komputerze. Bez sieci neuronowej, bez GPU, bez konta.

> ⭐ **Przydaje się? Zostaw gwiazdkę.** Projekt jest darmowy; gwiazdka pomaga innym
> studentom go znaleźć. Jak to zrobić: [sekcja „Gwiazdka”](#-gwiazdka).

Szczegółowa dokumentacja w `docs/` jest po angielsku. Interfejs aplikacji jest po polsku.

## Co potrafi

| Funkcja | Opis |
|---|---|
| Zbieranie liter | Rysujesz je na ekranie (rysik, palec, myszka) albo wypełniasz arkusz do druku i wgrywasz skan |
| Notatki | Markdown: nagłówki, akapity, listy, kreski, podział stron |
| Wzory | Podzbiór LaTeX: ułamki, indeksy, pierwiastki, sumy, całki, granice, litery greckie |
| Naturalny wygląd | Kilka wariantów każdej litery, drobna zmienność wielkości, pochylenia i odstępów |
| Papier | Gładki, w linie, w kratkę; formaty A4, A5, własny |
| Eksport | PDF (wiele stron) i PNG |
| Uczciwość | Brakujący znak nigdy nie jest podmieniany po cichu — zawsze dostajesz ostrzeżenie |

Czym to **nie** jest: to nie jest czcionka. W tej wersji nie ma też sieci neuronowej —
tekst jest składany z Twoich liter, więc wynik jest tak dobry jak Twoje litery.
Pismo łączone (kursywa) wychodzi słabiej niż drukowane.

## Szybki start

**Nie chcesz niczego instalować?** Swoje pismo możesz też stworzyć i generować notatki online na
**https://handwriting.aiegio.com**. Kroki poniżej dotyczą wersji lokalnej.

Potrzebujesz Pythona 3.10 lub nowszego ([python.org](https://www.python.org/downloads/)).

**1. Pobierz projekt** — konto GitHub nie jest potrzebne:
- w przeglądarce: zielony przycisk **Code** → **Download ZIP**, potem rozpakuj, albo
- w terminalu: `git clone https://github.com/Mackoop/AI-hand-writing.git`

**2. Zainstaluj** (w folderze projektu):

```bash
python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Z [uv](https://docs.astral.sh/uv/) szybciej: `uv venv --python 3.11 && uv pip install -e ".[dev]"`.

**3. Uruchom:**

```bash
python -m handwriting.cli app
```

Przeglądarka otworzy się sama na http://127.0.0.1:8501. Zatrzymanie: `Ctrl+C`
w terminalu. Szczegóły i problemy z instalacją: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## Jak używać

1. **Start** — utwórz profil pisma (np. „Moje pismo”).
2. **Zbierz litery** — jeden sposób wystarczy:
   - **Pisz litery** — rysujesz znaki na ekranie; kolejka podsuwa brakujące.
   - **Arkusz do druku** — pobierasz PDF, wypełniasz długopisem, wgrywasz skan lub zdjęcie.
3. **Biblioteka liter** — usuwasz nieudane litery, sprawdzasz, czego brakuje.
4. **Notatka** — wpisujesz tekst i wzory, klikasz **Generuj**, pobierasz PDF.

Każdy znak napisz 2–3 razy — wtedy tekst nie wygląda jak czcionka.

Przykład notatki:

```markdown
# Granica funkcji

Mówimy, że $f$ ma w punkcie $x_0$ granicę $g$, jeżeli $f(x_n) \to g$.

- $\lim_{x \to 0} \frac{\sin x}{x} = 1$
- pochodna sumy to suma pochodnych

$$
\int_0^1 x^2\,dx = \frac{1}{3}
$$
```

Pełna składnia, ustawienia strony i LaTeX: [docs/GENERATION.md](docs/GENERATION.md).

## ⭐ Gwiazdka

Z projektu możesz korzystać bez konta GitHub. Jeśli Ci się przydał, zostaw gwiazdkę:

1. Otwórz https://github.com/Mackoop/AI-hand-writing w przeglądarce.
2. Zaloguj się na GitHubie (konto jest darmowe).
3. Kliknij przycisk **☆ Star** w prawym górnym rogu strony repozytorium.

Aplikacja przypomina o tym przy starcie i w panelu bocznym, a na dole
wygenerowanych stron i arkuszy jest mała stopka z adresem projektu. Po kliknięciu
„Gwiazdka już jest ⭐” w aplikacji przypomnienia znikają. Stopkę na notatkach
wyłączysz w Notatka → „Stopka…”.

## Praca z agentem AI (Claude Code, Codex, Cursor…)

Repozytorium ma instrukcje dla agentów: [AGENTS.md](AGENTS.md) (Claude Code czyta
je przez [CLAUDE.md](CLAUDE.md)). Możesz po prostu napisać do agenta
„zainstaluj i uruchom ten projekt” albo „dodaj obsługę symbolu `\oint`”.
Agent odpowiada w Twoim języku, także po polsku.

## Prywatność

- Twoje litery, skany i notatki zostają na Twoim komputerze, w `data/` i `outputs/`.
- Te foldery są w `.gitignore` — nie wrzucaj ich do repozytorium ani do internetu.
- Wersja online (https://handwriting.aiegio.com) to osobna usługa: tam Twoje litery są przechowywane na jej serwerze.
- W wersji lokalnej jedyny wyjątek, domyślnie wyłączony: rozpoznawanie tekstu skanów przez Claude
  (Ustawienia → „Rozpoznawanie pisma”). Wysyła tylko obrazy wskazanych linii.

## Dokumentacja (po angielsku)

| Plik | Co zawiera |
|---|---|
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Instalacja (Windows, macOS, Linux), dodatki, testy |
| [docs/USAGE.md](docs/USAGE.md) | Ekrany aplikacji, iPad w sieci lokalnej, wiersz poleceń |
| [docs/COLLECTING_LETTERS.md](docs/COLLECTING_LETTERS.md) | Zbieranie liter: ekran, arkusz, skany notatek |
| [docs/GENERATION.md](docs/GENERATION.md) | Składnia notatek, ustawienia strony, zmienność, LaTeX |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Najczęstsze problemy i rozwiązania |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Jak zgłosić poprawkę |

## Licencja

[PolyForm Noncommercial 1.0.0](LICENSE.md) — wolno używać tylko **niekomercyjnie**.

| Wolno | Nie wolno bez zgody autora |
|---|---|
| Używać do nauki, notatek, projektów na studia | Sprzedawać aplikacji ani notatek jako usługi |
| Zmieniać kod i dzielić się zmianami (niekomercyjnie) | Używać w firmie lub w płatnym produkcie |
| Używać na uczelni, w szkole, w organizacji non-profit | Usuwać licencji ani linii `Required Notice` |

Chcesz użyć komercyjnie? Napisz do autora przez GitHub
([Issues](https://github.com/Mackoop/AI-hand-writing/issues)).

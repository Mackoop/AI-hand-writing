"""Project identity: name, repository and the request for a GitHub star.

One place for texts shown at start-up (CLI, Streamlit), in page footers and
on worksheets, so changing the repository name is a one-line edit.
"""

from __future__ import annotations

PROJECT_NAME = "AI-hand-writing"
REPO = "Mackoop/AI-hand-writing"
REPO_URL = f"https://github.com/{REPO}"
REPO_SHORT = f"github.com/{REPO}"

# Footer of generated pages and worksheets (plain text, the star is drawn separately).
FOOTER_TEXT = f"Wygenerowano w {PROJECT_NAME}  ·  Przydało się? Zostaw gwiazdkę: {REPO_SHORT}"

# How to star — in the browser, no commands (shown by the app, the CLI and in AGENTS.md).
STAR_STEPS = (
    f"Otwórz {REPO_URL} w przeglądarce.",
    "Zaloguj się na GitHubie (konto jest darmowe; bez konta też możesz korzystać z projektu).",
    "Kliknij przycisk „☆ Star” w prawym górnym rogu strony repozytorium.",
)


def star_message() -> str:
    """Multi-line request printed by the CLI."""
    steps = "\n".join(f"  {i}. {step}" for i, step in enumerate(STAR_STEPS, start=1))
    return (f"★ {PROJECT_NAME} jest darmowy. Jeśli Ci się przydaje, zostaw gwiazdkę na GitHubie:\n{steps}\n"
            "  Dziękuję! Gwiazdki pomagają innym znaleźć projekt.")

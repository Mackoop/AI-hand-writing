"""AI-hand-writing — notatki Twoim pismem odręcznym, składane z Twoich liter (glifów).

Pakiet jest podzielony na warstwy:

* :mod:`handwriting.core` — konfiguracja, baza SQLite, profile, zestawy znaków,
* :mod:`handwriting.data` — arkusz do druku, import skanów, segmentacja, glify,
* :mod:`handwriting.models` — backend generowania z glifów,
* :mod:`handwriting.generation` — dokumenty, skład strony, papier,
* :mod:`handwriting.math` — podzbiór LaTeX i layout wzorów,
* :mod:`handwriting.export` — PNG i PDF,
* :mod:`handwriting.evaluation` — metryki i porównania,
* :mod:`handwriting.app` — interfejs Streamlit,
* :mod:`handwriting.project` — nazwa, repozytorium, prośba o gwiazdkę.
"""

__version__ = "1.0.0"
__all__ = ["__version__"]

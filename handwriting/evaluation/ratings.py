"""Manual style-similarity ratings (1–5) stored per profile and model."""

from __future__ import annotations

from dataclasses import dataclass

from handwriting.core.database import Database, utcnow


@dataclass
class RatingSummary:
    model_ref: str
    count: int
    mean: float


def add_rating(db: Database, profile_id: str, model_ref: str, item_ref: str, score: int, comment: str = "") -> None:
    """Store a rating: 1 = zupełnie niepodobne, 5 = nie do odróżnienia od mojego pisma."""
    if not 1 <= int(score) <= 5:
        raise ValueError("Ocena musi być w zakresie 1–5.")
    db.insert("ratings", {"profile_id": profile_id, "model_ref": model_ref, "item_ref": item_ref,
                          "score": int(score), "comment": comment, "created_at": utcnow()})


def summarize(db: Database, profile_id: str) -> list[RatingSummary]:
    rows = db.query("SELECT model_ref, COUNT(*) AS n, AVG(score) AS mean FROM ratings WHERE profile_id = ? "
                    "GROUP BY model_ref ORDER BY mean DESC", (profile_id,))
    return [RatingSummary(r["model_ref"], int(r["n"]), float(r["mean"])) for r in rows]

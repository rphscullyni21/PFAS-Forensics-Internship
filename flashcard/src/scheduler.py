"""
Spaced-repetition scheduling: decides when a card should be shown again.

Each card's study history is a small, immutable CardState. Rating a card
returns a new CardState instead of changing the old one, which keeps this
logic easy to test and lets it be stored anywhere (a session today, a
database later). There is no Streamlit or file I/O in this module.

How intervals grow (the "interval" is the number of days until the next review):
    Hard   -> 1 day, and growth starts over
    Medium -> previous interval x 1.5 (at least 2 days)
    Easy   -> previous interval x 2.5 (at least 4 days)
    All capped at MAX_INTERVAL_DAYS.
Example of rating Easy every time: 4 -> 10 -> 25 -> 60 days.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

EASY, MEDIUM, HARD = "easy", "medium", "hard"
RATINGS = (EASY, MEDIUM, HARD)

MAX_INTERVAL_DAYS = 60


@dataclass(frozen=True)
class CardState:
    """
    One user's study history for one card.

    due is None for a card that has never been studied, which makes it due
    immediately. last_reviewed is not used for scheduling yet; it's kept for
    planned features such as reminders and study stats.
    """
    interval_days: float = 0.0
    due: datetime | None = None
    reviews: int = 0
    last_rating: str | None = None
    last_reviewed: datetime | None = None

    def is_due(self, now: datetime) -> bool:
        """True if the card should be reviewed at `now`."""
        return self.due is None or self.due <= now


def next_interval(current_days: float, rating: str) -> float:
    """Returns the new interval in days for a rating (rules in the module docstring)."""
    if rating == HARD:
        days = 1.0
    elif rating == MEDIUM:
        days = max(2.0, current_days * 1.5)
    elif rating == EASY:
        days = max(4.0, current_days * 2.5)
    else:
        raise ValueError(f"Unknown rating: {rating!r}")

    return min(days, MAX_INTERVAL_DAYS)


def rate(state: CardState, rating: str, now: datetime) -> CardState:
    """Applies a rating at time `now` and returns the card's updated state."""
    days = next_interval(state.interval_days, rating)
    return replace(
        state,
        interval_days=days,
        due=now + timedelta(days=days),
        reviews=state.reviews + 1,
        last_rating=rating,
        last_reviewed=now,
    )

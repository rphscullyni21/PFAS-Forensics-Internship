"""
Filtering, search, and the review queue. Plain Python with no Streamlit.

The review queue is the ordered list of card IDs the visitor is working
through. ReviewSession stores that list plus the visitor's position in it.
It rebuilds the list whenever the filters, study mode or set of cards
changes, so navigation can never point at a card that isn't on screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from src.constants import ANSWER, COMPOUND, FILTER_VALUE_ORDER, ID, QUESTION, TAGS
from src.progress import ProgressStore
from src.scheduler import rate


# =============================================================================
# Filtering & search
# =============================================================================
def filter_cards(df: pd.DataFrame, filters: dict | None = None, tags=(),
                 match_all_tags: bool = False) -> pd.DataFrame:
    """
    Narrows the deck.

    filters maps a column to the values to keep, e.g.
    {"card_type": ["Source"], "afff_relevance": ["High"]}. A card must match
    every column that has a selection; within one column any selected value
    matches. Empty selections are ignored.

    With several tags, a card needs ANY of them by default, or ALL of them
    when match_all_tags is True.
    """
    out = df

    for column, values in (filters or {}).items():
        if values:
            out = out[out[column].isin(list(values))]

    if tags:
        wanted = set(tags)

        if match_all_tags:
            out = out[out[TAGS].map(lambda ts: wanted.issubset(ts))]
        else:
            out = out[out[TAGS].map(lambda ts: bool(wanted.intersection(ts)))]

    return out


def search_cards(df: pd.DataFrame, text: str) -> pd.DataFrame:
    """
    Case-insensitive search across question, answer and tags. The text is
    matched literally (not as a regex), so input like "(((" can't cause errors.
    Returns no rows for blank input.
    """
    text = (text or "").strip().lower()

    if not text:
        return df.iloc[0:0]

    haystack = (
        df[QUESTION].str.lower() + " " + df[ANSWER].str.lower() + " "
        + df[COMPOUND].str.lower() + " " + df[TAGS].map(" ".join)
    )
    return df[haystack.str.contains(text, regex=False, na=False)]


def all_tags(df: pd.DataFrame) -> list[str]:
    """Every tag used in the deck, sorted (for the filter dropdowns)."""
    return sorted({t for ts in df[TAGS] for t in ts})


def all_values(df: pd.DataFrame, column: str, deck_order: bool = False) -> list[str]:
    """
    The non-blank values in a column, for a filter dropdown.

    deck_order=True keeps the order values first appear in the deck (used for
    compounds, which the workbook lists by family and chain length).
    Otherwise uses FILTER_VALUE_ORDER when one is defined (e.g. Low -> High),
    with any other values sorted A-Z after them.
    """
    if deck_order:
        return [v for v in df[column].unique() if v]

    present = {v for v in df[column].unique() if v}
    preferred = [v for v in FILTER_VALUE_ORDER.get(column, []) if v in present]
    return preferred + sorted(present - set(preferred))


# =============================================================================
# Review queue
# =============================================================================
def build_queue(df: pd.DataFrame, progress: ProgressStore, cram: bool, now: datetime) -> list[str]:
    """
    Returns the card IDs to study, in order.
      Cram mode: every card in df, in deck order.
      Spaced repetition: only cards that are due. Overdue reviews come first
      (longest overdue first), then never-studied cards in deck order.
    """
    ids = list(df[ID])

    if cram:
        return ids

    overdue, new = [], []

    for cid in ids:
        state = progress.get(cid)

        if state.due is None:
            new.append(cid)
        elif state.due <= now:
            overdue.append((state.due, cid))

    overdue.sort(key=lambda pair: pair[0])
    return [cid for _, cid in overdue] + new


@dataclass
class ReviewSession:
    """
    The visitor's place in the review queue.

    `signature` records the study mode and the IDs of the cards on screen
    when the queue was built. sync() compares it each run to decide whether
    the queue needs rebuilding.
    """
    queue: list[str] = field(default_factory=list)
    position: int = 0
    signature: tuple = ()

    def sync(self, df: pd.DataFrame, progress: ProgressStore, cram: bool, now: datetime) -> None:
        """
        Call once per page run with the currently filtered cards. Rebuilds the
        queue only if the mode or the set of filtered cards changed, and keeps
        the visitor on the same card when it's still in the new queue.

        Rating a card doesn't change the signature, so rated cards stay out of
        the spaced-repetition queue until the filters or mode change.
        """
        signature = (cram, tuple(df[ID]))

        if signature != self.signature:
            current = self.current_id()
            self.queue = build_queue(df, progress, cram, now)
            self.signature = signature
            self.position = self.queue.index(current) if current in self.queue else 0

        self._clamp()

    def _clamp(self) -> None:
        """Keeps position inside the queue's bounds (0 when the queue is empty)."""
        self.position = max(0, min(self.position, len(self.queue) - 1)) if self.queue else 0

    def current_id(self) -> str | None:
        """ID of the card being shown, or None if the queue is empty."""
        return self.queue[self.position] if self.queue else None

    def can_go_back(self) -> bool:
        return self.position > 0

    def can_go_next(self) -> bool:
        return self.position < len(self.queue) - 1

    def back(self) -> None:
        if self.can_go_back():
            self.position -= 1

    def next(self) -> None:
        if self.can_go_next():
            self.position += 1

    def record_rating(self, progress: ProgressStore, rating: str, cram: bool, now: datetime) -> datetime:
        """
        Saves a rating for the current card and moves on. Returns its next due date.
          Cram mode: step to the next card.
          Spaced repetition: the card is no longer due, so it's removed from
          the queue and the following card moves into its place.
        """
        cid = self.current_id()

        if cid is None:
            raise ValueError("No card to rate.")

        new_state = rate(progress.get(cid), rating, now)
        progress.set(cid, new_state)

        if cram:
            self.next()
        else:
            self.queue.pop(self.position)
            self._clamp()

        return new_state.due

    def remove(self, card_id: str) -> None:
        """Drops a card from the queue (e.g. after it's deleted) without losing the visitor's place."""
        if card_id in self.queue:
            idx = self.queue.index(card_id)
            self.queue.pop(idx)

            if idx < self.position:
                self.position -= 1

            self._clamp()

"""
Storage for a user's study progress (one CardState per card).

The rest of the app only uses the ProgressStore interface, never a specific
storage class. Today the app uses InMemoryProgressStore, kept in the
visitor's Streamlit session: private to them and cleared when they leave.

To add user accounts later, write a new subclass (e.g. one backed by SQLite
or Postgres, keyed by user ID) that implements the same four methods, and
create it in main.init_session() instead. Nothing else needs to change.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterable

from src.scheduler import CardState


class ProgressStore(ABC):
    """Interface every progress backend must implement."""

    @abstractmethod
    def get(self, card_id: str) -> CardState:
        """Returns the card's state, or a fresh CardState() if it was never studied."""

    @abstractmethod
    def set(self, card_id: str, state: CardState) -> None:
        """Saves the card's new state."""

    @abstractmethod
    def forget(self, card_ids: Iterable[str]) -> None:
        """Deletes progress for specific cards (e.g. after the card is deleted)."""

    @abstractmethod
    def reset(self) -> None:
        """Deletes all of this user's progress."""


class InMemoryProgressStore(ProgressStore):
    """Keeps progress in a plain dict. Used for per-session (no account) progress."""

    def __init__(self) -> None:
        self._states: dict[str, CardState] = {}

    def get(self, card_id: str) -> CardState:
        return self._states.get(card_id, CardState())

    def set(self, card_id: str, state: CardState) -> None:
        self._states[card_id] = state

    def forget(self, card_ids: Iterable[str]) -> None:
        for cid in card_ids:
            self._states.pop(cid, None)

    def reset(self) -> None:
        self._states.clear()

    def __len__(self) -> int:
        return len(self._states)

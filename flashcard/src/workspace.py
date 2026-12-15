"""
A visitor's private, editable copy of the deck (their "sandbox").

The shared base deck is never modified. Instead, each visitor's changes are
stored as a small overlay on top of it:
    added   new cards the visitor created         {card_id: card dict}
    edits   changed fields on base cards          {card_id: {column: new value}}
    hidden  base cards the visitor deleted        {card_id, ...}
cards() combines the base deck and the overlay into what the visitor sees.

This design means one visitor can't affect another, nothing is ever written
to disk, and "Restore original deck" just clears the overlay.

All visitor input is validated and size-limited here rather than in the UI,
so no screen can push bad data into the app. Validation problems raise
ValidationError with a message that's safe to show to the user.

No Streamlit imports: this is plain Python and covered by tests/test_core.py.
"""

from __future__ import annotations

import base64
import io
import uuid
from dataclasses import dataclass, field

import pandas as pd
from PIL import Image, UnidentifiedImageError

from src.constants import (
    ALLOWED_IMAGE_FORMATS, ANSWER, CARD_COLUMNS, CARD_TYPE, ID, IMAGE,
    MAX_ANSWER_CHARS, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_QUESTION_CHARS,
    MAX_SESSION_IMAGE_BYTES, MAX_TAG_CHARS, MAX_TAGS_PER_CARD,
    MAX_VISITOR_CARDS, NUMBER, QUESTION, SOURCE, TAGS,
)
from src.deck import normalize_question, parse_tags


class ValidationError(ValueError):
    """Bad input from a visitor. The message is written for the user and safe to display."""


# Markers for the `image` argument of DeckWorkspace.edit_card().
# (A new image is passed as raw bytes instead.)
KEEP_IMAGE = object()
REMOVE_IMAGE = object()


# =============================================================================
# Validation
# =============================================================================
def validate_text(question: str, answer: str) -> tuple[str, str]:
    """Trims both fields, requires both, enforces length limits. Returns the cleaned pair."""
    question = (question or "").strip()
    answer = (answer or "").strip()

    if not question or not answer:
        raise ValidationError("Please fill in both the question and the answer.")

    if len(question) > MAX_QUESTION_CHARS:
        raise ValidationError(f"Questions are limited to {MAX_QUESTION_CHARS} characters.")

    if len(answer) > MAX_ANSWER_CHARS:
        raise ValidationError(f"Answers are limited to {MAX_ANSWER_CHARS} characters.")

    return question, answer


def validate_tags(tags) -> list[str]:
    """Cleans tags and enforces count/length limits. An empty selection becomes ["other"]."""
    tags = parse_tags(tags)

    if len(tags) > MAX_TAGS_PER_CARD:
        raise ValidationError(f"Use at most {MAX_TAGS_PER_CARD} tags per card.")

    if any(len(t) > MAX_TAG_CHARS for t in tags):
        raise ValidationError(f"Tags are limited to {MAX_TAG_CHARS} characters each.")

    return tags or ["other"]


def image_bytes_to_data_uri(data: bytes) -> str:
    """
    Validates an uploaded image and returns it as a data URI.

    The file is checked by decoding its actual contents with Pillow, not by
    trusting its name or the browser-reported type, so a renamed non-image
    file is rejected. Also enforces size, format and pixel limits.
    """
    if not data:
        raise ValidationError("The uploaded image is empty.")

    if len(data) > MAX_IMAGE_BYTES:
        raise ValidationError(f"Images must be under {MAX_IMAGE_BYTES // 1_000_000} MB.")

    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt, (width, height) = img.format, img.size
            img.verify()  # detects truncated/corrupt files without fully decoding them
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ValidationError("That file isn't a readable image.") from e

    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError("Images must be PNG, JPEG or WEBP.")

    if width * height > MAX_IMAGE_PIXELS:
        raise ValidationError("That image's dimensions are too large.")

    return f"data:{ALLOWED_IMAGE_FORMATS[fmt]};base64,{base64.b64encode(data).decode('ascii')}"


# =============================================================================
# Workspace
# =============================================================================
@dataclass
class DeckWorkspace:
    """One visitor's view of the deck: the shared base deck plus their own changes."""

    base: pd.DataFrame                                   # shared across sessions; treat as read-only
    added: dict[str, dict] = field(default_factory=dict)
    edits: dict[str, dict] = field(default_factory=dict)
    hidden: set[str] = field(default_factory=set)
    _next_number: int = field(init=False)                # display number for the next added card

    def __post_init__(self) -> None:
        self._base_ids = set(self.base[ID])
        self._reset_numbering()

    def _reset_numbering(self) -> None:
        """Visitor cards are numbered after the last base card (162, 163, ...)."""
        self._next_number = int(self.base[NUMBER].max()) + 1 if len(self.base) else 1

    # ---- Reading ------------------------------------------------------------
    def cards(self) -> pd.DataFrame:
        """
        Returns the visitor's current deck with CARD_COLUMNS: base cards they
        haven't deleted (with their edits applied), followed by cards they added.
        """
        records = self.base[~self.base[ID].isin(self.hidden)].to_dict("records")

        for rec in records:
            if rec[ID] in self.edits:
                rec.update(self.edits[rec[ID]])

        records.extend(dict(card) for card in self.added.values())
        return pd.DataFrame(records, columns=CARD_COLUMNS)

    def get(self, card_id: str) -> dict:
        """Returns one card as a dict. Raises ValidationError if it doesn't exist (or was deleted)."""
        deck = self.cards()
        match = deck[deck[ID] == card_id]

        if match.empty:
            raise ValidationError("That card no longer exists.")

        return match.iloc[0].to_dict()

    def is_modified(self) -> bool:
        """True if the visitor has added, edited or deleted anything."""
        return bool(self.added or self.edits or self.hidden)

    # ---- Internal checks ----------------------------------------------------
    def _check_duplicate(self, question: str, ignore_id: str | None = None) -> None:
        """Rejects a question that another visible card already asks (case/spacing ignored)."""
        key = normalize_question(question)
        deck = self.cards()
        dupes = deck[(deck[QUESTION].map(normalize_question) == key) & (deck[ID] != ignore_id)]

        if not dupes.empty:
            raise ValidationError(f"Card #{int(dupes.iloc[0][NUMBER])} already asks that question.")

    def _uploaded_image_bytes(self, exclude_id: str | None = None) -> int:
        """Approximate size of all images this visitor has uploaded, optionally excluding one card."""
        uris = [c[IMAGE] for cid, c in self.added.items() if cid != exclude_id]
        uris += [e.get(IMAGE, "") for cid, e in self.edits.items() if cid != exclude_id]
        return sum(len(u) * 3 // 4 for u in uris if u)  # base64 is ~4/3 the size of the raw bytes

    def _new_image_uri(self, data: bytes, card_id: str | None = None) -> str:
        """Validates an upload and checks it fits in the visitor's total image budget."""
        if self._uploaded_image_bytes(exclude_id=card_id) + len(data) > MAX_SESSION_IMAGE_BYTES:
            raise ValidationError("Image limit reached for this session. Remove an image or restore the deck.")

        return image_bytes_to_data_uri(data)

    # ---- Changes (stored in the session only) ---------------------------------
    def add_card(self, question: str, answer: str, tags=None, card_type: str = "Custom",
                 image_bytes: bytes | None = None) -> str:
        """Validates and adds a new visitor card. Returns its ID ("v-..." for visitor cards)."""
        if len(self.added) >= MAX_VISITOR_CARDS:
            raise ValidationError(f"Demo limit reached: up to {MAX_VISITOR_CARDS} of your own cards per session.")

        question, answer = validate_text(question, answer)
        self._check_duplicate(question)
        card_id = f"v-{uuid.uuid4().hex[:10]}"
        # Start every column blank (visitor cards have no compound or compound properties).
        self.added[card_id] = {col: "" for col in CARD_COLUMNS}
        self.added[card_id].update({
            ID: card_id,
            NUMBER: self._next_number,
            QUESTION: question,
            ANSWER: answer,
            CARD_TYPE: (card_type or "Custom").strip()[:40],
            TAGS: validate_tags(tags),
            IMAGE: self._new_image_uri(image_bytes) if image_bytes else "",
            SOURCE: "visitor",
        })
        self._next_number += 1
        return card_id

    def edit_card(self, card_id: str, question: str, answer: str, tags=None,
                  image=KEEP_IMAGE) -> None:
        """
        Updates a card's question, answer and tags.
        image: KEEP_IMAGE (default), REMOVE_IMAGE, or the bytes of a new image.

        The card keeps its ID even if the question is reworded, so the
        visitor's study progress on it is preserved.
        """
        self.get(card_id)  # raises if the card is missing or deleted
        question, answer = validate_text(question, answer)
        self._check_duplicate(question, ignore_id=card_id)
        changes = {QUESTION: question, ANSWER: answer, TAGS: validate_tags(tags)}

        if image is REMOVE_IMAGE:
            changes[IMAGE] = ""
        elif image is not KEEP_IMAGE:
            changes[IMAGE] = self._new_image_uri(image, card_id=card_id)

        if card_id in self.added:
            self.added[card_id].update(changes)
        else:
            self.edits.setdefault(card_id, {}).update(changes)

    def delete_card(self, card_id: str) -> None:
        """Removes a visitor card outright, or hides a base card for this visitor only."""
        if card_id in self.added:
            del self.added[card_id]
        elif card_id in self._base_ids and card_id not in self.hidden:
            self.hidden.add(card_id)
            self.edits.pop(card_id, None)
        else:
            raise ValidationError("That card no longer exists.")

    def restore_defaults(self) -> None:
        """Discards all of this visitor's adds, edits and deletes."""
        self.added.clear()
        self.edits.clear()
        self.hidden.clear()
        self._reset_numbering()

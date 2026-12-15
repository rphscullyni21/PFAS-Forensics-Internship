"""
Loads the shared base deck that every visitor starts from.

The base deck is built from two sources:
  1. The Flashcard_Seeds sheet of the EPA 1633A workbook.
  2. data/curated_cards.csv, for cards the team adds by hand (e.g. ones with
     structure images).
Each card is then matched to a compound in the workbook's 1633_Master sheet,
and that compound's properties (class, AFFF relevance, difficulty, ...; see
PROPERTY_FILTERS in constants.py) are copied onto the card for filtering.

This module only reads files; it never writes. Visitors' changes are kept
separately in their session (see workspace.py). It also has no Streamlit
imports, so it can be unit-tested or reused by another app (e.g. Flask).
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

import pandas as pd

from src.constants import (
    ANSWER, CARD_COLUMNS, CARD_TYPE, COMPOUND, CURATED_CARDS_PATH, ID, IMAGE,
    IMAGE_MIME_BY_EXTENSION, MASTER_KEY_COLUMN, MASTER_SHEET, NUMBER,
    PROPERTY_FILTERS, QUESTION, REDUNDANT_TAGS, SOURCE, STRUCTURES_DIR, TAGS,
    WORKBOOK_COLUMN_ALIASES, WORKBOOK_PATH, WORKBOOK_SHEET,
)


class DeckLoadError(Exception):
    """The deck files are missing or malformed. The message explains what to fix."""


# =============================================================================
# Helpers
# =============================================================================
def normalize_question(text: str) -> str:
    """Lowercases and collapses whitespace, so "What  is PFOA?" and "what is pfoa?" match."""
    return " ".join(str(text).strip().lower().split())


def make_card_id(question: str) -> str:
    """
    Builds a card's permanent ID from a short hash of its normalized question.

    Using the question (not the row number) means IDs stay the same when rows
    are reordered or new cards are inserted, so saved progress keeps pointing
    at the right card. Rewording a question produces a new ID.
    """
    digest = hashlib.sha1(normalize_question(question).encode("utf-8")).hexdigest()
    return f"c-{digest[:10]}"


def parse_tags(value) -> list[str]:
    """Turns "a, B,c", a list, or a blank cell into a clean, lowercase, de-duplicated list."""
    if isinstance(value, list):
        raw = value
    elif isinstance(value, str):
        raw = value.split(",")
    else:
        return []

    tags = []

    for t in raw:
        t = str(t).strip().lower()

        if t and t not in tags:
            tags.append(t)

    return tags


def clean_text(value) -> str:
    """Converts a cell value to a trimmed string; blank/NaN cells become ""."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""

    return str(value).strip()


def image_file_to_data_uri(filename: str, folder: Path = STRUCTURES_DIR) -> str:
    """
    Reads an image from data/structures/ and returns it as a data URI that can
    go straight into an <img> tag. Returns "" if the file is missing, has an
    unsupported extension, or the name tries to point outside the folder
    (e.g. "../secret.png").
    """
    if not filename:
        return ""

    path = (folder / filename).resolve()
    mime = IMAGE_MIME_BY_EXTENSION.get(path.suffix.lower())

    if mime is None or folder.resolve() not in path.parents or not path.is_file():
        return ""

    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


# =============================================================================
# Loaders
# =============================================================================
def _map_workbook_columns(raw: pd.DataFrame) -> pd.DataFrame:
    """
    Renames the workbook's headers to our card column names using
    WORKBOOK_COLUMN_ALIASES. Raises DeckLoadError if there is no question or
    answer column, listing the headers that were found.
    """
    lookup = {str(c).strip().lower(): c for c in raw.columns}
    rename = {}

    for target, aliases in WORKBOOK_COLUMN_ALIASES.items():
        match = next((lookup[a] for a in aliases if a in lookup), None)

        if match is not None:
            rename[match] = target

    df = raw.rename(columns=rename)
    missing = [c for c in (QUESTION, ANSWER) if c not in df.columns]

    if missing:
        raise DeckLoadError(
            f"Sheet '{WORKBOOK_SHEET}' needs a question and an answer column. "
            f"Could not find: {', '.join(missing)}. Found columns: {list(raw.columns)}"
        )

    return df


def load_workbook_cards(path: Path = WORKBOOK_PATH, sheet: str = WORKBOOK_SHEET) -> pd.DataFrame:
    """Reads cards from the workbook's seed sheet. Columns other than the card columns are ignored."""
    if not path.is_file():
        raise DeckLoadError(f"Workbook not found at {path}")

    try:
        raw = pd.read_excel(path, sheet_name=sheet)
    except ValueError as e:  # pandas raises ValueError when the sheet doesn't exist
        raise DeckLoadError(f"Could not read sheet '{sheet}' from {path.name}: {e}") from e

    df = _map_workbook_columns(raw)
    df[SOURCE] = "workbook"
    df[IMAGE] = ""
    return df


def load_curated_cards(path: Path = CURATED_CARDS_PATH) -> pd.DataFrame:
    """
    Reads the team's hand-added cards. The file is optional.
    Columns: question, answer, card_type, compound (an abbreviation from
    1633_Master; optional, detected from the question if blank), tags,
    image_file (a file name inside data/structures/, or blank).
    """
    if not path.is_file():
        return pd.DataFrame(columns=[QUESTION, ANSWER, CARD_TYPE, TAGS, IMAGE, SOURCE])

    df = pd.read_csv(path, dtype=str, keep_default_na=False)

    for col in (QUESTION, ANSWER):
        if col not in df.columns:
            raise DeckLoadError(f"{path.name} needs a '{col}' column.")

    image_files = df["image_file"] if "image_file" in df.columns else pd.Series("", index=df.index)
    df[IMAGE] = image_files.map(image_file_to_data_uri)
    df[SOURCE] = "curated"
    return df


def load_compound_table(path: Path = WORKBOOK_PATH, sheet: str = MASTER_SHEET) -> pd.DataFrame:
    """
    Reads the 1633_Master sheet: one row per compound, indexed by abbreviation,
    all values as trimmed strings. Compound data is optional extra information,
    so a missing sheet returns an empty table instead of stopping the app.
    """
    try:
        raw = pd.read_excel(path, sheet_name=sheet, dtype=str)
    except (ValueError, FileNotFoundError):
        return pd.DataFrame()

    if MASTER_KEY_COLUMN not in raw.columns:
        return pd.DataFrame()

    table = raw.fillna("").apply(lambda col: col.str.strip())
    table = table[table[MASTER_KEY_COLUMN] != ""].drop_duplicates(MASTER_KEY_COLUMN)
    return table.set_index(MASTER_KEY_COLUMN)


def find_compound(question: str, abbreviations: set[str]) -> str:
    """
    Finds which compound a question is about by looking for an exact
    abbreviation as a whole word (case-sensitive), e.g. "PFOS" in "What head
    group does PFOS have?". Whole-word matching stops "PFOS" from matching
    inside "PFOSA". If several match, the longest wins. Returns "" if none.
    """
    words = set(re.findall(r"[A-Za-z0-9:\-]+", question))
    matches = words & abbreviations
    return max(matches, key=len) if matches else ""


def attach_compound_properties(df: pd.DataFrame, compounds: pd.DataFrame) -> pd.DataFrame:
    """
    Fills in each card's compound (from a "compound" column if the source has
    one, otherwise detected from the question) and copies that compound's
    PROPERTY_FILTERS values onto the card. Also removes tags that only repeat
    information about the compound (e.g. "pfca", "high"), plus REDUNDANT_TAGS.
    """
    df = df.copy()
    abbreviations = set(compounds.index)
    given = df[COMPOUND].map(clean_text) if COMPOUND in df.columns else pd.Series("", index=df.index)
    detected = df[QUESTION].map(lambda q: find_compound(q, abbreviations))
    df[COMPOUND] = given.where(given.isin(abbreviations), detected)

    for column, (header, _label) in PROPERTY_FILTERS.items():
        values = compounds[header] if header in compounds.columns else pd.Series(dtype=str)
        df[column] = df[COMPOUND].map(values).fillna("")

    def without_redundant(tags: list[str], compound: str) -> list[str]:
        known = {v.lower() for v in compounds.loc[compound]} if compound else set()
        return [t for t in tags if t not in known and t not in REDUNDANT_TAGS]

    df[TAGS] = [without_redundant(t, c) for t, c in zip(df[TAGS], df[COMPOUND])]
    return df


def _finalize(df: pd.DataFrame) -> pd.DataFrame:
    """
    Puts combined cards into their final shape: cleans text and tags, drops
    rows missing a question or answer, drops repeated questions (the first
    copy wins, so workbook cards beat curated ones), then assigns IDs and
    display numbers.
    """
    df = df.copy()

    for col in (QUESTION, ANSWER, CARD_TYPE, IMAGE):
        if col not in df.columns:
            df[col] = ""

        df[col] = df[col].map(clean_text)

    df[TAGS] = df[TAGS].map(parse_tags) if TAGS in df.columns else [[] for _ in range(len(df))]

    df = df[(df[QUESTION] != "") & (df[ANSWER] != "")]
    df = df[~df[QUESTION].map(normalize_question).duplicated(keep="first")]

    df[ID] = df[QUESTION].map(make_card_id)
    df[NUMBER] = range(1, len(df) + 1)
    return df.reset_index(drop=True)


def load_base_deck() -> pd.DataFrame:
    """
    Main entry point: returns the full base deck (workbook cards, then curated
    cards) with exactly CARD_COLUMNS. Raises DeckLoadError if nothing usable
    was found.
    """
    combined = pd.concat([load_workbook_cards(), load_curated_cards()], ignore_index=True)
    deck = attach_compound_properties(_finalize(combined), load_compound_table())[CARD_COLUMNS]

    if deck.empty:
        raise DeckLoadError("The deck is empty after loading the workbook and curated cards.")

    return deck


def deck_files_version() -> tuple:
    """
    Last-modified times of the deck files. The UI passes this to its cache so
    an edited workbook or curated_cards.csv is picked up without restarting
    the app.
    """
    return tuple(p.stat().st_mtime if p.is_file() else 0 for p in (WORKBOOK_PATH, CURATED_CARDS_PATH))

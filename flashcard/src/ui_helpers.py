"""
Streamlit rendering helpers used by main.py.

A note on safety: Streamlit only renders raw HTML when unsafe_allow_html=True
is passed. Every place that does so here runs visitor text through
safe_text(), and only renders images that match a strict data-URI pattern,
so a visitor can't inject HTML or scripts through a card.
"""

from __future__ import annotations

import html
import re

import pandas as pd
import streamlit as st

from src.constants import (
    ANSWER, CARD_TYPE, COMPOUND, IMAGE, N_CARDS_PER_ROW, NUMBER,
    PROPERTY_FILTERS, QUESTION, SOURCE, STYLE_PATH, TAGS,
)

# Accepts only base64 PNG/JPEG/WEBP data URIs: no external URLs and no stray quotes or markup.
_DATA_URI_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")


# =============================================================================
# Styling
# =============================================================================
def apply_styles() -> None:
    """Injects src/style.css. Base colors come from .streamlit/config.toml, not from here."""
    if STYLE_PATH.is_file():
        st.markdown(f"<style>{STYLE_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


# =============================================================================
# Safe HTML building blocks
# =============================================================================
def safe_text(text: str) -> str:
    """Escapes HTML special characters and turns line breaks into <br>."""
    return html.escape(str(text)).replace("\n", "<br>")


def safe_image_html(data_uri: str, extra_style: str = "") -> str:
    """Returns an <img> block for a valid image data URI, or "" for anything else."""
    if not data_uri or not _DATA_URI_RE.match(data_uri):
        return ""

    return (
        f'<div class="formula-image-container" style="{html.escape(extra_style)}">'
        f'<img class="formula-image" src="{data_uri}" alt="Molecular structure" /></div>'
    )


# =============================================================================
# Review card
# =============================================================================
def render_card_front(card: dict) -> None:
    """Draws the question "speech bubble" (styled by .blockquote in style.css)."""
    st.markdown(
        f"""
        <div class="blockquote-wrapper"><div class="blockquote">
            <h1><span>{safe_text(card[QUESTION])}</span>{safe_image_html(card[IMAGE])}</h1>
            <h4>&mdash; Question no. {int(card[NUMBER])}</h4>
        </div></div>
        """,
        unsafe_allow_html=True,
    )


def render_answer(card: dict) -> None:
    """Draws the revealed answer panel."""
    st.markdown(f'<div class="answer">{safe_text(card[ANSWER])}</div>', unsafe_allow_html=True)


# =============================================================================
# Deck table & search results
# =============================================================================
def deck_for_display(df: pd.DataFrame) -> pd.DataFrame:
    """
    Table-friendly copy of the deck: tags joined into text, the image data
    swapped for a yes/blank flag (the raw data is huge and unreadable), and
    readable column headers.
    """
    columns = [NUMBER, QUESTION, ANSWER, CARD_TYPE, COMPOUND, *PROPERTY_FILTERS, TAGS, SOURCE]
    out = df[columns].copy()
    out[TAGS] = out[TAGS].map(", ".join)
    out[IMAGE] = df[IMAGE].map(lambda v: "yes" if v else "")
    labels = {column: label for column, (_header, label) in PROPERTY_FILTERS.items()}
    return out.rename(columns=lambda c: labels.get(c, c.replace("_", " ").capitalize()))


def view_deck(df: pd.DataFrame) -> None:
    """Shows the cards as a sortable table with a CSV download button."""
    if df.empty:
        st.info("No cards match the current filters.")
        return

    display = deck_for_display(df)
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button(
        "Download these cards as CSV",
        data=display.to_csv(index=False).encode("utf-8"),
        file_name="pfas_flashcards_export.csv",
        mime="text/csv",
    )


def show_search_results(results: pd.DataFrame) -> None:
    """Lays search matches out in a grid N_CARDS_PER_ROW wide, each with a collapsible answer."""
    st.caption(f"{len(results)} matching card(s)")
    cols = None

    for n, (_, row) in enumerate(results.iterrows()):
        col_index = n % N_CARDS_PER_ROW

        if col_index == 0:  # start a new row of columns
            st.divider()
            cols = st.columns(N_CARDS_PER_ROW, gap="large")

        with cols[col_index]:
            details = " · ".join(v for v in (row[CARD_TYPE], row[COMPOUND]) if v)
            st.caption(f"Question no. {int(row[NUMBER])} · {details or 'Uncategorized'}")
            st.markdown(f"**{safe_text(row[QUESTION])}**", unsafe_allow_html=True)
            image = safe_image_html(row[IMAGE])

            if image:
                st.markdown(image, unsafe_allow_html=True)

            with st.expander("Show answer"):
                st.markdown(safe_text(row[ANSWER]), unsafe_allow_html=True)

"""
The Streamlit page: layout, widgets, and wiring to the logic modules.

How Streamlit runs this: the whole script re-runs from the top every time a
visitor clicks or types anything. Values that must survive between runs live
in st.session_state, which is private to each browser session:
    workspace   DeckWorkspace          the visitor's editable copy of the deck
    progress    ProgressStore          their study schedule
    review      ReviewSession          their place in the review queue
    revealed_id str | None             card whose answer is currently showing
    flash       str | None             one-time message to show on the next run

Buttons use on_click callbacks, which run *before* the page re-runs, so the
page always draws the updated state. Callbacks can't draw on the page
themselves; they queue messages with flash() instead.

Run from the flashcard/ folder:  streamlit run app.py
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from src.constants import (
    ANSWER, CARD_TYPE, COMPOUND, DEFAULT_TAGS, ID, IMAGE, MAX_ANSWER_CHARS,
    MAX_QUESTION_CHARS, MAX_SEARCH_CHARS, MAX_VISITOR_CARDS, NUMBER,
    PROPERTY_FILTERS, QUESTION, TAGS,
)
from src.deck import DeckLoadError, deck_files_version, load_base_deck
from src.progress import InMemoryProgressStore
from src.review import ReviewSession, all_tags, all_values, filter_cards, search_cards
from src.scheduler import EASY, HARD, MEDIUM
from src.ui_helpers import (
    apply_styles, render_answer, render_card_front, safe_image_html,
    show_search_results, view_deck,
)
from src.workspace import KEEP_IMAGE, REMOVE_IMAGE, DeckWorkspace, ValidationError

CRAM_LABEL = "Cram mode (all cards)"
SPACED_LABEL = "Spaced repetition (due cards)"
IMAGE_UPLOAD_TYPES = ["png", "jpg", "jpeg", "webp"]


# =============================================================================
# Shared data
# =============================================================================
@st.cache_data(show_spinner="Loading the PFAS deck…")
def cached_base_deck(files_version: tuple) -> pd.DataFrame:
    """
    Loads the base deck once and shares it across all sessions.

    files_version (the deck files' modified times) is part of the cache key,
    so editing the workbook or curated_cards.csv triggers a reload. Sessions
    already open keep the deck they started with; new sessions get the update.
    """
    return load_base_deck()


# =============================================================================
# Session state
# =============================================================================
def init_session() -> None:
    """Creates the visitor's session objects on their first page load (see module docstring)."""
    if "workspace" not in st.session_state:
        st.session_state.workspace = DeckWorkspace(base=cached_base_deck(deck_files_version()))
        st.session_state.progress = InMemoryProgressStore()
        st.session_state.review = ReviewSession()
        st.session_state.revealed_id = None
        st.session_state.flash = None


def flash(message: str) -> None:
    """Queues a toast message for the next page run."""
    st.session_state.flash = message


def show_flash() -> None:
    """Shows and clears any queued toast message."""
    if st.session_state.flash:
        st.toast(st.session_state.flash)
        st.session_state.flash = None


# =============================================================================
# Button callbacks (run before the page re-draws)
# =============================================================================
def on_rate(rating: str, cram: bool) -> None:
    """Saves an Easy/Medium/Hard rating and moves to the next card."""
    due = st.session_state.review.record_rating(st.session_state.progress, rating, cram, datetime.now())
    st.session_state.revealed_id = None
    flash(f"Next review: {due.strftime('%b %d, %Y')}")


def on_nav(direction: str) -> None:
    """Back/Next buttons. Moving to another card hides the answer again."""
    if direction == "back":
        st.session_state.review.back()
    else:
        st.session_state.review.next()

    st.session_state.revealed_id = None


def on_reveal(card_id: str) -> None:
    """Shows the answer for one specific card."""
    st.session_state.revealed_id = card_id


def on_reset_progress() -> None:
    """Clears the visitor's study schedule; every card becomes due again."""
    st.session_state.progress.reset()
    st.session_state.review = ReviewSession()
    flash("Your study progress was reset.")


def on_restore_deck() -> None:
    """Throws away the visitor's adds, edits and deletes."""
    st.session_state.workspace.restore_defaults()
    st.session_state.review = ReviewSession()
    flash("Deck restored to the original cards.")


# =============================================================================
# Page sections
# =============================================================================
def sidebar(deck: pd.DataFrame) -> tuple[bool, dict, list, bool]:
    """
    Draws the study controls and filters.
    Returns (cram, filters, tags, match_all_tags), where filters maps a card
    column to its selected values (see review.filter_cards).
    """
    with st.sidebar:
        st.markdown("### 🧬 Study controls")
        mode = st.radio(
            "Practice strategy", [SPACED_LABEL, CRAM_LABEL],
            help="Spaced repetition shows only cards that are due. Cram mode shows every card.",
        )
        st.markdown("---")
        st.markdown("### 🎛️ Filters")
        filters = {
            CARD_TYPE: st.multiselect("Card type", all_values(deck, CARD_TYPE)),
            COMPOUND: st.multiselect("Compound", all_values(deck, COMPOUND, deck_order=True)),
        }

        # One dropdown per compound property defined in constants.PROPERTY_FILTERS.
        for column, (_header, label) in PROPERTY_FILTERS.items():
            options = all_values(deck, column)

            if options:
                filters[column] = st.multiselect(label, options)

        tags, match_all = [], False
        tag_choices = all_tags(deck)

        if tag_choices:  # only shown once there are tags beyond the compound properties
            tags = st.multiselect("Tags", tag_choices)
            match_all = st.toggle("Card must have all selected tags", value=False, disabled=len(tags) < 2)

        st.markdown("---")
        st.button("🔄 Reset my progress", use_container_width=True, on_click=on_reset_progress)

        if st.session_state.workspace.is_modified():
            st.button("↩️ Restore original deck", use_container_width=True, on_click=on_restore_deck)

        st.caption("Your edits and progress are private to this browser session and reset when you leave.")

    return mode == CRAM_LABEL, filters, tags, match_all


def review_tab(filtered: pd.DataFrame, cram: bool) -> None:
    """
    Shows the current card. The answer and rating buttons stay hidden until
    "Show answer" is clicked for that card.
    """
    review: ReviewSession = st.session_state.review
    card_id = review.current_id()

    if filtered.empty:
        st.info("No cards match the current filters.")
        return

    if card_id is None:
        st.success("🎉 You're all caught up. No cards in this selection are due. "
                   "Switch to cram mode to keep practicing.")
        return

    card = filtered[filtered[ID] == card_id].iloc[0].to_dict()
    st.caption(f"Card {review.position + 1} of {len(review.queue)}")
    render_card_front(card)

    back_col, _, next_col = st.columns([1, 2, 1])
    back_col.button("⬅️ Back", on_click=on_nav, args=("back",),
                    disabled=not review.can_go_back(), use_container_width=True)
    next_col.button("Next ➡️", on_click=on_nav, args=("next",),
                    disabled=not review.can_go_next(), use_container_width=True)

    if st.session_state.revealed_id != card_id:
        st.button("Show answer", on_click=on_reveal, args=(card_id,), use_container_width=True)
        return

    render_answer(card)
    st.markdown("**How well did you know it?**")

    for col, label, rating in zip(st.columns(3, gap="large"),
                                  ("Easy", "Medium", "Hard"), (EASY, MEDIUM, HARD)):
        col.button(label, key=f"rate_{rating}", on_click=on_rate, args=(rating, cram),
                   use_container_width=True)


def tag_options(deck: pd.DataFrame) -> list[str]:
    """Tags offered when adding or editing: the defaults plus any already in the deck."""
    return sorted(set(DEFAULT_TAGS) | set(all_tags(deck)))


def add_tab(deck: pd.DataFrame) -> None:
    """Form for adding a card to the visitor's session deck. Validation errors appear under the form."""
    st.caption(f"Cards you add stay in your session only (up to {MAX_VISITOR_CARDS}).")

    with st.form("add_card", clear_on_submit=True):
        question = st.text_input("Question", max_chars=MAX_QUESTION_CHARS)
        answer = st.text_area("Answer", max_chars=MAX_ANSWER_CHARS)
        tags = st.multiselect("Tags", tag_options(deck), default=["other"])
        image = st.file_uploader("Structure image (optional)", type=IMAGE_UPLOAD_TYPES)
        submitted = st.form_submit_button("Add card")

    if submitted:
        try:
            st.session_state.workspace.add_card(
                question, answer, tags, image_bytes=image.getvalue() if image else None
            )
        except ValidationError as e:
            st.error(str(e))
            return

        flash("Card added to your deck.")
        st.rerun()


def manage_tab(deck: pd.DataFrame) -> None:
    """Pick any card, then edit it or delete it (deleting requires a confirmation tick)."""
    ws: DeckWorkspace = st.session_state.workspace

    if deck.empty:
        st.info("Your deck is empty. Use “Restore original deck” in the sidebar.")
        return

    labels = {row[ID]: f"#{row[NUMBER]}: {row[QUESTION][:65]}" for _, row in deck.iterrows()}
    card_id = st.selectbox("Choose a card", list(labels), format_func=labels.get)
    card = ws.get(card_id)

    # The form key includes the card ID so its fields refill when a different card is chosen.
    with st.form(f"edit_{card_id}"):
        question = st.text_input("Question", value=card[QUESTION], max_chars=MAX_QUESTION_CHARS)
        answer = st.text_area("Answer", value=card[ANSWER], max_chars=MAX_ANSWER_CHARS)
        tags = st.multiselect("Tags", tag_options(deck), default=card[TAGS])
        new_image = st.file_uploader("Replace structure image (optional)", type=IMAGE_UPLOAD_TYPES)
        remove_image = False

        if card[IMAGE]:
            st.markdown(safe_image_html(card[IMAGE], "max-width:150px"), unsafe_allow_html=True)
            remove_image = st.checkbox("Remove the current image")

        saved = st.form_submit_button("Save changes")

    if saved:
        if new_image:
            image_arg = new_image.getvalue()
        else:
            image_arg = REMOVE_IMAGE if remove_image else KEEP_IMAGE

        try:
            ws.edit_card(card_id, question, answer, tags, image=image_arg)
        except ValidationError as e:
            st.error(str(e))
        else:
            flash("Card updated.")
            st.rerun()

    st.markdown("---")
    confirm = st.checkbox("I want to delete this card", key=f"confirm_{card_id}")

    if st.button("🗑️ Delete card", disabled=not confirm, use_container_width=True):
        ws.delete_card(card_id)
        st.session_state.progress.forget([card_id])
        st.session_state.review.remove(card_id)
        flash("Card deleted from your deck. “Restore original deck” brings it back.")
        st.rerun()


def search_tab(filtered: pd.DataFrame) -> None:
    """Search box over the currently filtered cards."""
    text = st.text_input("Search questions, answers and tags (e.g. AFFF, precursor, ECF)",
                         max_chars=MAX_SEARCH_CHARS)

    if text.strip():
        show_search_results(search_cards(filtered, text))


# =============================================================================
# Page
# =============================================================================
def run() -> None:
    """Builds the whole page. Called by app.py on every Streamlit run."""
    st.set_page_config(page_title="PFAS Forensics Flashcards", page_icon="🧬", layout="centered")
    apply_styles()

    try:
        init_session()
    except DeckLoadError as e:
        st.error(f"The flashcard deck couldn't be loaded: {e}")
        st.stop()

    show_flash()
    progress = st.session_state.progress
    now = datetime.now()

    deck = st.session_state.workspace.cards()
    cram, filters, tags, match_all = sidebar(deck)
    filtered = filter_cards(deck, filters, tags, match_all)
    st.session_state.review.sync(filtered, progress, cram, now)

    st.subheader("PFAS Forensics Flashcards")
    m1, m2 = st.columns(2)
    m1.metric("Cards in selection", len(filtered))
    m2.metric("Due now", sum(progress.get(cid).is_due(now) for cid in filtered[ID]))

    review, add, manage, search, table = st.tabs(["🎯 Review", "➕ Add", "✏️ Manage", "🔍 Search", "📊 Deck"])

    with review:
        review_tab(filtered, cram)

    with add:
        add_tab(deck)

    with manage:
        manage_tab(deck)

    with search:
        search_tab(filtered)

    with table:
        view_deck(filtered)

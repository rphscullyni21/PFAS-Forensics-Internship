"""
Tests for everything except the Streamlit page itself.
Run from the flashcard/ folder:  python -m pytest

They use the real workbook in data/, so the counts below (161 cards, 40 per
card type) need updating if the deck content changes.
"""

import io
from datetime import datetime, timedelta

import pytest
from PIL import Image

from src.constants import COMPOUND, ID, IMAGE, MAX_VISITOR_CARDS, NUMBER, QUESTION, STRUCTURES_DIR, TAGS
from src.deck import image_file_to_data_uri, load_base_deck, make_card_id, parse_tags
from src.progress import InMemoryProgressStore
from src.review import ReviewSession, all_values, build_queue, filter_cards, search_cards
from src.scheduler import EASY, HARD, MEDIUM, CardState, rate
from src.workspace import REMOVE_IMAGE, DeckWorkspace, ValidationError, image_bytes_to_data_uri

NOW = datetime(2026, 12, 14, 12, 0)


@pytest.fixture(scope="module")
def base():
    return load_base_deck()


def png_bytes(size=(20, 20)):
    """A small valid PNG for upload tests."""
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "PNG")
    return buf.getvalue()


# ---- deck ----
def test_deck_loads_with_unique_stable_ids(base):
    assert len(base) == 161
    assert base[ID].is_unique
    assert list(base[NUMBER]) == list(range(1, 162))
    assert base.iloc[0][ID] == make_card_id(base.iloc[0][QUESTION])
    assert all(isinstance(t, list) for t in base[TAGS])
    assert (base[IMAGE] != "").sum() == 1  # PFOA card


def test_ids_survive_reload(base):
    assert list(load_base_deck()[ID]) == list(base[ID])


def test_parse_tags():
    assert parse_tags(" A, b ,a,, ") == ["a", "b"]
    assert parse_tags(float("nan")) == []


# ---- scheduler ----
def test_scheduler_intervals():
    s = rate(CardState(), EASY, NOW)
    assert s.interval_days == 4 and s.due == NOW + timedelta(days=4)
    s2 = rate(s, EASY, NOW)
    assert s2.interval_days == 10
    assert rate(s2, HARD, NOW).interval_days == 1
    assert rate(CardState(interval_days=50), EASY, NOW).interval_days == 60
    assert rate(CardState(), MEDIUM, NOW).interval_days == 2


# ---- workspace sandbox ----
def test_visitor_changes_never_touch_base(base):
    before = base.copy(deep=True)
    ws = DeckWorkspace(base=base)
    first = base.iloc[0][ID]
    ws.edit_card(first, "Edited question?", "Edited answer", ["x"])
    ws.delete_card(base.iloc[1][ID])
    new_id = ws.add_card("Brand new question?", "Answer", ["pfas"], image_bytes=png_bytes())
    cards = ws.cards()
    assert len(cards) == 161                       # -1 deleted, +1 added
    assert cards[cards[ID] == first].iloc[0][QUESTION] == "Edited question?"
    assert cards[cards[ID] == new_id].iloc[0][NUMBER] == 162
    assert cards[cards[ID] == new_id].iloc[0][IMAGE].startswith("data:image/png;base64,")
    assert base.equals(before)
    ws.restore_defaults()
    assert len(ws.cards()) == 161 and not ws.is_modified()


def test_two_visitors_are_isolated(base):
    a, b = DeckWorkspace(base=base), DeckWorkspace(base=base)
    a.delete_card(base.iloc[0][ID])
    assert len(a.cards()) == 160 and len(b.cards()) == 161


def test_validation(base):
    ws = DeckWorkspace(base=base)

    with pytest.raises(ValidationError):
        ws.add_card("", "answer")

    with pytest.raises(ValidationError):
        ws.add_card("q" * 1000, "answer")

    with pytest.raises(ValidationError):  # duplicate of a base card, case/space-insensitive
        ws.add_card("  " + base.iloc[0][QUESTION].upper(), "answer")

    with pytest.raises(ValidationError):
        ws.add_card("Q?", "A", image_bytes=b"not an image at all")

    with pytest.raises(ValidationError):
        ws.add_card("Q?", "A", tags=[f"t{i}" for i in range(20)])

    with pytest.raises(ValidationError):
        ws.delete_card("c-doesnotexist")


def test_image_rules():
    assert image_bytes_to_data_uri(png_bytes()).startswith("data:image/png;base64,")
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "GIF")

    with pytest.raises(ValidationError):
        image_bytes_to_data_uri(buf.getvalue())

    with pytest.raises(ValidationError):
        image_bytes_to_data_uri(b"\x89PNG" + b"0" * 2_000_000)


def test_visitor_card_cap(base):
    ws = DeckWorkspace(base=base)

    for i in range(MAX_VISITOR_CARDS):
        ws.add_card(f"Question {i}?", "A")

    with pytest.raises(ValidationError):
        ws.add_card("One too many?", "A")


def test_edit_and_remove_image(base):
    ws = DeckWorkspace(base=base)
    pfoa = base[base[IMAGE] != ""].iloc[0]
    ws.edit_card(pfoa[ID], pfoa[QUESTION], "new answer", ["pfas"], image=REMOVE_IMAGE)
    assert ws.get(pfoa[ID])[IMAGE] == ""


# ---- filtering / search ----
def test_filters_and_search(base):
    assert len(filter_cards(base, {"card_type": ["Class"]})) == 40
    high = filter_cards(base, {"afff_relevance": ["High"]})
    assert len(high) == 16 and set(high[COMPOUND]) == {"PFHxS", "PFHpS", "PFOS", "6:2FTS"}
    combo = filter_cards(base, {"card_type": ["Source"], "afff_relevance": ["High"]})
    assert len(combo) == 4
    assert len(filter_cards(base, tags=["afff"])) == 1            # the curated PFOA card
    both = filter_cards(base, tags=["pfas", "afff"], match_all_tags=True)
    assert all({"pfas", "afff"} <= set(t) for t in both[TAGS])
    assert len(search_cards(base, "afff")) > 0
    assert len(search_cards(base, "(((")) == 0       # not treated as a regex, no crash


# ---- review queue ----
def test_spaced_queue_only_due(base):
    progress = InMemoryProgressStore()
    ids = list(base[ID])
    progress.set(ids[0], CardState(interval_days=4, due=NOW + timedelta(days=4)))
    progress.set(ids[1], CardState(interval_days=1, due=NOW - timedelta(days=1)))
    q = build_queue(base, progress, cram=False, now=NOW)
    assert ids[0] not in q and q[0] == ids[1] and len(q) == 160
    assert len(build_queue(base, progress, cram=True, now=NOW)) == 161


def test_rating_removes_card_in_spaced_mode(base):
    progress, review = InMemoryProgressStore(), ReviewSession()
    review.sync(base, progress, cram=False, now=NOW)
    first = review.current_id()
    review.record_rating(progress, EASY, cram=False, now=NOW)
    assert first not in review.queue and review.current_id() != first
    assert not progress.get(first).is_due(NOW)


def test_filter_change_never_breaks_navigation(base):
    """The original app crashed here: a saved position pointed at a card outside the new filter."""
    progress, review = InMemoryProgressStore(), ReviewSession()
    review.sync(base, progress, cram=True, now=NOW)

    for _ in range(150):
        review.next()

    narrow = filter_cards(base, {"card_type": ["Class"]})
    review.sync(narrow, progress, cram=True, now=NOW)
    assert review.current_id() in set(narrow[ID])
    empty = filter_cards(base, tags=["no-such-tag"])
    review.sync(empty, progress, cram=True, now=NOW)
    assert review.current_id() is None


def test_review_keeps_place_when_card_added(base):
    ws, progress, review = DeckWorkspace(base=base), InMemoryProgressStore(), ReviewSession()
    review.sync(ws.cards(), progress, cram=True, now=NOW)
    review.next(); review.next()
    here = review.current_id()
    ws.add_card("Another?", "Yes")
    review.sync(ws.cards(), progress, cram=True, now=NOW)
    assert review.current_id() == here


def test_curated_images_stay_inside_structures_folder():
    assert image_file_to_data_uri("pfoa.png").startswith("data:image/png;base64,")
    assert image_file_to_data_uri("../curated_cards.csv") == ""
    assert image_file_to_data_uri("missing.png") == ""
    assert image_file_to_data_uri("notes.txt", STRUCTURES_DIR) == ""


def test_session_image_budget(base, monkeypatch):
    import src.workspace as ws_module
    monkeypatch.setattr(ws_module, "MAX_SESSION_IMAGE_BYTES", 2_000)
    ws = DeckWorkspace(base=base)
    img = png_bytes()            # ~80 bytes
    big = png_bytes((300, 300))  # over the patched 2 KB budget once combined
    ws.add_card("First image?", "A", image_bytes=img)

    with pytest.raises(ValidationError):
        for i in range(30):
            ws.add_card(f"Image {i}?", "A", image_bytes=big)


# ---- compound properties ----
def test_every_workbook_card_has_a_compound(base):
    assert (base[COMPOUND] != "").all()
    assert base.groupby(COMPOUND).size().min() == 4
    pfos = base[base[COMPOUND] == "PFOS"].iloc[0]
    assert pfos["pfas_class"] == "Perfluoroalkyl sulfonic acids"
    assert pfos["afff_relevance"] == "High" and pfos["difficulty"] == "Core"


def test_whole_word_compound_matching():
    from src.deck import find_compound
    names = {"PFOS", "PFOSA", "6:2FTS"}
    assert find_compound("What head group does PFOSA have?", names) == "PFOSA"
    assert find_compound("Is PFOS terminal?", names) == "PFOS"
    assert find_compound("What source pattern is suggested by 6:2FTS?", names) == "6:2FTS"
    assert find_compound("A question about nothing?", names) == ""


def test_redundant_tags_removed(base):
    workbook = base[base["source"] == "workbook"]
    assert all(t == [] for t in workbook[TAGS])


def test_filter_value_order(base):
    assert all_values(base, "afff_relevance") == ["Low", "Low to Moderate", "Moderate", "High"]
    assert all_values(base, "difficulty") == ["Core", "Intermediate", "Advanced"]
    assert all_values(base, COMPOUND, deck_order=True)[:3] == ["PFBA", "PFPeA", "PFHxA"]


def test_visitor_cards_have_blank_properties(base):
    ws = DeckWorkspace(base=base)
    cid = ws.add_card("Visitor question?", "A")
    card = ws.get(cid)
    assert card[COMPOUND] == "" and card["afff_relevance"] == ""
    assert len(filter_cards(ws.cards(), {"afff_relevance": ["High"]})) == 16

"""
App-wide configuration: file locations, card column names, and the limits
that keep the public demo safe.

Change values here rather than hard-coding them elsewhere. Every other module
imports from this file.
"""

from pathlib import Path

# =============================================================================
# Paths
# Built from this file's location so the app finds its files no matter which
# folder it's launched from.
# =============================================================================
SRC_DIR = Path(__file__).resolve().parent          # flashcard/src
APP_DIR = SRC_DIR.parent                           # flashcard/
DATA_DIR = APP_DIR / "data"

WORKBOOK_PATH = DATA_DIR / "EPA_1633A_PFAS_Learning_Database.xlsx"
WORKBOOK_SHEET = "Flashcard_Seeds"                 # the sheet that holds one card per row
MASTER_SHEET = "1633_Master"                       # one row per compound with its properties
MASTER_KEY_COLUMN = "Abbreviation"                 # how cards are matched to compounds
CURATED_CARDS_PATH = DATA_DIR / "curated_cards.csv"
STRUCTURES_DIR = DATA_DIR / "structures"           # images named in curated_cards.csv
STYLE_PATH = SRC_DIR / "style.css"

# =============================================================================
# Card columns
# Every card, wherever it came from, is normalized to exactly these columns.
# =============================================================================
ID = "id"                  # stable key derived from the question text, e.g. "c-3f9a1b2c4d"
NUMBER = "number"          # human-friendly display number ("Question no. 12")
QUESTION = "question"
ANSWER = "answer"
CARD_TYPE = "card_type"    # e.g. Class, Head group, Source, Fate
TAGS = "tags"              # list[str] in memory; comma-separated in files
IMAGE = "image"            # data URI ("data:image/png;base64,...") or "" for no image
SOURCE = "source"          # where the card came from: "workbook", "curated" or "visitor"
COMPOUND = "compound"      # abbreviation from 1633_Master (e.g. "PFOS"), or "" if none

# Compound properties copied onto each card from the 1633_Master sheet and
# offered as sidebar filters. To add a filter, add one line here:
#     card column name: (1633_Master header, sidebar label)
PROPERTY_FILTERS = {
    "pfas_class": ("PFAS Class", "PFAS class"),
    "afff_relevance": ("AFFF Relevance", "AFFF relevance"),
    "difficulty": ("Difficulty", "Difficulty"),
}

# Display order for filter values that have a natural order (others sort A-Z).
FILTER_VALUE_ORDER = {
    "afff_relevance": ["Low", "Low to Moderate", "Moderate", "High"],
    "difficulty": ["Core", "Intermediate", "Advanced"],
}

CARD_COLUMNS = [ID, NUMBER, QUESTION, ANSWER, CARD_TYPE, COMPOUND, *PROPERTY_FILTERS,
                TAGS, IMAGE, SOURCE]

# Workbook tags that carry no information (every 1633 card has it). Tags that
# just repeat a compound property (e.g. "pfca", "high") are also dropped
# automatically, since those are now their own filters.
REDUNDANT_TAGS = {"1633"}

# Workbook headers accepted for each card column (matched case-insensitively),
# so small header renames in the spreadsheet don't break loading.
WORKBOOK_COLUMN_ALIASES = {
    QUESTION: ["prompt", "question", "common exam/flashcard question"],
    ANSWER: ["answer", "key learning point"],
    CARD_TYPE: ["card type", "type"],
    TAGS: ["tags", "tag", "keywords"],
}

# Offered in the tag picker alongside any tags already used in the deck.
DEFAULT_TAGS = [
    "pfas", "pfca", "pfsa", "afff", "precursor", "terminal",
    "intermediate", "remediation", "forensics", "other",
]

# =============================================================================
# Images
# =============================================================================
# Image formats we accept, keyed by Pillow's detected format name.
ALLOWED_IMAGE_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}

# Used for curated image files. Explicit on purpose: Python's mimetypes module
# reads the Windows registry and can return odd types (e.g. "image/x-png").
IMAGE_MIME_BY_EXTENSION = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}

# =============================================================================
# Visitor (demo) limits
# Visitors can add, edit and delete cards inside their own session. These caps
# stop one session from using unbounded memory or breaking the layout.
# =============================================================================
MAX_VISITOR_CARDS = 50
MAX_QUESTION_CHARS = 300
MAX_ANSWER_CHARS = 2000
MAX_TAGS_PER_CARD = 8
MAX_TAG_CHARS = 30
MAX_IMAGE_BYTES = 1_000_000                 # per uploaded image
MAX_SESSION_IMAGE_BYTES = 10_000_000        # all of one visitor's uploaded images combined
MAX_IMAGE_PIXELS = 4_000 * 4_000
MAX_SEARCH_CHARS = 100

# =============================================================================
# Display
# =============================================================================
N_CARDS_PER_ROW = 2        # search results grid

# PFAS Forensics Internship - Flashcard Application

An interactive study tool built with Python and Streamlit to help researchers, collaborators and interns learn PFAS (per- and polyfluoroalkyl substances) chemistry, EPA Method 1633A analytes and environmental-forensics concepts.

## Features

- **Spaced repetition**: rate each card Easy / Medium / Hard and it comes back when it's due. Cram mode lets you run through every card.
- **Filters & search**: filter by card type, compound, PFAS class, AFFF relevance and difficulty; search across questions, answers, compounds and tags.
- **Demo-safe editing**: visitors can add, edit and delete cards, but changes stay in their own browser session. The shared deck files are never modified.
- **EPA 1633A deck**: cards are generated from the `Flashcard_Seeds` sheet of the EPA 1633A learning workbook, plus team-curated cards.

## Repository structure

```text
flashcard/
├── .streamlit/config.toml     # Theme colors (read automatically by Streamlit)
├── app.py                     # Entry point: streamlit run app.py
├── requirements.txt
├── data/
│   ├── EPA_1633A_PFAS_Learning_Database.xlsx   # Source workbook (Flashcard_Seeds sheet = cards)
│   ├── curated_cards.csv      # Extra cards maintained by the team
│   └── structures/            # Images referenced by curated_cards.csv (image_file column)
├── src/
│   ├── constants.py           # Paths, column names, visitor limits
│   ├── deck.py                # Loads the shared, read-only deck
│   ├── workspace.py           # Per-visitor sandbox: add/edit/delete + validation
│   ├── progress.py            # Study-progress storage interface (session now, database later)
│   ├── scheduler.py           # Spaced-repetition intervals
│   ├── review.py              # Filtering, search and the review queue
│   ├── ui_helpers.py          # Streamlit rendering helpers
│   ├── main.py                # Streamlit page layout
│   ├── style.css
│   └── assets/                # Background image
└── tests/                     # python -m pytest
```

## Setup

From the `flashcard` folder:

```bash
python -m venv .venv
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# Mac/Linux
source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

Always launch from the `flashcard` folder: Streamlit only picks up `.streamlit/config.toml` (the theme) from the folder you start it in.

Run the tests with `python -m pytest` (install `pytest` first).

## How the code fits together

- `deck.py` loads the shared deck once; the UI caches it and reloads it automatically when the workbook or `curated_cards.csv` changes.
- Each visitor gets a `DeckWorkspace` (their edits), a `ProgressStore` (their schedule) and a `ReviewSession` (their place in the queue), all held in Streamlit's per-session state.
- Everything except `main.py` and `ui_helpers.py` is plain Python with no Streamlit, so it's tested directly and can be reused by the PFAS Source Tracking (Flask) site.
- To add user accounts later, implement a database-backed `ProgressStore` (see `progress.py`).

## Updating the deck

- **Workbook cards:** edit the `Flashcard_Seeds` sheet. It needs `Prompt` and `Answer` columns; `Card Type` and `Tags` (comma-separated) are optional.
- **Compound properties:** the `1633_Master` sheet (one row per compound, keyed by `Abbreviation`). Each card is matched to the compound named in its question, and the compound's properties become filters. To add a filter (e.g. Relative Mobility), add one line to `PROPERTY_FILTERS` in `src/constants.py`.
- **Curated cards:** add a row to `data/curated_cards.csv` (`question, answer, card_type, compound, tags, image_file`). `compound` is optional if the question names the compound. Put any image in `data/structures/` and give its file name in `image_file`.

Each card's ID comes from its question text, so reordering rows doesn't affect anything. Changing a question's wording makes it a new card.

## Data sources

- **EPA Method 1633A** (December 2024): analysis of 40 target PFAS compounds in wastewater, surface water, groundwater, soil, biosolids, sediment, landfill leachate and tissue.

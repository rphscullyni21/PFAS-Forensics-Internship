"""
Entry point for the PFAS flashcard app.

Run from the flashcard/ folder (so Streamlit finds .streamlit/config.toml):
    streamlit run app.py

This file lives at the top of flashcard/ so that the `src` package is
importable. All page code is in src/main.py.
"""

from src.main import run

run()

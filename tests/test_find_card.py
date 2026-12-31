"""HA-300: a person finds the dashboard card by the words LumiLang itself uses, also in a tab opened before it came."""

import json
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parents[1] / "custom_components/lumilang/frontend"


@pytest.mark.parametrize(
    ("language", "words"),
    [
        ("en", ("lumilang", "display", "panel", "design", "screen")),
        ("de", ("lumilang", "display", "panel", "design", "bildschirm")),
    ],
)
def test_the_card_is_found_by_the_words_a_person_types(language: str, words: tuple[str, ...]) -> None:  # @req HA-300
    text = json.loads((FRONTEND / "text.json").read_text("utf-8"))[language]
    read = f"{text['card_name']} {text['card_description']}".lower()  # what Home Assistant's search goes through
    assert [word for word in words if word not in read] == []
    assert "card" not in text["card_name"].lower() and "karte" not in text["card_name"].lower()  # HA adds that word


def test_our_page_brings_the_card_to_a_tab_that_was_open_before() -> None:  # @req HA-300
    page = (FRONTEND.parent / "frontend.py").read_text("utf-8")
    assert "add_extra_js_url(hass, card_url)" in page  # the same address twice runs once
    assert 'config={"card": card_url}' in page
    assert "config.card" in (FRONTEND.parents[2] / "frontend/src/main.tsx").read_text("utf-8")

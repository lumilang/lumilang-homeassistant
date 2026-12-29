"""R-ha-defects (4): a name with letters the panel's text face lacks keeps what the face can draw, not a hole."""

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import icons


@pytest.mark.parametrize(
    ("name", "drawn"),
    [
        ("Łódź", "Lódz"),  # the L-stroke has no Latin-1 letter, z-acute folds to z; ó is in the face and stays
        ("Żółć ąę", "Zólc ae"),
        ("Čaj ďáblův", "Caj dábluv"),  # č and ď fold to c and d; á stays
        ("Dvořák", "Dvorák"),
        ("Luminosité", "Luminosité"),  # what the face has is kept as it is
        ("PM2.5 μg/m³", "PM2.5 µg/m³"),  # Greek mu (what Home Assistant writes) becomes the micro sign the face has
        ("Kitchen ♥♥", "Kitchen"),  # nothing to fold to: dropped, as before
        ("Привет", ""),  # no Latin letter to stand for it: dropped, see the proposal
    ],
)
def test_a_name_keeps_the_letters_the_face_can_draw(name, drawn):
    assert icons.face(name) == drawn


async def test_a_tile_called_by_a_polish_name_shows_it(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.lodz", "on", {"friendly_name": "Łódź lampa", "supported_color_modes": ["onoff"]})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.lodz"]})
    await hass.async_block_till_done()
    text = json.dumps(panel_entry.runtime_data.screen["document"], ensure_ascii=False)
    assert "Lódz lampa" in text

"""The e-paper weather screen (display-fleet HA-67): display-fleet's weather-epaper example, bound to a weather entity.

The document, bindings and state are the example's own files (scripts/weather_screen.py copies them from a pinned
display-fleet commit and holds them to it); here they are read and pointed at the entity a person picked. One document
serves 400x300 and 800x480: it widens itself by the panel's size class, so the choice of board is the panel's.
"""

from __future__ import annotations

import copy
import functools
import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from .bindings import parse_bindings
from .lumilang import parse_document
from .messages import TranslatedError

FOLDER = Path(__file__).parent / "weather_epaper"
EXAMPLE_ENTITY = "weather.home"  # the entity the example's bindings read, replaced by the picked one
SCREEN = "weather"  # the template's name in the screen options and the file name of the shown screen


@functools.cache
def _example() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    def read(name: str) -> Any:
        return json.loads((FOLDER / f"weather-epaper.{name}.json").read_text(encoding="utf-8"))

    return read("lumi"), read("bindings"), read("state")


def _point(value: Any, entity_id: str) -> Any:
    """`value` with the example's weather entity replaced, in an entity id and in a template alike."""
    if isinstance(value, str):
        return value.replace(EXAMPLE_ENTITY, entity_id)
    if isinstance(value, list):
        return [_point(v, entity_id) for v in value]
    if isinstance(value, dict):
        return {k: _point(v, entity_id) for k, v in value.items()}
    return value


async def async_build(hass: HomeAssistant, entity_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """`build`, with the example's files read off the event loop the first time."""
    await hass.async_add_executor_job(_example)
    return build(hass, entity_id)


def build(hass: HomeAssistant, entity_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The document, the bindings and the first state for `entity_id`, a weather entity."""
    if not entity_id.startswith("weather."):
        raise TranslatedError("not_weather", entity=entity_id)
    document, bindings, state = copy.deepcopy(_example())
    bindings = _point(bindings, entity_id)
    parse_bindings(hass, bindings)  # refused here, not on the glass, when the pinned example and the integration part
    parse_document(document)
    # What a binding fills is the entity's, not the example's picture of a day: only the screen's own keys are kept.
    return document, bindings, {k: v for k, v in state.items() if k not in bindings}

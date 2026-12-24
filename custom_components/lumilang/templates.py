"""Starter screens: the options flow's answers as a screen spec."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant

from .spec import AREA_THIS
from .wiring import dimmable as dims

TEMPLATES = ("room", "entities", "lights", "climate", "media")
WEATHER = "weather"
CHOICES = (*TEMPLATES, WEATHER)
# "weather" is no spec of tiles but a LumiLang document: weather_screen.py builds it, the options flow shows it.


def build(
    template: str, options: dict[str, Any], dimmable: Callable[[str], bool] = lambda _entity_id: False
) -> dict[str, Any]:
    """A spec from the options flow's answers. A light `dimmable` names gets a wide tile, which carries the dimmer
    and the colour sheet as HA's own tile does; a 1x1 light only toggles."""
    if template == "room":
        return {"area": AREA_THIS}
    title = options.get("title") or None  # the field says: empty for none
    if template in ("entities", "lights"):
        spec: dict[str, Any] = {
            "tiles": [
                {"entity": e, "size": "2x1"} if e.startswith("light.") and dimmable(e) else e
                for e in options["entities"]
            ]
        }
    elif template in ("climate", "media"):
        spec = {"tiles": [{"entity": options["entity"], "size": "2x2"}]}
    else:
        raise ValueError(f"no starter screen {template!r}")
    if title:
        spec |= {"title": title, "header": "title"}  # the header band draws it in place of the time
    return spec


def dimmable_in(hass: HomeAssistant) -> Callable[[str], bool]:
    """`build`'s `dimmable`: a light whose state says it dims now."""
    return lambda entity_id: (st := hass.states.get(entity_id)) is not None and dims(st.attributes)

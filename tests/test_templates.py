"""Starter screens are specs that compile into valid, bound screens."""

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import display as displays, templates
from custom_components.lumilang.lumilang import check_document, emit_verbs
from custom_components.lumilang.spec import PAGE_VERBS, Context, compile_spec


@pytest.mark.parametrize("name", templates.TEMPLATES)
def test_starter_screen(name):
    if name in ("entities", "lights"):
        opts = {"entities": ["light.a", "light.b", "switch.c"][: 3 if name == "entities" else 2]}
    else:
        opts = {"entity": "climate.x" if name == "climate" else "media_player.x"}
    spec = templates.build(name, opts)
    screen = compile_spec(spec, displays.DEFAULT, Context())
    check_document(screen["document"])
    # A screen that pages also swipes between its pages (the page verbs, which the panel answers itself);
    # its actions answer every page's verbs.
    pages = [compile_spec(spec, displays.DEFAULT, Context(), page=n) for n in range(screen["pages"])]
    verbs = set().union(*(emit_verbs(p["document"]) for p in pages)) - set(PAGE_VERBS)
    assert verbs == set(screen["actions"])


def test_a_title_typed_is_drawn_and_none_is_left_out():
    spec = templates.build("entities", {"entities": ["light.a"], "title": "Living room"})
    assert (spec["title"], spec["header"]) == ("Living room", "title")
    screen = compile_spec(spec, displays.DEFAULT, Context())
    assert "Living room" in json.dumps(screen["document"]["root"])
    for name in ("entities", "lights"):  # "leave empty for none", as the field says
        assert not {"title", "header"} & set(templates.build(name, {"entities": ["light.a"]}))
    with pytest.raises(ValueError):
        templates.build("nope", {})


def test_a_dimmable_light_gets_the_wide_tile_with_its_dimmer():
    dims = {"light.a"}.__contains__
    for name in ("entities", "lights"):
        spec = templates.build(name, {"entities": ["light.a", "light.b", "switch.c"]}, dims)
        assert spec["tiles"] == [{"entity": "light.a", "size": "2x1"}, "light.b", "switch.c"]


async def test_the_built_screen_asks_home_assistant_which_lights_dim(hass):
    hass.states.async_set("light.dims", "on", {"supported_color_modes": ["brightness"]})
    hass.states.async_set("light.plain", "on", {"supported_color_modes": ["onoff"]})
    dims = templates.dimmable_in(hass)
    assert (dims("light.dims"), dims("light.plain"), dims("light.gone")) == (True, False, False)

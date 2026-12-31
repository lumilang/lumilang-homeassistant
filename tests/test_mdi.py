"""Tiles draw HA's `mdi:` icons on a panel that announces them (display-fleet UI-63, UI-60), Phosphor elsewhere."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re

import pytest

from custom_components.lumilang import display as displays, icons
from custom_components.lumilang.spec import compile_spec

from .test_spec import CTX, ENTITIES, SIZES

MDI = frozenset({"mdi", "tint_state"})
GLASS = SIZES["480x320"]


def _nodes(doc: dict) -> list[dict]:
    out: list[dict] = []

    def walk(v):
        if isinstance(v, dict):
            if "type" in v:
                out.append(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return out


def _images(doc: dict) -> list[dict]:
    return [n for n in _nodes(doc) if n["type"] == "image"]


def test_arrow_keys_point_their_way_without_the_icon_set():
    """A panel or a design without `mdi` has no arrow up or down of its own: the caret, not a button's check."""
    drawn = [icons.pick(f"mdi:arrow-{way}", "button") for way in ("left", "right", "up", "down")]
    assert drawn == [icons.glyph(g) for g in ("arrow-left", "arrow-right", "caret-up", "caret-down")]
    assert icons.pick_mdi("mdi:arrow-up", "button") == "mdi:arrow-up"


def test_the_subset_and_every_default_agree():
    assert len(icons.MDI_SUBSET) == 175
    defaults = [*icons.DOMAIN_MDI.values(), *icons.DEVICE_CLASS_MDI.values(), *icons.WEATHER_MDI.values()]
    assert set(defaults) <= icons.MDI_SUBSET


@pytest.mark.parametrize(
    ("icon", "domain", "device_class", "want"),
    [
        ("mdi:robot-vacuum", "vacuum", None, "mdi:robot-vacuum"),  # its own, carried
        ("mdi:sofa-outline", "light", None, "mdi:lightbulb"),  # not carried: its domain's, never another's
        (None, "binary_sensor", "window", "mdi:window-closed"),  # the device class first
        (None, "vacuum", None, "mdi:robot-vacuum"),  # no more borrowing the house
        ("ph:clock", "screen", None, "mdi:clock-outline"),
        (None, "nosuchdomain", None, "mdi:information-outline"),
    ],
)
def test_an_entity_gets_its_mdi_name(icon, domain, device_class, want):
    assert icons.pick_mdi(icon, domain, device_class) == want


@pytest.mark.parametrize(("caps", "mdi"), [(MDI, True), (frozenset({"mdi"}), False), (frozenset(), False)])
def test_only_a_panel_announcing_both_gets_mdi(caps, mdi):
    doc = compile_spec({"tiles": ["light.kitchen"]}, replace(GLASS, caps=caps), CTX)["document"]
    assert bool(_images(doc)) == mdi
    params = json.dumps(doc)
    assert ("mdi:lightbulb" in params) == mdi


def test_an_mdi_icon_is_tinted_as_the_glyph_was_coloured():
    doc = compile_spec({"tiles": list(ENTITIES)}, replace(GLASS, caps=MDI), CTX, page=0)["document"]
    classes = doc["classes"]
    assert classes["glyph"]["tint"] == "muted"
    assert classes["lit"]["tint"] == "bg"  # a lit glyph: the ground's colour on the state's circle
    chips = [i for i in _images(doc) if "glyph" in (i.get("class") or [])]
    assert chips and all(i["alt"] for i in chips)
    assert not any(n.get("type") == "label" and "glyph" in (n.get("class") or []) for n in _nodes(doc))


def test_weather_maps_its_condition_to_mdi():
    screen = compile_spec({"tiles": ["weather.home"]}, replace(GLASS, caps=MDI), CTX)
    icon = next(b for k, b in screen["bindings"].items() if k.endswith(".sky"))
    assert icon["map"]["rainy"] == "mdi:weather-rainy" and icon["default"] == "mdi:weather-partly-cloudy"


def test_the_announce_says_the_caps_whatever_the_glass():
    announce = {"display": {"w": 480, "h": 320, "dpi": 165}, "caps": ["mdi", "tint_state", 3]}
    assert displays.resolve(announce).caps == MDI
    assert displays.resolve(announce, "esp32_2432s024").caps == MDI
    assert displays.resolve({}).caps == frozenset()
    assert displays.resolve(announce).as_dict()["caps"] == ["mdi", "tint_state"]


def test_a_scenes_own_icon_beats_the_domains():
    """ "Movie night" (mdi:movie-open) wore the scene's palette glyph: its own icon had no glyph mapped."""
    assert icons.pick("mdi:movie-open", "scene") == icons.glyph("television")
    assert icons.pick("mdi:water-boiler", "water_heater") == icons.glyph("flame")


def test_every_glyph_the_integration_names_is_on_the_panel():
    """A name the glyph table lacks draws the info glyph: the media volume key showed one."""
    package = Path(icons.__file__).parent
    named = {n for f in package.glob("*.py") for n in re.findall(r'glyph\("([^"]+)"\)', f.read_text("utf-8"))}
    assert named and not named - set(icons.GLYPHS)


def test_no_component_reads_a_key_named_as_its_own_parameter():
    """`{icon}` in a component with an `icon` parameter: the virtual panel's engine read the parameter and drew the
    weather's glyph as the text "\\ue540"; the bound key needs a name of its own."""
    from custom_components.lumilang.tiles import COMPONENTS

    clashes = {
        (name, key)
        for name, component in COMPONENTS.items()
        for key in re.findall(r"\{([a-z_]+)\}", json.dumps(component["root"]))
        if key in (component.get("params") or {})
    }
    assert not clashes


def test_a_players_cover_is_named_by_the_player_while_it_loads():
    """The placeholder draws `alt`: it read "artwork" in English on a German panel."""
    from custom_components.lumilang.tiles import COMPONENTS

    covers = [n for c in COMPONENTS.values() for n in _nodes(c["root"]) if n.get("fit") == "cover"]
    assert covers and all(n["alt"] == {"param": "name"} for n in covers)


@pytest.mark.parametrize("icon", ["mdi:movie-open", "mdi:white-balance-sunny"])
def test_a_scene_whose_icon_the_panel_lacks_gets_the_nearest_it_has(icon):
    """The builder's scenes: the panel's own picture of the same thing, not the scene domain's palette."""
    assert icons.pick_mdi(icon, "scene") != "mdi:palette"
    assert icons.pick_mdi(icon, "scene").removeprefix("mdi:") in icons.MDI_SUBSET


def test_every_mapped_icon_is_drawn_with_an_icon_on_both_panels():
    """No tile goes without an icon: every mdi: name the integration knows has a glyph and a built-in."""
    for name in icons.MDI:
        assert icons.pick(f"mdi:{name}", "scene") in {chr(c) for c in icons.GLYPHS.values()}, name
        assert icons.pick_mdi(f"mdi:{name}", "scene").removeprefix("mdi:") in icons.MDI_SUBSET, name


def test_a_track_title_wraps_to_two_lines_where_the_tile_is_tall_enough():
    """A long title was cut inside a word on a two-row player ("The Best Fireplace Video (3 h…")."""
    from custom_components.lumilang.tiles import COMPONENTS

    for name in ("media", "media_tall", "media_compact", "playing"):
        titles = [n for n in _nodes(COMPONENTS[name]["root"]) if n.get("text") == "{title}"]
        assert titles and all(n["max-lines"] == {"param": "lines"} for n in titles), name
    two = compile_spec(
        {"tiles": [{"entity": "media_player.speaker", "size": "2x1"}]}, displays.BOARDS["esp32_2432s024"], CTX
    )
    assert _node_of(two, "t0").get("lines") == 2
    focus = compile_spec({"layout": "focus", "tiles": ["media_player.speaker"]}, displays.BOARDS["dlc35010r"], CTX)
    assert _node_of(focus, "t0").get("lines") == 2


def _node_of(screen, tid):
    return next(n for n in _nodes(screen["document"]["root"]) if n.get("id") == tid)


@pytest.mark.parametrize(
    ("icon", "device_class", "want"),
    [
        (None, "blind", "list"),
        (None, "awning", "list"),
        (None, None, "list"),
        ("mdi:roller-shade", None, "list"),
        (None, "garage", "garage"),
        (None, "gate", "door"),
        (None, "door", "door"),
    ],
)
def test_a_cover_is_drawn_as_what_it_is_without_mdi(icon, device_class, want):
    assert icons.pick(icon, "cover", device_class) == icons.glyph(want)

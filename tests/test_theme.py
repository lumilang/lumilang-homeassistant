"""HA's theme as the panel's theme message (UI-61): the mapping, and what a panel does with it and its answer."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.const import EVENT_THEMES_UPDATED
from homeassistant.helpers import issue_registry as ir
import pytest
import yaml

from custom_components.lumilang import theme as looks
from custom_components.lumilang.const import CONF_THEME, DOMAIN
from custom_components.lumilang.repairs import THEME_WALKED

from .conftest import fire, published

THEMES = yaml.safe_load((Path(__file__).parent / "fixtures/themes.yaml").read_text())
MARKS = {
    "ok": "#43a047",
    "warn": "#ffa600",
    "danger": "#db4437",
    "light": "#ffc107",
    "heat": "#ff6f22",
    "cool": "#2196f3",
    "water": "#00bcd4",
    "shade": "#926bc7",
}
DARK = {
    "bg": "#111111",
    "surface-1": "#1c1c1c",
    "surface-2": "#2a2a2a",
    "outline": "#2c2c2c",
    "fg": "#e1e1e1",
    "muted": "#9b9b9b",
    **MARKS,
}
LIGHT = {
    "bg": "#fafafa",
    "surface-1": "#ffffff",
    "surface-2": "#ededed",
    "outline": "#e0e0e0",
    "fg": "#212121",
    "muted": "#727272",
    **MARKS,
}


@pytest.mark.parametrize(("mode", "colors"), [("dark", DARK), ("light", LIGHT)])
def test_ha_default_theme(mode, colors):
    assert looks.message(None, mode) == {"seed": "#009ac7", "mode": mode, "colors": colors}


def test_ha_default_is_worn_dark():
    assert looks.frontend({}, "default", None)["mode"] == "dark"


def test_a_one_mode_theme_resolves_its_vars_and_falls_back_for_what_is_not_a_colour():
    msg = looks.message(THEMES["Midnight"])
    assert msg["seed"] == "#7c4dff"  # var(--accent-purple)
    assert msg["mode"] == "dark"
    assert msg["colors"] == {
        **DARK,
        "bg": "#0d0d1a",  # the gradient is not a colour: the page colour below it
        "surface-1": "#16162a",  # rgb()
        "surface-2": "#24243f",
        "outline": "#2c2c2c",  # an alpha divider counts as missing: HA's own
        "fg": "#f0f0ff",
        "muted": "#444455",  # sent as it is; the panel walks it to its floor
        "light": "#ffc107",  # var(--glow, var(--amber-color)): --glow is unset
        "shade": "#7c4dff",
    }


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_a_theme_with_modes_takes_the_mode_block_over_the_base(mode):
    msg = looks.message(THEMES["Sand"], mode)
    block = THEMES["Sand"]["modes"][mode]
    base = DARK if mode == "dark" else LIGHT
    assert msg["seed"] == "#b5651d" and msg["mode"] == mode
    assert msg["colors"]["warn"] == "#e08a00"
    assert msg["colors"]["bg"] == block["primary-background-color"]
    assert msg["colors"]["fg"] == block["primary-text-color"]
    assert msg["colors"]["muted"] == block.get("secondary-text-color", base["muted"])
    assert msg["colors"]["surface-2"] == base["surface-2"]


def test_a_light_theme_without_modes_is_worn_light():
    msg = looks.message({"primary-background-color": "#fdfdfd", "primary-color": "#f00"})
    assert msg["mode"] == "light" and msg["seed"] == "#ff0000"
    assert msg["colors"]["fg"] == LIGHT["fg"]


def test_an_opaque_rgba_is_a_colour():
    assert looks.message({"primary-text-color": "rgba(1, 2, 3, 1.0)"})["colors"]["fg"] == "#010203"


def test_a_cycle_or_a_chain_too_deep_counts_as_missing():
    cycle = {"primary-text-color": "var(--a)", "a": "var(--b)", "b": "var(--a)"}
    assert looks.message(cycle)["colors"]["fg"] == DARK["fg"]
    deep = {"primary-text-color": "var(--v0)", **{f"v{i}": f"var(--v{i + 1})" for i in range(9)}, "v9": "#123456"}
    assert looks.message(deep)["colors"]["fg"] == DARK["fg"]


def test_the_dark_default_theme_goes_first():
    assert looks.frontend(THEMES, "Sand", "Midnight")["seed"] == "#7c4dff"
    assert looks.frontend(THEMES, "Sand", None)["seed"] == "#b5651d"


def test_each_look_sends():
    ha = looks.frontend(THEMES, "Midnight", None)
    assert looks.look_message("ha", None, ha) is ha
    assert looks.look_message("ha_light", None, ha) == looks.message(None, "light")
    assert looks.look_message("seed", "#FF0000", ha) == {"seed": "#ff0000"}
    assert looks.look_message("panel", "#ff0000", ha) is None


def _tone(doc: dict, look: str, msg: dict | None) -> dict:
    return looks.apply(doc, look, msg)["classes"]["tone_light"]


def test_a_tint_is_the_mark_faded_when_the_panel_takes_the_theme_else_hex():
    doc = {"classes": {"tile": {"background-color": "surface-1"}, "tone_light": {"background-color": "light_tint"}}}
    live = looks.apply(json.loads(json.dumps(doc)), "ha", None)
    assert live["classes"]["tile"] == {"background-color": "surface-1", "border-width": 1, "border-color": "outline"}
    assert live["classes"]["tone_light"] == {"background-color": "light", "background-opacity": 20}
    hexed = _tone(json.loads(json.dumps(doc)), "ha", looks.message(None, "dark"))
    assert hexed == {"background-color": "#493d18"}  # #ffc107 at 20 % on #1c1c1c
    assert _tone(json.loads(json.dumps(doc)), "panel", None) == {"background-color": "surface-3"}


# --- on a panel ----------------------------------------------------------------------------------


def _sent(mqtt_mock) -> list:
    return [(json.loads(p) if p else None, r) for p, r in published(mqtt_mock, "dn/lumilang/theme")]


async def test_a_panel_wears_the_ha_theme_and_follows_its_changes(hass, mqtt_mock, panel_entry):
    assert _sent(mqtt_mock) == [(looks.message(None, "dark"), True)]
    hass.data.update(frontend_themes=THEMES, frontend_default_theme="Sand", frontend_default_dark_theme=None)
    hass.bus.async_fire(EVENT_THEMES_UPDATED)
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == (looks.message(THEMES["Sand"], "dark"), True)
    hass.bus.async_fire(EVENT_THEMES_UPDATED)  # nothing changed: nothing sent
    await hass.async_block_till_done()
    assert len(_sent(mqtt_mock)) == 2


@pytest.mark.parametrize(("look", "want"), [("panel", None), ("seed", {"seed": "#00ff00"})])
async def test_the_options_look_is_sent(hass, mqtt_mock, panel_entry, look, want):
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "display"})
    answer = {"board": "auto", "theme": look, "seed": [0, 255, 0]}
    await hass.config_entries.options.async_configure(result["flow_id"], answer)
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == (want, True)


async def test_the_panels_answer_is_diagnosed_and_a_walk_of_chosen_colours_is_a_repair(hass, mqtt_mock, panel_entry):
    issue = f"{THEME_WALKED}.{panel_entry.entry_id}"
    hass.data["frontend_default_dark_theme"] = "midnight"  # the user's own theme for Home Assistant
    walked = {"theme": "hearth-dark", "walked": {"muted": ["#444455", "#8a8a9b"]}, "refused": {}, "rebuilt": False}
    fire(hass, "up/lumilang/theme", walked, retain=True)
    await hass.async_block_till_done()
    found = ir.async_get(hass).async_get_issue(DOMAIN, issue)
    assert found and found.translation_placeholders["walked"] == "muted #444455 → #8a8a9b"
    diag = panel_entry.runtime_data.diagnostics()
    assert diag["data"]["theme"] == walked and diag["theme_sent"] == looks.message(None, "dark")
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": {}, "refused": {"cool": "not #rrggbb"}})
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


async def test_a_panel_that_answers_gets_tokens_one_that_never_did_gets_hex(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": panel_entry.runtime_data.device_id, "spec": {"tiles": ["light.kitchen"]}}
    )
    await hass.async_block_till_done()
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert doc["classes"]["tile"]["background-color"] == "#1c1c1c"
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": {}, "refused": {}})
    await hass.async_block_till_done()
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert doc["classes"]["tile"]["background-color"] == "surface-1"
    assert doc["classes"]["tone_light"] == {"background-color": "light"}


@pytest.mark.parametrize(
    ("minor", "before", "after"), [(1, "ha_dark", "ha"), (1, "panel", "panel"), (2, "ha_dark", "ha_dark")]
)
async def test_the_old_default_look_follows_ha(hass, mqtt_mock, entry, minor, before, after):
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={CONF_THEME: before}, minor_version=minor)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options[CONF_THEME] == after and entry.minor_version == 3


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_ha_colours_drawn_as_hex_hold_the_floors_a_panel_walks_them_to(mode):
    """A panel before UI-61, and the editor's renderer, draw HA's colours as given: walked here as a panel walks them.
    HA's own secondary text, #9b9b9b on #1c1c1c, read Lc 47; its amber, #ffc107 on #fafafa, Lc 21."""
    msg = looks.message(None, mode)
    c = looks.palette("ha", msg)
    for token, (ground, lc, ratio) in looks._FLOORS.items():
        assert abs(looks._apca(c[token], c[ground])) >= lc and looks._wcag(c[token], c[ground]) >= ratio, token
    assert c["fg"] == msg["colors"]["fg"] and c["surface-1"] == msg["colors"]["surface-1"]  # grounds stay HA's


def test_apca_is_lumilang_themes():
    """The figures lumilang-theme's `contrast` gives (frontend/src/vendor/lumilang-theme), to the decimal."""
    assert round(looks._apca("#9b9b9b", "#1c1c1c"), 1) == -46.7
    assert round(looks._apca("#ffc107", "#fff3cd"), 1) == 20.8
    assert round(looks._wcag("#727272", "#ffffff"), 2) == 4.81


async def test_a_restart_with_an_unchanged_screen_sends_no_document(hass, mqtt_mock, panel_entry):  # @req #128
    """After a restart, the stored screen is compiled for the theme message the panel took before, so neither the
    restore nor the retained answer arriving after it sends the panel a document (two parses, its view state lost)."""
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    answer = {"theme": "hearth-dark", "walked": {}, "refused": {}}
    fire(hass, "up/lumilang/theme", answer, retain=True)
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": panel_entry.runtime_data.device_id, "spec": {"tiles": ["light.kitchen"]}}
    )
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc")
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/lumilang/theme", answer, retain=True)  # the broker's retained answer, heard after the restore
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc") == []


async def test_other_firmware_after_a_restart_answers_the_theme_again(hass, mqtt_mock, panel_entry, entry):
    """The kept answer is the firmware's that gave it: a panel updated since is compiled as one that never answered."""
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": {}, "refused": {}}, retain=True)
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": panel_entry.runtime_data.device_id, "spec": {"tiles": ["light.kitchen"]}}
    )
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    await hass.async_block_till_done()
    data = {**entry.data, "announce": {**entry.data["announce"], "fw": "0.9.2"}}
    hass.config_entries.async_update_entry(entry, data=data)
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.data.theme is None


async def test_a_walk_no_one_would_see_opens_no_repair(hass, mqtt_mock, panel_entry):
    """A6: a fresh panel nudges the default theme by a few levels; that is no reason for a warning."""
    walked = {"accent": ["#2196f3", "#219af7"], "fg": ["#ffffff", "#fafafa"]}
    hass.data["frontend_default_dark_theme"] = "midnight"
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": walked, "refused": {}}, retain=True)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"{THEME_WALKED}.{panel_entry.entry_id}") is None


async def test_a_walk_of_home_assistants_built_in_colours_opens_no_repair(hass, mqtt_mock, panel_entry):
    """A6: no one chose the built-in colours, so the panel making them readable is nothing to repair."""
    walked = {"danger": ["#db4437", "#ff5d52"], "muted": ["#9b9b9b", "#b5b6b5"]}  # a fresh lab panel's walk
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": walked, "refused": {}}, retain=True)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"{THEME_WALKED}.{panel_entry.entry_id}") is None

"""Custom themes: made in the editor or registered in YAML, worn by designs and panels as `custom:<id>`.

The editor derives a theme with the vendored lumilang-theme; the integration stores and sends what it derived, held to
the panel's contract (its own when it names one). tests/fixtures/custom_themes.json is what the editor sends
(scripts/custom_theme_cases.mjs).
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
import pytest
import voluptuous as vol

from custom_components.lumilang import theme as looks
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.spec import SPEC_SCHEMA
from custom_components.lumilang.themes import (
    OVERRIDES,
    PIN_V1,
    THEME_SCHEMA,
    THEMES,
    ThemeError,
    ThemeInUse,
    ThemeStore,
    ha_mode,
)

from .conftest import fire, published

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "tests/fixtures/custom_themes.json").read_text())
CONTRACT = json.loads((ROOT / "tests/fixtures/theme-contract.json").read_text())
SENT = [c for c in CASES if "message" in c]
DARK = [c for c in SENT if c["theme"]["mode"] == "dark" and not c["theme"]["overrides"]]
LIGHT = [c for c in SENT if c["theme"]["mode"] == "light" and not c["theme"]["overrides"]]
NIGHT = next(c for c in SENT if c["theme"]["mode"] == "night")
EXTRA = next(c for c in SENT if "glow" in c["theme"]["overrides"])
T = f"{DOMAIN}/themes"
YAML = {
    "Harbour": {"seed": "#03a9f4", "direction": "lumen", "mode": "light", "colors": {"accent": "#0055aa"}},
    "Day and night": {"dark": {"seed": "#c9743a"}, "light": {"seed": "#c9743a", "colors": {"bg": "#fafafa"}}},
}


def _variant(case: dict) -> dict:
    t = case["theme"]
    return {"seed": t["seed"], "direction": t["direction"], "overrides": t["overrides"]} | {
        "message": case["message"],
        "shown": case["shown"],
    }


def _theme(case: dict | None = None, name: str = "Sunset", pair: tuple[dict, dict] | None = None) -> dict:
    if pair:
        variants = {"dark": _variant(pair[0]), "light": _variant(pair[1])}
    else:
        case = case or DARK[0]
        variants = {case["theme"]["mode"]: _variant(case)}
    return {"name": name, "variants": variants, "pin": looks.PIN}


def _data_js() -> dict:
    """lumilang-theme's data.js (vendored): its `export const X = {...};` lines as JSON."""
    text = (ROOT / "frontend/src/vendor/lumilang-theme/data.js").read_text()
    return {m[1]: json.loads(m[2]) for m in re.finditer(r"^export const (\w+) = (.*);$", text, re.M)}


# --- the contract --------------------------------------------------------------------------------


def test_the_default_contract_is_lumilang_themes_at_its_pin():
    data = _data_js()
    assert list(looks.TOKENS) == data["THEME"]["tokens"] == data["CONTRACT"]["colors"]
    assert list(looks.MODES) == data["CONTRACT"]["keys"]["mode"] == CONTRACT["contracts"]["theme"]["keys"]["mode"]
    assert list(looks.DIRECTIONS) == list(data["THEME"]["directions"])
    settable = [k for k, t in CONTRACT["tokens"].items() if t["type"] == "color" and t.get("settable")]
    assert set(looks.TOKENS) == set(settable)
    script = (ROOT / "scripts/lumilang_theme.py").read_text()
    assert f'COMMIT = "{looks.PIN}"' in script  # lumilang_theme.json is the pinned one (its --check holds the rest)


def test_the_fixture_is_what_the_editor_sends():
    """The fixture is the vendored JS's output now: the same derivation the editor runs, not a port."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    got = subprocess.run([node, "scripts/custom_theme_cases.mjs"], cwd=ROOT, check=True, capture_output=True, text=True)
    assert json.loads(got.stdout) == CASES


@pytest.mark.parametrize("case", SENT, ids=lambda c: f"{c['theme']['direction']}-{c['theme']['mode']}")
def test_a_panel_refuses_nothing_the_editor_sends(case):
    extras = tuple(k for k in case["theme"]["overrides"] if k not in looks.TOKENS)
    took = looks.check_message(case["message"], looks.TOKENS + extras)
    assert took["refused"] == {}
    assert took["colors"] == case["message"].get("colors", {})
    assert THEME_SCHEMA(_theme(case))["variants"][case["theme"]["mode"]]["message"] == case["message"]


def test_the_editor_sends_no_theme_it_cannot_derive():
    errors = [c for c in CASES if "error" in c]
    assert {c["theme"]["seed"] for c in errors} == {"#00ee66", "#03a9f4"}
    assert all("cannot be placed" in c["error"] for c in errors)


@pytest.mark.parametrize(
    ("msg", "refused"),
    [
        ({"seed": "red"}, {"seed": "not #rrggbb"}),
        ({"mode": "dim"}, {"mode": "not dark, light or night"}),
        ({"colors": {"sky": "#000000", "fg": "#12345"}}, {"sky": "not a token", "fg": "not #rrggbb"}),
        (
            {"direction": "lumen", "colors": []},
            {"direction": "not seed, mode or colors", "colors": "not seed, mode or colors"},
        ),
        ({"colors": {f"k{i}": "#000000" for i in range(12)}}, {f"k{i}": "not a token" for i in range(8)}),
        ({"colors": {"a.b/c": "#000000"}}, {"a?b?c": "not a token"}),
    ],
)
def test_check_message_says_what_a_panel_refuses_in_its_words(msg, refused):
    assert looks.check_message(msg)["refused"] == refused


def _with(theme: dict, mode: str, **change) -> dict:
    return {**theme, "variants": {mode: {**theme["variants"][mode], **change}}}


@pytest.mark.parametrize(
    "change",
    [
        {"seed": "#ABCDEF"},  # another seed than the message's
        {"direction": "sunset"},
        {"overrides": {"Sky": "#000000"}},
        {"message": {"seed": DARK[0]["theme"]["seed"], "mode": "dark", "colors": {"bg": "#111111"}}},
        {"shown": {"bg": "#111111"}},
    ],
)
def test_a_theme_is_refused_unless_its_message_is_whole_and_its_own(change):
    with pytest.raises(vol.Invalid):
        THEME_SCHEMA(_with(_theme(), "dark", **change))


def test_variants_are_one_mode_or_a_dark_and_light_pair():
    assert set(THEME_SCHEMA(_theme(pair=(DARK[0], LIGHT[0])))["variants"]) == {"dark", "light"}
    with pytest.raises(vol.Invalid):  # a light message under dark
        THEME_SCHEMA({**_theme(), "variants": {"dark": _variant(LIGHT[0])}})
    with pytest.raises(vol.Invalid):
        THEME_SCHEMA({**_theme(), "variants": {"dark": _variant(DARK[0]), "night": _variant(NIGHT)}})
    night = THEME_SCHEMA(_theme(NIGHT))["variants"]["night"]
    assert "colors" not in night["message"] and set(night["shown"]) == set(looks.TOKENS)


def test_a_panels_own_token_is_a_plain_colour_sent_beside_lumilang_themes():
    saved = THEME_SCHEMA(_theme(EXTRA))["variants"]["dark"]
    assert saved["message"]["colors"]["glow"] == "#ffcc00"
    # A panel that defines it gets it; one that doesn't is sent lumilang-theme's tokens only.
    own = ("bg", "fg", "glow")
    assert looks.for_panel(saved["message"], own)["colors"] == {k: saved["message"]["colors"][k] for k in own}
    assert "glow" not in looks.for_panel(saved["message"], looks.TOKENS)["colors"]


def test_a_panel_names_its_own_contract_or_gets_lumilang_themes():
    assert looks.panel_tokens({}, None) == looks.TOKENS
    assert looks.panel_tokens({}, {"theme": "hearth-dark", "walked": {}}) == looks.TOKENS
    report = {"contract": {"version": 3, "colors": ["bg", "fg", "glow"]}}
    assert looks.panel_tokens({}, report) == ("bg", "fg", "glow")
    assert looks.panel_tokens({"theme_contract": {"colors": ["bg", "glow"]}}, None) == ("bg", "glow")
    assert looks.panel_tokens({"theme_contract": {"colors": ["bg", "Not a token"]}}, None) == looks.TOKENS


def test_a_design_names_a_custom_theme_as_its_look():
    for good in ("custom:t0123abcd", "custom:y_day_and_night"):
        assert SPEC_SCHEMA({"tiles": [], "theme": good})["theme"] == good
    for bad in ("custom:", "custom:../x", "custom:T0123ABCD"):
        with pytest.raises(vol.Invalid):
            SPEC_SCHEMA({"tiles": [], "theme": bad})
    msg = DARK[0]["message"]
    assert looks.look_message("custom:t0123abcd", None, {}, {"t0123abcd": msg}.get) == msg
    assert looks.look_message("custom:t0000beef", None, {}, {"t0123abcd": msg}.get) is None  # gone: the panel's own
    # For a renderer that takes no message, every token as hex (a tint, the panel look's `surface-3`).
    doc = {"classes": {"tone_light": {"background-color": "light_tint"}, "tile": {"background-color": "surface-1"}}}
    plain = looks.apply(json.loads(json.dumps(doc)), "custom:t0123abcd", None)
    assert plain == looks.apply(json.loads(json.dumps(doc)), "panel", None)
    hexed = looks.apply(json.loads(json.dumps(doc)), "custom:t0123abcd", msg)["classes"]
    assert hexed == {
        "tone_light": {"background-color": msg["colors"]["surface-3"]},
        "tile": {"background-color": msg["colors"]["surface-1"]},
    }


# --- the store -----------------------------------------------------------------------------------


async def test_store_round_trip(hass, hass_storage):
    store = ThemeStore(hass)
    await store.async_load()
    made = await store.async_create(_theme())
    assert made["id"].startswith("t") and made["rev"] == 1 and made["source"] == "editor"
    again = ThemeStore(hass)
    await again.async_load()
    assert again.get(made["id"]) == made
    assert again.message(made["id"]) == DARK[0]["message"]
    assert hass_storage[f"{DOMAIN}.themes"]["version"] == 2


async def test_a_v1_theme_is_read_as_one_variant_at_its_pin(hass, hass_storage):
    case = DARK[0]
    v1 = {"id": "t0000beef", "name": "Old", **case["theme"], "message": case["message"], "rev": 3}
    v1 |= {"created": "x", "updated": "x"}
    hass_storage[f"{DOMAIN}.themes"] = {
        "version": 1,
        "minor_version": 1,
        "key": "k",
        "data": {"themes": {v1["id"]: v1}},
    }
    store = ThemeStore(hass)
    await store.async_load()
    got = store.get("t0000beef")
    assert got["pin"] == PIN_V1 and got["variants"]["dark"]["message"] == case["message"]
    assert got["variants"]["dark"]["shown"] == case["message"]["colors"]


def test_an_override_names_a_contract_token_in_kebab_case_and_reads_a_snake_one_so(caplog):
    caplog.set_level("INFO")
    got = OVERRIDES({"surface_1": "#112233", "on-accent": "#445566", "glow_2": "#778899"})
    assert got == {"surface-1": "#112233", "on-accent": "#445566", "glow_2": "#778899"}  # a panel's own token stands
    assert "'surface_1' is read as 'surface-1'" in caplog.text


async def test_a_stored_theme_overriding_a_snake_case_token_overrides_the_kebab_one(hass, hass_storage):
    theme = {"id": "t0000beef", "rev": 1, "created": "x", "updated": "x", **THEME_SCHEMA(_theme())}
    theme["variants"]["dark"]["overrides"] = {"surface_1": "#112233", "accent": "#0055aa"}
    hass_storage[f"{DOMAIN}.themes"] = {
        "version": 2,
        "minor_version": 1,
        "key": "k",
        "data": {"themes": {theme["id"]: theme}},
    }
    store = ThemeStore(hass)
    await store.async_load()
    assert store.get("t0000beef")["variants"]["dark"]["overrides"] == {"surface-1": "#112233", "accent": "#0055aa"}


async def test_store_names_are_unique_and_a_copy_is_named_for_its_source(hass):
    store = ThemeStore(hass)
    await store.async_load()
    made = await store.async_create(_theme())
    with pytest.raises(ThemeError, match="already called"):
        await store.async_create(_theme(DARK[1], "sunset"))
    copy = await store.async_duplicate(made["id"])
    assert copy["name"] == "Sunset copy" and copy["variants"] == made["variants"]


async def test_store_update_carries_the_pin_and_says_when_it_was_derived_again(hass):
    store = ThemeStore(hass)
    await store.async_load()
    made = await store.async_create(_theme())
    with pytest.raises(vol.Invalid, match="pin"):
        await store.async_update(made["id"], {"variants": _theme(DARK[1])["variants"]})
    again = await store.async_update(made["id"], {"variants": _theme(DARK[1])["variants"], "pin": looks.PIN}, True)
    assert again["rederived"] is True and again["rev"] == 2
    assert (await store.async_update(made["id"], {"name": "Dusk"}))["rederived"] is False


async def test_a_worn_theme_is_not_deleted(hass):
    wearing: list[str] = []
    store = ThemeStore(hass, lambda _look: wearing)
    await store.async_load()
    made = await store.async_create(_theme())
    wearing.append("Kitchen")
    with pytest.raises(ThemeInUse, match="Kitchen"):
        await store.async_delete(made["id"])
    wearing.clear()
    await store.async_delete(made["id"])
    assert store.list() == []


async def test_a_pair_follows_home_assistants_mode(hass):
    store = ThemeStore(hass)
    await store.async_load()
    made = await store.async_create(_theme(pair=(DARK[0], LIGHT[0])))
    assert ha_mode(hass) == "dark"  # no sun: dark
    hass.states.async_set("sun.sun", "above_horizon")
    assert store.message(made["id"]) == LIGHT[0]["message"]
    hass.states.async_set("sun.sun", "below_horizon")
    assert store.message(made["id"]) == DARK[0]["message"]
    assert store.message(made["id"], "light") == LIGHT[0]["message"]  # the editor's glass picks one


async def test_yaml_themes_are_listed_read_only_and_sent_before_the_editor_derives_them(hass):
    store = ThemeStore(hass)
    await store.async_load()
    store.async_set_yaml(YAML)
    harbour, pair = store.get("y_harbour"), store.get("y_day_and_night")
    assert harbour["read_only"] and harbour["source"] == "yaml" and harbour["pin"] is None
    # Not derived yet: its seed, mode and colours, over the panel's own direction.
    assert store.message("y_harbour") == {"seed": "#03a9f4", "mode": "light", "colors": {"accent": "#0055aa"}}
    assert store.message("y_day_and_night") == {"seed": "#c9743a", "mode": "dark"}
    assert set(pair["variants"]) == {"dark", "light"}
    with pytest.raises(ThemeError, match=r"defined in configuration\.yaml"):
        await store.async_update("y_harbour", {"name": "x"})
    with pytest.raises(ThemeError, match="already called"):
        await store.async_create(_theme(name="harbour"))


async def test_the_editor_derives_a_yaml_theme_once_per_content_and_pin(hass):
    store = ThemeStore(hass)
    await store.async_load()
    store.async_set_yaml({"Plain": {"seed": DARK[0]["theme"]["seed"]}})
    key = store.get("y_plain")["key"]
    derived = {"dark": {"message": DARK[0]["message"], "shown": DARK[0]["shown"]}}
    got = await store.async_derive("y_plain", key, looks.PIN, derived)
    assert got["pin"] == looks.PIN and store.message("y_plain") == DARK[0]["message"]
    assert got["variants"]["dark"]["direction"] == "hearth"  # none in YAML: the panel's default direction
    with pytest.raises(ThemeError, match=r"changed in configuration\.yaml"):
        await store.async_derive("y_plain", "0" * 16, looks.PIN, derived)
    store.async_set_yaml({"Plain": {"seed": "#123456"}})
    assert store.get("y_plain")["pin"] is None  # changed: derived again by the next editor


async def test_a_wrong_yaml_theme_is_left_out_and_two_names_of_one_slug_both_stand(hass, caplog):
    store = ThemeStore(hass)
    await store.async_load()
    store.async_set_yaml(
        {"Ocean Blue": {"seed": "#0077be"}, "ocean-blue": {"seed": "#123456"}, "Bad": {"seed": "red"}, "x" * 61: {}}
    )
    assert [t["id"] for t in store.list()] == ["y_ocean_blue", "y_ocean_blue_2"]
    assert "'Bad' left out" in caplog.text


# --- the websocket API ---------------------------------------------------------------------------


@pytest.fixture
async def ws(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"themes": YAML}})
    return await hass_ws_client(hass)


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def ok(client, **msg):
    reply = await call(client, **msg)
    assert reply["success"], reply
    return reply["result"]


async def test_ws_create_list_update_duplicate_delete(hass, ws):
    made = await ok(ws, type=f"{T}/create", **_theme())
    names = [t["name"] for t in (await ok(ws, type=f"{T}/list"))["themes"]]
    assert names == ["Day and night", "Harbour", "Sunset"]  # YAML's and the editor's, by name
    assert (await ok(ws, type=f"{T}/update", theme_id=made["id"], name="Dusk"))["name"] == "Dusk"
    copy = await ok(ws, type=f"{T}/duplicate", theme_id=made["id"])
    await ok(ws, type=f"{T}/delete", theme_id=copy["id"])
    gone = await call(ws, type=f"{T}/delete", theme_id=copy["id"])
    assert gone["error"]["code"] == "not_found"
    yaml = await call(ws, type=f"{T}/delete", theme_id="y_harbour")
    assert yaml["error"]["code"] == "invalid_theme" and "configuration.yaml" in yaml["error"]["message"]


async def test_ws_refuses_a_message_a_panel_would_refuse(hass, ws):
    bad = _with(_theme(), "dark", message={**DARK[0]["message"], "colors": {**DARK[0]["message"]["colors"], "x": "#0"}})
    reply = await call(ws, type=f"{T}/create", **bad)
    assert reply["error"]["code"] == "invalid_theme" and "refuse" in reply["error"]["message"]


async def test_ws_derive_and_reload_yaml(hass, ws):
    harbour = hass.data[THEMES].get("y_harbour")
    case = next(c for c in SENT if c["theme"]["overrides"] == {"accent": "#0055aa"})
    got = await ok(
        ws,
        type=f"{T}/derive",
        theme_id="y_harbour",
        key=harbour["key"],
        pin=looks.PIN,
        variants={"light": {"message": case["message"], "shown": case["shown"]}},
    )
    assert got["variants"]["light"]["message"] == case["message"]
    hass_yaml = {DOMAIN: {"themes": {"Harbour": {"seed": "#0077be", "mode": "dark"}}}}
    with pytest.MonkeyPatch.context() as mp:

        async def conf(_hass, _domain):
            return hass_yaml

        mp.setattr("custom_components.lumilang.async_integration_yaml_config", conf)
        await hass.services.async_call(DOMAIN, "reload_themes", blocking=True)
    assert [t["name"] for t in hass.data[THEMES].list()] == ["Harbour"]
    assert hass.data[THEMES].message("y_harbour") == {"seed": "#0077be", "mode": "dark"}
    with pytest.MonkeyPatch.context() as mp:

        async def broken(_hass, _domain):
            return None  # configuration.yaml does not load

        mp.setattr("custom_components.lumilang.async_integration_yaml_config", broken)
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(DOMAIN, "reload_themes", blocking=True)
    assert [t["name"] for t in hass.data[THEMES].list()] == ["Harbour"]  # kept


async def test_ws_a_design_wears_only_a_theme_that_exists(hass, ws):
    reply = await call(
        ws,
        type=f"{DOMAIN}/designs/create",
        name="K",
        board="dlc35010r",
        theme="custom:t0000beef",
        pages=[{"tiles": []}],
    )
    assert reply["error"]["code"] == "invalid_design" and "t0000beef" in reply["error"]["message"]
    made = await ok(
        ws, type=f"{DOMAIN}/designs/create", name="K", board="dlc35010r", theme="custom:y_harbour", pages=[]
    )
    assert made["theme"] == "custom:y_harbour"
    reply = await call(ws, type=f"{T}/delete", theme_id="y_harbour")
    assert reply["error"]["code"] == "invalid_theme"  # YAML's: removed in YAML, not here


async def test_ws_compile_carries_the_shown_colours_and_the_compiler_every_variant(hass, ws):
    made = await ok(ws, type=f"{T}/create", **_theme(pair=(DARK[0], LIGHT[0])))
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    design = {
        "name": "K",
        "board": "dlc35010r",
        "theme": f"custom:{made['id']}",
        "pages": [{"tiles": ["light.kitchen"]}],
    }
    got = await ok(ws, type=f"{DOMAIN}/designs/compile", design=design, preview=True, glass="light")
    assert got["screen"]["theme"]["colors"] == LIGHT[0]["shown"]
    assert LIGHT[0]["shown"]["surface-1"] in json.dumps(got["screen"]["document"])
    night = await ok(ws, type=f"{T}/create", **_theme(NIGHT, "Night"))
    design["theme"] = f"custom:{night['id']}"
    got = await ok(ws, type=f"{DOMAIN}/designs/compile", design=design, preview=True)
    assert NIGHT["shown"]["surface-1"] in json.dumps(got["screen"]["document"])  # what the panel shows at night
    info = await ok(ws, type=f"{DOMAIN}/designs/compiler")
    pair = info["themes"]["custom"][made["id"]]
    assert pair["dark"]["message"] == DARK[0]["message"] and pair["light"]["shown"]["colors"] == LIGHT[0]["shown"]


# --- on a panel ----------------------------------------------------------------------------------


def _sent(mqtt_mock) -> list:
    return [json.loads(p) if p else None for p, _r in published(mqtt_mock, "dn/lumilang/theme")]


async def _wear(hass, panel_entry, theme: dict) -> dict:
    made = await hass.data[THEMES].async_create(theme)
    design = await hass.data[DESIGNS].async_create(
        {"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": [{"tiles": []}], "theme": f"custom:{made['id']}"}}
    )
    await panel_entry.runtime_data.async_show_design(design["id"])
    await hass.async_block_till_done()
    return made


async def test_a_panel_wears_its_designs_custom_theme_and_follows_its_saves(hass, mqtt_mock, panel_entry):
    made = await _wear(hass, panel_entry, _theme())
    assert _sent(mqtt_mock)[-1] == DARK[0]["message"]
    # It never answered up/lumilang/theme: its document carries the colours, and follows the theme's saves.
    doc = lambda: json.dumps(panel_entry.runtime_data.screen["document"])  # noqa: E731
    assert DARK[0]["shown"]["surface-1"] in doc()
    await hass.data[THEMES].async_update(made["id"], {"variants": _theme(DARK[1])["variants"], "pin": looks.PIN})
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == DARK[1]["message"]
    assert DARK[1]["shown"]["surface-1"] in doc()
    count = len(_sent(mqtt_mock))
    await hass.data[THEMES].async_update(made["id"], {"name": "Dusk"})  # the same message: nothing sent
    await hass.async_block_till_done()
    assert len(_sent(mqtt_mock)) == count


async def test_a_panel_wearing_a_pair_switches_with_the_sun(hass, mqtt_mock, panel_entry):
    hass.states.async_set("sun.sun", "below_horizon")
    await _wear(hass, panel_entry, _theme(pair=(DARK[0], LIGHT[0])))
    assert _sent(mqtt_mock)[-1] == DARK[0]["message"]
    hass.states.async_set("sun.sun", "above_horizon")
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == LIGHT[0]["message"]
    # The sun's elevation changes every few minutes: no new screen for that, only at sunrise and sunset.
    docs = len(published(mqtt_mock, "dn/lumilang/doc"))
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 12.5})
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == docs


async def test_a_panel_with_its_own_contract_gets_its_tokens_only(hass, mqtt_mock, panel_entry):
    """An OS that defines its own theme variables: an extra token is sent, one it lacks is left out."""
    await _wear(hass, panel_entry, _theme(EXTRA))
    assert "glow" not in _sent(mqtt_mock)[-1]["colors"]  # lumilang-theme's contract: no glow
    own = [t for t in looks.TOKENS if t != "grass"] + ["glow"]
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": {}, "refused": {}, "contract": {"colors": own}})
    await hass.async_block_till_done()
    colors = _sent(mqtt_mock)[-1]["colors"]
    assert colors["glow"] == "#ffcc00" and "grass" not in colors and set(colors) == set(own)
    assert panel_entry.runtime_data.theme_tokens == tuple(own)


async def test_the_options_look_offers_custom_themes_and_the_panel_wears_one(hass, mqtt_mock, panel_entry):
    made = await hass.data[THEMES].async_create(_theme())
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "display"})
    schema = result["data_schema"].schema
    picker = next(v for k, v in schema.items() if str(k) == "theme")
    assert {"value": f"custom:{made['id']}", "label": "Sunset"} in picker.config["options"]
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"board": "auto", "theme": f"custom:{made['id']}"}
    )
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == DARK[0]["message"]
    with pytest.raises(ThemeInUse, match=panel_entry.title):
        await hass.data[THEMES].async_delete(made["id"])


async def test_a_live_preview_sends_the_custom_theme_and_gives_the_saved_one_back(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    made = await hass.data[THEMES].async_create(_theme())
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})
    await hass.async_block_till_done()
    saved = _sent(mqtt_mock)[-1]
    mqtt_mock.async_publish.reset_mock()
    client = await hass_ws_client(hass)
    design = {"theme": f"custom:{made['id']}", "pages": [{"title": "Hall", "tiles": ["switch.fan"]}]}
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/preview", "panel_id": "disp-b2", "design": design, "mine": True}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    themes = published(mqtt_mock, "dn/lumilang/theme")
    assert themes == [(json.dumps(DARK[0]["message"], separators=(",", ":")), False)]  # not retained
    # The design back on a built-in look: the panel's own theme again, while the preview runs on.
    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/preview_update", "panel_id": "disp-b2", "design": {**design, "theme": "panel"}}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert [json.loads(p) if p else None for p, _r in published(mqtt_mock, "dn/lumilang/theme")] == [saved]
    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": 1})
    await client.receive_json()
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == saved  # the panel's own theme again

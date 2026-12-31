"""HA-82: what a kept screen's buttons do is a name Home Assistant knows, looked up at every tap."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import importlib
import json
from pathlib import Path

import homeassistant.components as components
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util.yaml import load_yaml
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.lumilang import asking, catalog, controls, relay_protocol as proto, store_publish
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.bindings import async_values, implied, named_entity, parse_bindings, short_name
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.controls import NoControl
from custom_components.lumilang.files import FILES
from custom_components.lumilang.repairs import EntityMissingFlow

from .conftest import fire, published
from .test_claim import C, design, link_for, serve_pad
from .test_relay import SHOT, T, call, cloud, ok, ws  # noqa: F401 - the fixtures

LONG = "light.the_long_table_in_the_dining_room"
HOME = {
    "cover.window_blind": ("open", {"supported_features": 15, "current_position": 40, "device_class": "blind"}),
    "cover.plain": ("open", {"supported_features": 3}),
    "cover.garage_1": ("closed", {"supported_features": 15, "device_class": "garage"}),
    "cover.skylight": ("closed", {"supported_features": 15, "device_class": "window"}),
    "cover.everything": ("open", {"supported_features": 3, "entity_id": ["cover.plain", "cover.garage_1"]}),
    "lock.front_1": ("locked", {}),
    "alarm_control_panel.home": ("armed_away", {"supported_features": 63}),
    "light.sofa": ("on", {"brightness": 100, "supported_color_modes": ["brightness"]}),
    "light.lamp": ("off", {"supported_color_modes": ["onoff"]}),
    LONG: ("on", {"brightness": 7, "supported_color_modes": ["brightness"]}),
    "fan.attic": ("on", {"supported_features": 57, "percentage": 60, "percentage_step": 20, "preset_modes": ["Eco 2"]}),
    "climate.hall": (
        "heat",
        {
            "supported_features": 1,
            "temperature": 20.5,
            "min_temp": 7,
            "max_temp": 21,
            "target_temp_step": 0.5,
            "hvac_modes": ["off", "heat"],
        },
    ),
    "media_player.radio": ("playing", {"supported_features": 16384 | 1 | 4 | 8, "volume_level": 0.2}),
    "number.delay": ("5", {"min": 1, "max": 9, "step": 2}),
    "select.scene": ("a", {"options": ["Movie night", "{{ now() }}"]}),
    "scene.evening": ("unknown", {}),
    "script.bell": ("off", {}),
    "sensor.t": ("21", {}),
}

SAFE = {"safety": ["cover.garage", "lock"]}


@pytest.fixture
def home(hass):
    for entity_id, (state, attributes) in HOME.items():
        hass.states.async_set(entity_id, state, attributes)


@pytest.fixture
def calls(hass):
    """Every service call of the test, with each service of the table there to be called."""
    for domain, by_name in controls.PLAIN.items():
        for plain in by_name.values():
            hass.services.async_register(domain, plain.service, lambda call: None)
    for service in ("cover.set_cover_position", "light.turn_on", "climate.set_temperature", "climate.set_hvac_mode"):
        hass.services.async_register(*service.split("."), lambda call: None)
    return async_capture_events(hass, "call_service")


def ran(calls) -> list[tuple[str, dict]]:
    return [(f"{c.data['domain']}.{c.data['service']}", c.data["service_data"]) for c in calls]


def press(verb, ident: str = "b") -> dict:
    return {"type": "button", "id": ident, "text": "x", "on": {"tap": verb}}


def screen(*children, **more) -> dict:
    return {"lumilang": 1, "id": "s", "root": {"type": "col", "children": list(children)}, **more}


@pytest.mark.parametrize(
    ("name", "value", "service", "data"),
    [
        ("cover.window_blind.open", None, "cover.open_cover", {}),
        ("cover.window_blind.stop", None, "cover.stop_cover", {}),
        ("cover.window_blind.position", 35, "cover.set_cover_position", {"position": 35}),
        ("cover.window_blind.position", 135, "cover.set_cover_position", {"position": 100}),
        ("cover.window_blind.position.50", None, "cover.set_cover_position", {"position": 50}),
        ("light.sofa.toggle", None, "light.toggle", {}),
        ("light.sofa.brightness", 128.4, "light.turn_on", {"brightness": 128.4}),
        ("light.sofa.brightness_up", None, "light.turn_on", {"brightness": 126}),
        ("fan.attic.percentage_up", None, "fan.set_percentage", {"percentage": 80}),
        ("fan.attic.preset_mode.eco_2", None, "fan.set_preset_mode", {"preset_mode": "Eco 2"}),
        ("climate.hall.temperature_up", None, "climate.set_temperature", {"temperature": 21}),
        ("climate.hall.temperature_down", None, "climate.set_temperature", {"temperature": 20}),
        ("climate.hall.hvac_mode.heat", None, "climate.set_hvac_mode", {"hvac_mode": "heat"}),
        ("media_player.radio.mute", None, "media_player.volume_mute", {"is_volume_muted": True}),
        ("media_player.radio.volume_level", "0.5", "media_player.volume_set", {"volume_level": 0.5}),
        ("number.delay.value_up", None, "number.set_value", {"value": 7}),
        ("select.scene.option.movie_night", None, "select.select_option", {"option": "Movie night"}),
        ("scene.evening.activate", None, "scene.turn_on", {}),
        ("lock.front_1.unlock", None, "lock.unlock", {}),
        ("cover.garage_1.open", None, "cover.open_cover", {}),
        ("script.bell.run", None, "script.turn_on", {}),
    ],
)
async def test_a_known_name_is_one_action_with_literal_values(hass, home, name, value, service, data):
    step = controls.step(hass, name, value)
    target = {"entity_id": ".".join(name.split(".")[:2])}
    assert step == {"action": service, "target": target, **({"data": data} if data else {})}


@pytest.mark.parametrize(
    ("name", "value", "why"),
    [
        ("light.sofa.turn_on", None, "it has on, off, toggle, brightness"),
        ("light.sofa.delete", None, "no control delete"),
        ("light.lamp.brightness", 5, "no control brightness"),
        ("cover.plain.position", 5, "no control position"),
        ("light.ghost.toggle", None, "no such entity"),
        ("sensor.t.on", None, "no control of an entity"),
        ("shell_command.reboot.now", None, "no control of an entity"),
        ("homeassistant.restart.now", None, "no control of an entity"),
        ("lock.front_1.open", None, "it has lock, unlock"),
        ("alarm_control_panel.home.disarm", None, "none: show its state"),
        ("climate.hall.hvac_mode", None, "off, heat"),
        ("climate.hall.hvac_mode.boost", None, "off, heat"),
        ("cover.window_blind.position", None, "needs a value"),
        ("cover.window_blind.position", "nan", "needs a value"),
        ("cover.window_blind.position", 10**400, "needs a value"),
        ("cover.window_blind.position", {"entity_id": "lock.front_1"}, "needs a value"),
        ("cover.window_blind.position.500", None, "from 0.0 to 100.0"),
        ("cover.window_blind.open.now", None, "takes nothing after it"),
    ],
)
async def test_any_other_name_runs_nothing_and_says_what_would(hass, home, name, value, why):
    with pytest.raises(NoControl, match=why):
        controls.step(hass, name, value)


def test_the_table_names_home_assistants_own_services_fields_and_features():
    """Each service, field and feature bit is one Home Assistant has, so an update that renames one fails here."""
    folder = Path(next(iter(components.__path__)))
    for domain, by_name in controls.PLAIN.items():
        listed = load_yaml(str(folder / domain / "services.yaml"))
        for name, plain in by_name.items():
            assert plain.service in listed, f"{domain}.{name}"
    for domain in controls.PLAIN:
        listed = load_yaml(str(folder / domain / "services.yaml"))
        for name, r in controls._ranges(domain).items():
            service = listed[r.service.split(".")[1]]["fields"]
            flat = {**service, **{k: v for f in service.values() if "fields" in f for k, v in f["fields"].items()}}
            assert name in flat, f"{domain}.{name}"
        for name, row in controls._choices(domain).items():
            assert name in listed[row.service.split(".")[1]]["fields"], f"{domain}.{name}"


@pytest.mark.parametrize(
    ("domain", "enum", "names"),
    [
        ("fan", "FanEntityFeature", {"on": "TURN_ON", "off": "TURN_OFF"}),
        ("climate", "ClimateEntityFeature", {"on": "TURN_ON", "off": "TURN_OFF"}),
        (
            "cover",
            "CoverEntityFeature",
            {
                "open": "OPEN",
                "close": "CLOSE",
                "stop": "STOP",
                "tilt_open": "OPEN_TILT",
                "tilt_close": "CLOSE_TILT",
                "tilt_stop": "STOP_TILT",
            },
        ),
        (
            "media_player",
            "MediaPlayerEntityFeature",
            {
                "play": "PLAY",
                "pause": "PAUSE",
                "stop": "STOP",
                "next": "NEXT_TRACK",
                "previous": "PREVIOUS_TRACK",
                "mute": "VOLUME_MUTE",
                "on": "TURN_ON",
                "off": "TURN_OFF",
            },
        ),
        (
            "vacuum",
            "VacuumEntityFeature",
            {"start": "START", "pause": "PAUSE", "stop": "STOP", "dock": "RETURN_HOME"},
        ),
    ],
)
def test_each_control_needs_the_feature_home_assistant_names_for_it(domain, enum, names):
    features = getattr(importlib.import_module(f"homeassistant.components.{domain}"), enum)
    assert {name: controls.PLAIN[domain][name].masks for name in names} == {
        name: (int(features[feature]),) for name, feature in names.items()
    }


async def test_a_short_name_stands_for_a_long_id_in_keys_and_verbs(hass, home):
    short = short_name(LONG)
    assert controls.described(hass.states.get(LONG))["verb"] == short and len(f"{short}.current_tilt_position") <= 32
    assert controls.described(hass.states.get("light.sofa"))["verb"] == "light.sofa"
    assert controls.step(hass, f"{short}.toggle")["target"] == {"entity_id": LONG}
    assert implied(hass, [f"{short}.brightness"]) == {
        f"{short}.brightness": {"entity_id": LONG, "attribute": "brightness"}
    }
    assert named_entity(hass, "e.aaaaaa") is None


async def test_a_key_leaves_room_for_what_a_screen_shows(hass):
    """And an id that fits stays the key. A player that switches on and off keeps its readable id in its verb."""
    for entity_id, attribute in {
        "camera.k2pro_8588_chamber_camera": "entity_picture",
        "media_player.den": "media_album_name",
        "weather.forecast_home": "temperature",
    }.items():
        hass.states.async_set(entity_id, "on", {"supported_features": 384})
        told = controls.described(hass.states.get(entity_id))
        assert told["key"] == short_name(entity_id) and len(f"{told['key']}.{attribute}") <= controls.KEY_LEN
        assert told.get("verb") == (entity_id if entity_id == "media_player.den" else None)
    hass.states.async_set("camera.door", "idle")
    assert controls.described(hass.states.get("camera.door")) == {}


async def test_a_blind_out_of_reach_says_so_on_the_panel(hass, home):
    """HA-116: a screen that knows no word for it would draw `open` over a blind nobody can move."""
    names = ["cover.window_blind", "light.sofa", "cover.window_blind.current_position"]
    bindings = parse_bindings(hass, implied(hass, names))
    for word in ("unavailable", "unknown"):
        hass.states.async_set("cover.window_blind", word)
        hass.states.async_set("light.sofa", word)
        shown = async_values(hass, bindings)
        assert (shown["cover.window_blind"], shown["light.sofa"]) == (word, word)
        assert not shown["cover.window_blind.current_position"]
        counted = async_values(hass, parse_bindings(hass, implied(hass, names, set(names))))
        assert word not in counted.values(), "a key read as a number gets no word"


async def test_what_an_entity_lacks_and_offers_is_told(hass, home):
    told = {e: controls.described(hass.states.get(e)) for e in HOME}
    assert "position" in told["cover.plain"]["lacks"] and "lacks" not in told["scene.evening"]
    assert told["climate.hall"]["choices"] == {"hvac_mode": ["off", "heat"]}
    assert {e for e in told if "verb" not in told[e]} == {"alarm_control_panel.home", "sensor.t"}
    assert controls.table("cover")["position"] == "0..100, shown by .current_position"
    assert controls.table("climate")["hvac_mode.<word>"] == "a word of the entity's choices.hvac_mode"


# --- both ends: the assistant's document, the person's keep, the panel's tap --------------------------------


async def entry_of(ws, cloud, document: dict, link: str | None = None, **more) -> dict:
    if link is None:
        shown = await ok(ws, type=f"{T}/preview")
        link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"]))["link_id"]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, **more)
    return got["result"]


async def keep(ws, entry: str, name: str = "Kept") -> tuple[dict, str]:
    review = await ok(ws, type=f"{C}/review", entry_id=entry)
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name=name)
    return review["pads"][0], made["files"][0]["file"]


async def tap(hass, verb: str, **more) -> None:
    fire(hass, "up/lumilang/emit", {"doc": "s", "v": verb, **more})
    await hass.async_block_till_done()


async def test_a_kept_screen_runs_its_controls_on_a_panel_and_nothing_before(
    ws, hass, hass_ws_client, cloud, panel_entry, mqtt_mock, home, calls
):
    slider = {
        "type": "slider",
        "id": "p",
        "value": {"$": "pos"},
        "min": 0,
        "max": 100,
        "on": {"change": "cover.window_blind.position"},
    }
    document = screen(press("cover.window_blind.open"), press("scene.evening.activate", "c"), slider)
    entry = await entry_of(ws, cloud, document, state={"pos": 1})
    assert [f["id"] for f in entry["findings"]] == ["unbound"]  # the slider's own key holds only its sample (R73)
    viewer = await hass_ws_client(hass)
    await ok(viewer, type=f"{DOMAIN}/assist/preview", entry_id=entry["entry_id"], panel_id="disp-b2")
    await tap(hass, "cover.window_blind.open")
    assert not ran(calls)  # drawn and tried on a panel, not kept
    await viewer.close()
    await hass.async_block_till_done()
    pad, file = await keep(ws, entry["entry_id"])
    await tap(hass, "cover.window_blind.open")
    assert not ran(calls)  # kept, not on the panel
    assert pad["controls"] == [
        {"entity_id": "cover.window_blind", "name": "window blind", "controls": ["open", "position"]},
        {"entity_id": "scene.evening", "name": "evening", "controls": ["activate"]},
    ]
    kept = hass.data[FILES].screens[file].sidecar
    assert kept["actions"] == {}  # names, never a call the cloud wrote
    blind = {"entity_id": "cover.window_blind"}
    assert kept["claim"]["controls"] == {
        "cover.window_blind.open": blind,
        "cover.window_blind.position": blind,
        "scene.evening.activate": {"entity_id": "scene.evening"},
    }
    await panel_entry.runtime_data.async_show_file(file)
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["pos"] == 40  # the slider follows the blind
    await tap(hass, "cover.window_blind.open")
    await tap(hass, "scene.evening.activate")
    await tap(hass, "cover.window_blind.position", value=70)
    assert ran(calls) == [
        ("cover.open_cover", {"entity_id": "cover.window_blind"}),
        ("scene.turn_on", {"entity_id": "scene.evening"}),
        ("cover.set_cover_position", {"entity_id": "cover.window_blind", "position": 70}),
    ]
    calls.clear()
    await tap(hass, "light.sofa.toggle")  # a real control, not one of this screen
    assert not ran(calls)


@pytest.mark.parametrize("who", ["shown by an action", "written by hand", "kept before there were controls"])
async def test_only_a_screen_kept_with_its_controls_runs_them(ws, hass, cloud, panel_entry, home, calls, who):
    document, panel = screen(press("light.sofa.toggle")), panel_entry.runtime_data
    if who == "shown by an action":
        await panel.async_show(document)
    else:
        _, file = await keep(ws, (await entry_of(ws, cloud, document))["entry_id"])
        side = hass.data[FILES].screens[file].sidecar
        if who == "written by hand":
            del side["claim"]
        else:
            del side["claim"]["controls"]
        await panel.async_show_file(file)
    await tap(hass, "light.sofa.toggle")
    assert not ran(calls)


async def keep_again(ws, hass, entry: dict, file: str) -> None:
    name = file.removesuffix(".lumi.json")
    # A version of the kept screen, as one the assistant drew after reading it.
    hass.data[HISTORY].get(entry["entry_id"])["screen"] = {"kind": "file", "id": file, "name": name}
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    assert not review["pads"][0]["not_allowed"]
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace", name=name)


async def test_the_review_names_what_opens_and_what_the_screen_began_from(ws, hass, cloud, panel_entry, home):
    """@req HA-82"""
    hass.states.async_set(
        "cover.gate", "closed", {"device_class": "garage", "supported_features": 15, "friendly_name": "Gate"}
    )
    entry = await entry_of(ws, cloud, screen(press("cover.gate.open"), press("light.sofa.on", "c")))
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    assert review["pads"][0]["opens"] == ["Gate"] and review["began"] is None
    assert {c["entity_id"] for c in review["pads"][0]["controls"]} == {"cover.gate", "light.sofa"}


@pytest.mark.parametrize("when", ["once it is on the panel", "between the review and keeping"])
async def test_a_device_that_appears_later_is_refused_until_the_screen_is_kept_again(
    ws, hass, cloud, panel_entry, home, calls, when
):
    entry = await entry_of(ws, cloud, screen(press("switch.heater.on"), press("light.sofa.on", "c")))
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    pad = review["pads"][0]
    assert [c["entity_id"] for c in pad["controls"]] == ["light.sofa"]
    assert pad["not_allowed"] == [{"entity_id": "switch.heater", "control": "on", "problem": "unknown_entity"}]
    if when == "between the review and keeping":
        hass.states.async_set("switch.heater", "off")
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Kept")
    file, panel = made["files"][0]["file"], panel_entry.runtime_data
    await panel.async_show_file(file)
    hass.states.async_set("switch.heater", "off")
    await tap(hass, "switch.heater.on")
    assert not ran(calls)
    await panel.async_show_file(file)  # shown anew, as after a restart: what was agreed to is the same
    await tap(hass, "switch.heater.on")
    assert not ran(calls)
    await tap(hass, "light.sofa.on")
    assert ran(calls) == [("light.turn_on", {"entity_id": "light.sofa"})]
    calls.clear()
    await keep_again(ws, hass, entry, file)
    await panel.async_show_file(file)
    await tap(hass, "switch.heater.on")
    assert ran(calls) == [("switch.turn_on", {"entity_id": "switch.heater"})]


@pytest.mark.parametrize(
    ("name", "attributes"),
    [
        ("cover.plain.position.50", {"supported_features": 15, "current_position": 5, "device_class": "blind"}),
        ("cover.plain.tilt_open", {"supported_features": 3 | 16, "device_class": "blind"}),
        ("climate.hall.hvac_mode.cool", {**HOME["climate.hall"][1], "hvac_modes": ["off", "heat", "cool"]}),
        ("climate.hall.temperature.25", {**HOME["climate.hall"][1], "max_temp": 30}),
    ],
)
async def test_what_a_device_offers_only_later_is_refused(ws, hass, cloud, panel_entry, home, calls, name, attributes):
    entry = await entry_of(ws, cloud, screen(press(name)))
    pad, file = await keep(ws, entry["entry_id"])
    entity_id, control = ".".join(name.split(".")[:2]), name.split(".", 2)[2]
    assert pad["controls"] == []
    assert pad["not_allowed"] == [{"entity_id": entity_id, "control": control, "problem": "not_offered"}]
    hass.states.async_set(entity_id, hass.states.get(entity_id).state, attributes)
    assert controls.step(hass, name)  # it would work now
    await panel_entry.runtime_data.async_show_file(file)
    await tap(hass, name)
    assert not ran(calls)
    await keep_again(ws, hass, entry, file)
    await panel_entry.runtime_data.async_show_file(file)
    await tap(hass, name)
    assert len(ran(calls)) == 1


async def test_a_changed_screen_under_the_same_name_gains_no_control(ws, hass, cloud, panel_entry, home, calls):
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press("light.sofa.toggle"))))["entry_id"])
    panel, path = panel_entry.runtime_data, hass.data[FILES].folder / file
    await panel.async_show_file(file)
    more = screen(press("light.sofa.toggle"), press("light.sofa.off", "c"), press("cover.window_blind.open", "d"))
    path.write_text(json.dumps(more))
    await hass.data[FILES].async_poll()
    await hass.data[FILES].async_checked()
    await hass.async_block_till_done()
    assert hass.data[FILES].screens[file].document == more
    await panel.async_show_file(file)
    for verb in ("light.sofa.off", "cover.window_blind.open"):
        await tap(hass, verb)
    assert not ran(calls)
    await tap(hass, "light.sofa.toggle")  # what was agreed to still runs
    assert ran(calls) == [("light.toggle", {"entity_id": "light.sofa"})]


async def kept_plug(ws, hass, cloud, panel_entry):
    """A panel that shows a kept screen with a button for `switch.plug`, a device of the registry."""
    er.async_get(hass).async_get_or_create("switch", "x", "old", suggested_object_id="plug")
    hass.states.async_set("switch.plug", "off")
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press("switch.plug.on"))))["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    return panel_entry.runtime_data


async def another_plug(hass) -> None:
    """The device goes for good and another one gets its id."""
    registry = er.async_get(hass)
    registry.async_remove("switch.plug")
    hass.states.async_remove("switch.plug")  # with it the id is free
    await hass.async_block_till_done()
    new = registry.async_get_or_create("switch", "y", "new", suggested_object_id="plug")
    assert new.entity_id == "switch.plug"
    hass.states.async_set("switch.plug", "off")


async def moved(hass, old: str, new: str) -> None:
    """A rename in the registry, as an integration follows it: the old state goes, the new one comes."""
    er.async_get(hass).async_update_entity(old, new_entity_id=new)
    hass.states.async_remove(old)
    hass.states.async_set(new, "off")
    await hass.async_block_till_done()


async def test_another_device_under_the_id_of_one_agreed_to_is_refused(ws, hass, cloud, panel_entry, home, calls):
    await kept_plug(ws, hass, cloud, panel_entry)
    await tap(hass, "switch.plug.on")
    assert len(ran(calls)) == 1
    calls.clear()
    await another_plug(hass)
    await tap(hass, "switch.plug.on")
    assert not ran(calls)


async def test_a_rename_agrees_to_no_other_device(ws, hass, cloud, panel_entry, home, calls):
    panel = await kept_plug(ws, hass, cloud, panel_entry)

    def verb() -> str:
        return panel.screen["document"]["root"]["children"][0]["on"]["tap"]

    await moved(hass, "switch.plug", "switch.other")  # the same device: it goes on
    await tap(hass, verb())
    assert ran(calls) == [("switch.turn_on", {"entity_id": "switch.other"})]
    calls.clear()
    await moved(hass, "switch.other", "switch.plug")
    await another_plug(hass)
    await moved(hass, "switch.plug", "switch.other")  # another one: under neither id
    assert controls.find(hass, verb()).state.entity_id == "switch.other"
    await tap(hass, verb())
    assert not ran(calls)
    await panel.async_replace_entity("switch.other", "light.lamp", picked=True)  # the person's own pick is
    await tap(hass, verb())
    assert ran(calls) == [("light.turn_on", {"entity_id": "light.lamp"})]


async def test_a_device_picked_in_the_repair_may_do_what_it_offers_then(ws, hass, cloud, panel_entry, home, calls):
    document = screen(press("light.sofa.brightness_up"), press("light.sofa.on", "c"))
    _, file = await keep(ws, (await entry_of(ws, cloud, document))["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    await panel.async_replace_entity("light.sofa", "light.lamp", picked=True)
    hass.states.async_set("light.lamp", "on", {"supported_color_modes": ["brightness"], "brightness": 9})
    await tap(hass, "light.lamp.brightness_up")  # it could not be dimmed when it was picked
    assert not ran(calls)
    await tap(hass, "light.lamp.on")
    assert len(ran(calls)) == 1


async def test_each_page_shows_its_own_controls_where_two_send_one_verb(ws, hass, cloud, panel_entry, home, calls):
    hass.states.async_set("switch.heater", "off")
    part = {"part": {"root": press("switch.heater.on")}}
    first = screen({"type": "part", "id": "light.x"}, components=part)
    second = screen(press("light.x.switch.heater.on"))
    files = {"main.lumi.json": first, "state/doc-two.json": second}
    serve_pad(cloud, {path: json.dumps(d).encode() for path, d in files.items()})
    shown = await ok(ws, type=f"{T}/preview")
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"]))["link_id"]
    review = await ok(ws, type=f"{C}/review", link_id=link)
    pad = review["pads"][0]
    assert [c["entity_id"] for c in pad["controls"]] == ["switch.heater"]
    assert [c["entity_id"] for c in pad["not_allowed"]] == ["light.x"]
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="K")
    pins = [hass.data[FILES].screens[f["file"]].sidecar["claim"]["controls"] for f in made["files"]]
    assert [list(pin) for pin in pins] == [["switch.heater.on"], []]


async def own_actions(ws, hass, cloud, steps: list | None) -> tuple[dict, str]:
    """(the entry of a screen that sends a design's own verb, that verb); the design's one tile is a light's, with
    `steps` for its tap where there are any."""
    from custom_components.lumilang.designs import DESIGNS
    from custom_components.lumilang.link import ASSISTANTS

    spec = {"pages": [{"tiles": [{"entity": "light.sofa", **({"tap": steps} if steps else {})}]}]}
    d = await hass.data[DESIGNS].async_create({"name": "Own", "board": "dlc35010r", "spec": spec})
    link = await link_for(ws, d)
    own = (await hass.data[ASSISTANTS].own_sidecar({"id": d["id"], "rev": 1}))["actions"]
    verb = next(v for v, a in own.items() if "switch.heater" in json.dumps(a) or not steps)
    return await entry_of(ws, cloud, screen({**press(verb), "text": "Next picture"}), link), verb


HEATER = {"action": "switch.toggle", "target": {"entity_id": "switch.heater"}}


async def test_what_the_designs_own_actions_do_is_listed_and_only_that_runs(ws, hass, cloud, panel_entry, home, calls):
    registry = er.async_get(hass)
    registry.async_get_or_create("switch", "x", "old", suggested_object_id="heater")
    hass.states.async_set("switch.heater", "off", {"friendly_name": "Heater"})
    area = {"action": "light.turn_off", "target": {"area_id": "hall"}}
    entry, verb = await own_actions(ws, hass, cloud, [HEATER, {"if": [], "then": [area]}])
    pad, file = await keep(ws, entry["entry_id"])
    assert pad["controls"] == [{"entity_id": "switch.heater", "name": "Heater", "controls": ["toggle"]}]
    assert [c["action"] for c in pad["calls"]] == ["light.turn_off"] and "hall" in pad["calls"][0]["aim"]
    side = hass.data[FILES].screens[file].sidecar
    assert set(side["actions"]) == set(side["claim"]["runs"]) == {verb}  # of the design's, only what it can send
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    await tap(hass, verb)
    assert ran(calls)[0] == ("switch.toggle", {"entity_id": ["switch.heater"]})
    calls.clear()
    stored = json.loads(json.dumps(panel.screen))
    await panel._async_show_stored({**stored, "file": "gone.lumi.json", "runs": {}}, None, False, True)
    await tap(hass, verb)  # one nobody was shown
    assert not ran(calls) and verb not in panel._actions
    await panel._async_show_stored({**stored, "file": "gone.lumi.json"}, None, False, True)
    await tap(hass, verb)
    assert ran(calls)
    calls.clear()
    registry.async_remove("switch.heater")
    hass.states.async_remove("switch.heater")
    await hass.async_block_till_done()
    registry.async_get_or_create("switch", "y", "new", suggested_object_id="heater")
    hass.states.async_set("switch.heater", "off")
    await tap(hass, verb)  # another device under its id
    assert not ran(calls)


@pytest.mark.parametrize("gone", ["device", "action"])
async def test_a_designs_own_action_with_a_part_missing_is_not_allowed(ws, hass, cloud, panel_entry, home, calls, gone):
    hass.states.async_set("switch.heater", "off")
    entry, verb = await own_actions(ws, hass, cloud, [HEATER])
    if gone == "device":
        hass.states.async_remove("switch.heater")
        said = {"entity_id": "switch.heater", "control": "switch.toggle", "problem": "unknown_entity"}
    else:
        hass.services.async_remove("switch", "toggle")
        said = {"entity_id": "switch.toggle", "control": "", "problem": "not_offered"}
    pad, file = await keep(ws, entry["entry_id"])
    assert pad["controls"] == [] and pad["calls"] == [] and said in pad["not_allowed"]
    assert hass.data[FILES].screens[file].sidecar["actions"] == {}
    hass.states.async_set("switch.heater", "off")
    hass.services.async_register("switch", "toggle", lambda call: None)
    await panel_entry.runtime_data.async_show_file(file)
    await tap(hass, verb)
    assert not ran(calls)


@pytest.mark.parametrize(
    "aim",
    [
        {"target": {"entity_id": "{{ value or 'switch.heater' }}"}},
        {"target": {"entity_id": "{{ states('switch.heater') }}"}},
        {"target": {"entity_id": "switch.heater", "area_id": ["{{ value }}"]}},
        {"target": "{{ {'entity_id': 'switch.heater'} }}"},
        {"data": "{{ {'entity_id': 'switch.heater'} }}"},
        {"data": {"entity_id": "{% if value %}switch.heater{% endif %}"}},
    ],
)
async def test_an_own_action_whose_device_is_worked_out_at_the_tap_is_not_allowed(
    ws, hass, cloud, panel_entry, home, calls, aim
):
    hass.states.async_set("switch.heater", "off")
    entry, verb = await own_actions(ws, hass, cloud, [{"action": "switch.turn_on", **aim}])
    pad, file = await keep(ws, entry["entry_id"])
    assert pad["controls"] == pad["calls"] == []
    (row,) = pad["not_allowed"]
    assert (row["entity_id"], row["problem"]) == ("switch.turn_on", "composed")
    assert "{" in row["control"] and "switch.heater" in row["control"]  # as it is written
    await panel_entry.runtime_data.async_show_file(file)
    await tap(hass, verb, value="switch.heater")
    assert not ran(calls)


@pytest.mark.parametrize(
    ("action", "given"),
    [
        ("scene.apply", {"entities": {"light.sofa": "on", "{{ value }}": "on"}}),
        ("media_player.join", {"entity_id": "light.sofa", "group_members": ["{{ value }}"]}),
        ("media_player.join", {"entity_id": "light.sofa", "group_members": "{{ value }}"}),
        ("group.set", {"object_id": "x", "add_entities": "{{ value }}"}),
        ("script.any", {"list": [{"who": "{{ value }}"}]}),
        ("script.any", {"{{ value }}": 1}),
    ],
)
async def test_a_template_that_can_name_a_device_in_any_field_is_not_allowed(hass, home, action, given):
    hass.services.async_register(*action.split("."), lambda call: None)
    agreed, does, absent = controls.judged_actions(hass, {"v": [{"action": action, "data": given}]})
    assert (agreed, does) == ({}, []) and [row["problem"] for row in absent] == ["composed"]


@pytest.mark.parametrize("given", [{"entities": {"light.gone": "on"}}, {"group_members": ["light.gone"]}])
async def test_a_missing_device_in_any_field_that_takes_some_is_not_allowed(hass, home, given):
    hass.services.async_register("a", "b", lambda call: None)
    agreed, _, absent = controls.judged_actions(hass, {"v": [{"action": "a.b", "data": given}]})
    assert agreed == {} and [(r["entity_id"], r["problem"]) for r in absent] == [("light.gone", "unknown_entity")]


async def test_a_steps_own_device_wins_over_its_targets(ws, hass, cloud, panel_entry, home, calls):
    hass.states.async_set("switch.heater", "off")
    twice = {"action": "switch.turn_on", "entity_id": "switch.heater", "target": {"entity_id": "light.sofa"}}
    entry, verb = await own_actions(ws, hass, cloud, [twice])
    pad, file = await keep(ws, entry["entry_id"])
    assert [c["entity_id"] for c in pad["controls"]] == ["switch.heater"]
    await panel_entry.runtime_data.async_show_file(file)
    await tap(hass, verb)
    assert ran(calls) == [("switch.turn_on", {"entity_id": ["switch.heater"]})]


async def test_every_part_of_a_step_home_assistant_joins_is_read(hass, home):
    step = {"action": "a.b", "entity_id": "light.sofa", "target": "{{ {'area_id': value} }}"}
    (act,) = controls.acts(hass, [step])
    assert act.open and "area_id" in act.aim and "light.sofa" in act.aim
    step = {"action": "a.b", "data": {"x": 1, "y": 1}, "data_template": {"y": 2}}
    assert json.loads(controls.acts(hass, [step])[0].aim) == {"x": 1, "y": 2}
    assert controls.acts(hass, [{**step, "data_template": "{{ value }}"}])[0].open
    event = {"event": "bell", "event_data": {"x": 1}, "event_data_template": {"who": "{{ value }}"}}
    assert json.loads(controls.acts(hass, [event])[0].aim) == {"x": 1, "who": "{{ value }}"}
    device = {"device_id": "abc", "domain": "light", "type": "turn_on", "brightness_pct": 5}
    assert json.loads(controls.acts(hass, [device])[0].aim) == {"device_id": "abc", "brightness_pct": 5}


async def test_the_rest_of_a_call_is_listed_as_home_assistant_joins_it(hass, home):
    data = {"area_id": "attic", "brightness": "{{ value }}", "code": "1234", "pin": "{{ value }}", "more": {"pin": 5}}
    step = {"action": "light.turn_on", "target": {"entity_id": "light.sofa", "area_id": "hall"}, "data": data}
    (act,) = controls.acts(hass, [step])
    assert act.entities == ["light.sofa"] and not act.open
    assert json.loads(act.aim) == {**data, "area_id": "hall", "code": "•••", "more": {"pin": "•••"}}


async def test_a_room_beside_a_device_is_listed_too(hass, home):
    for part in ("target", "data"):
        step = {"action": "light.turn_off", part: {"entity_id": "light.sofa", "area_id": "hall"}}
        assert controls.acts(hass, [step]) == [("light.turn_off", ["light.sofa"], '{"area_id": "hall"}', False)]


async def test_an_action_missing_for_a_device_or_among_two_is_not_allowed(hass, home, calls):
    for service in ("nothing.here", "light.{{ 'turn_on' if value else 'glow' }}"):
        step = {"action": service, "target": {"device_id": "abc"}}
        assert controls.judged_actions(hass, {"v": [step]})[2][0]["problem"] == "not_offered"


async def test_a_device_only_an_own_action_names_is_followed(ws, hass, cloud, panel_entry, home, calls):
    er.async_get(hass).async_get_or_create("switch", "x", "old", suggested_object_id="heater")
    hass.states.async_set("switch.heater", "off")
    entry, verb = await own_actions(ws, hass, cloud, [HEATER])
    _, file = await keep(ws, entry["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    await moved(hass, "switch.heater", "switch.moved")
    await tap(hass, verb)
    assert ran(calls) == [("switch.toggle", {"entity_id": ["switch.moved"]})]
    er.async_get(hass).async_remove("switch.moved")
    hass.states.async_remove("switch.moved")
    await hass.async_block_till_done()
    assert [i for i in ir.async_get(hass).issues if "switch.moved" in i[1]]


async def test_a_switch_tiles_own_action_is_listed_in_words(ws, hass, cloud, home, calls):
    entry, _ = await own_actions(ws, hass, cloud, None)
    pad, _ = await keep(ws, entry["entry_id"])
    assert [(c["entity_id"], c["controls"]) for c in pad["controls"]] == [("light.sofa", ["turn_on / turn_off"])]
    assert pad["calls"] == pad["not_allowed"] == []


async def test_a_name_put_together_from_a_value_is_listed_as_not_allowed(ws, hass, cloud, home):
    part = {"part": {"params": ["room"], "root": press("light.{room}.on")}}
    document = screen({"type": "part", "id": "p", "room": "sofa"}, components=part)
    pad, _ = await keep(ws, (await entry_of(ws, cloud, document))["entry_id"])
    assert pad["not_allowed"] == [{"entity_id": "light.{room}", "control": "on", "problem": "composed"}]
    odd = controls.composed(screen(press("{pre}on")), [])
    assert odd == [{"entity_id": "{pre}on", "control": "", "problem": "composed"}]
    assert controls.composed(document, ["light.kitchen.on"]) == []  # the design's own action answers it


def test_every_step_that_does_something_is_listed(hass, home):
    steps = [
        {"delay": 1},
        {"condition": "state", "entity_id": "light.lamp", "state": "on"},
        {"choose": [{"conditions": [], "sequence": [{"service": "light.turn_on", "entity_id": "light.sofa"}]}]},
        {"if": [], "then": [{"scene": "scene.evening"}], "else": [{"event": "bell"}]},
        {"repeat": {"count": 2, "sequence": [{"action": "notify.all", "data": {"message": "song.mp3"}}]}},
        {"parallel": [{"device_id": "abc", "domain": "switch", "type": "turn_on"}]},
        {"action": "light.turn_off", "target": {"entity_id": "all"}},
        {"action": "light.turn_off", "enabled": False},
        {"action": "light.{{ 'turn_on' if (value | int(0 if x else 1)) else 'turn_off' }}"},
        {"action": "cover.{{ 'stop_cover' if (a or (b)) else ('open_cover' if (x) else 'close_cover') }}"},
        {"action": "light.{{ 'turn_on' if x else y if z else 'turn_off' }}"},
    ]
    assert [(a.service, a.entities, a.aim) for a in controls.acts(hass, steps)] == [
        ("light.turn_on", ["light.sofa"], ""),
        ("scene.turn_on", ["scene.evening"], ""),
        ("event bell", [], ""),
        ("notify.all", [], '{"message": "song.mp3"}'),
        ("device switch.turn_on", [], '{"device_id": "abc"}'),
        ("light.turn_off", [], '{"entity_id": "all"}'),
        ("light.turn_on / turn_off", [], ""),
        ("cover.stop_cover / open_cover / close_cover", [], ""),
        ("light.{{ 'turn_on' if x else y if z else 'turn_off' }}", [], ""),
    ]


async def test_the_panels_stored_copy_allows_what_was_agreed_to_and_no_more(ws, hass, cloud, panel_entry, home, calls):
    document = screen(press("light.sofa.toggle"), press("switch.heater.on", "c"))
    _, file = await keep(ws, (await entry_of(ws, cloud, document))["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    stored = json.loads(json.dumps({k: panel.screen[k] for k in panel.screen}))
    del hass.data[FILES].screens[file]  # gone, or it no longer loads
    hass.states.async_set("switch.heater", "off")
    await panel._async_show_stored(stored, None, False, True)
    await tap(hass, "switch.heater.on")
    assert not ran(calls)
    await tap(hass, "light.sofa.toggle")
    assert len(ran(calls)) == 1
    await panel._async_show_stored({**stored, "controls": True}, None, False, True)  # says not which
    await tap(hass, "light.sofa.toggle")
    assert len(ran(calls)) == 1


async def test_what_the_entity_can_do_is_read_at_the_tap(ws, hass, cloud, panel_entry, home, calls):
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press("cover.window_blind.open"))))["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    hass.states.async_set("cover.window_blind", "open", {"supported_features": 2, "device_class": "blind"})
    await tap(hass, "cover.window_blind.open")
    assert not ran(calls)


@pytest.mark.parametrize(
    "name", ["cover.garage_1.open", "cover.skylight.position.50", "cover.everything.open", "lock.front_1.unlock"]
)
async def test_what_opens_the_home_asks_on_the_panel_at_every_use(
    ws, hass, cloud, panel_entry, home, calls, monkeypatch, name
):
    """HA-103's question, for a kept screen's control too: without a yes nothing moves, and each use asks again."""
    asked, answers = [], [False, True, False]

    async def put(_self, words) -> bool:
        asked.append(words.name)
        return answers[len(asked) - 1]

    monkeypatch.setattr(asking.Asks, "_async_put", put)
    monkeypatch.setattr(asking, "SETTLE", 0.0)
    shown = await ok(ws, type=f"{T}/preview", consent=SAFE)
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"], consent=SAFE))["link_id"]
    entry = await entry_of(ws, cloud, screen(press(name)), link)
    assert not [f for f in entry["findings"] if f["id"] == "dead_control"]
    _, file = await keep(ws, entry["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    for ran_so_far in (0, 1, 1):
        await tap(hass, name)
        assert len(ran(calls)) == ran_so_far
    assert len(asked) == 3


async def test_a_row_and_a_component_take_their_verb_from_the_document(ws, hass, cloud, panel_entry, home, calls):
    own = {"params": ["verb"], "root": press({"emit": {"param": "verb"}})}
    fixed = {"params": [], "root": press("light.sofa.off")}
    rows = {"type": "repeat", "count": 1, "binding": {"it": {"$": "rows"}}, "children": [press({"emit": "{it}"}, "r")]}
    document = screen(
        {"type": "own", "id": "a", "verb": "light.sofa.toggle"},
        {"type": "fixed", "id": "f"},
        rows,
        components={"own": own, "fixed": fixed},
    )
    entry = await entry_of(ws, cloud, document, state={"rows": ["scene.evening.activate"]})
    assert [f["id"] for f in entry["findings"]] == ["unbound"]  # the rows are fixed data the cloud sent (R73)
    _, file = await keep(ws, entry["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    for verb in ("light.sofa.toggle", "f.light.sofa.off", "scene.evening.activate", "light.sofa.on"):
        await tap(hass, verb)
    assert [s for s, _ in ran(calls)] == ["light.toggle", "light.turn_off", "scene.turn_on"]


async def test_a_verb_read_from_a_row_runs_when_the_document_holds_it(ws, hass, cloud, panel_entry, home, calls):
    rows = {"type": "repeat", "count": 1, "binding": {"it": {"$": "rows"}}, "children": [press({"emit": "{it}"}, "r")]}
    entry = await entry_of(ws, cloud, screen(rows), state={"rows": ["scene.evening.activate"]})
    _, file = await keep(ws, entry["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    for verb in ("scene.evening.activate", "light.sofa.on"):
        await tap(hass, verb)
    assert [s for s, _ in ran(calls)] == ["scene.turn_on"]


async def test_dead_buttons_reach_the_assistant_with_what_would_work(ws, hass, cloud, home):
    document = screen(
        press("blinds.up", "a"),
        press("light.sofa.explode", "b"),
        press("light.hidden_one.toggle", "c"),
        press("cover.window_blind.position", "d"),
        press("cover.garage_1.open", "e"),
        press("light.sofa.toggle", "f"),
    )
    hass.states.async_set("light.hidden_one", "on")
    shown = await ok(ws, type=f"{T}/preview", consent={"exclude": ["light.hidden_one"]})
    link = await ok(
        ws, type=f"{T}/create", kind="trial", accepted=shown["sha"], consent={"exclude": ["light.hidden_one"]}
    )
    entry = await entry_of(ws, cloud, document, link["link_id"])
    dead = {f["path"]: f["message"] for f in entry["findings"] if f["id"] == "dead_control"}
    assert list(dead) == [f"/root/children/{n}/on/tap" for n in range(5)]
    said = list(dead.values())
    assert "cover.window.open" in said[0] and "it has on, off, toggle" in said[1]
    assert "no such entity" in said[2] and "no such entity" in said[4]  # not shared answers as not there
    assert "position.50" in said[3]
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])  # and the person, before keeping
    assert sum(f["id"] == "dead_control" for f in review["pads"][0]["findings"]) == 3  # theirs: lamp and garage


async def test_the_designs_own_tiles_are_no_dead_buttons_and_still_act_when_kept(ws, hass, cloud, panel_entry, calls):
    link = await link_for(ws, d := await design(hass))
    history = await ok(ws, type=f"{DOMAIN}/assist/list")
    start = await ok(ws, type=f"{DOMAIN}/assist/get", entry_id=history["entries"][0]["id"])
    entry = await entry_of(ws, cloud, start["document"], link)
    assert not [f for f in entry["findings"] if f["id"] == "dead_control"], d
    _, file = await keep(ws, entry["entry_id"])
    assert hass.data[FILES].screens[file].sidecar["actions"]


async def test_an_entity_that_goes_is_named_and_replaced_in_the_controls(ws, hass, cloud, panel_entry, home, calls):
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press("light.sofa.toggle"))))["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    hass.states.async_remove("light.sofa")
    await hass.async_block_till_done()
    assert [i for i in ir.async_get(hass).issues if "light.sofa" in i[1]]
    await panel.async_replace_entity("light.sofa", "light.lamp", picked=True)
    await tap(hass, "light.lamp.toggle")
    assert ran(calls) == [("light.toggle", {"entity_id": "light.lamp"})]


async def test_a_device_that_is_unavailable_is_no_dead_control_and_calls_nothing(hass, home):
    """It is a state that passes, so the assistant hears of no fault; meanwhile a press neither asks nor calls."""
    for entity_id, attributes in {"cover.window_blind": {"device_class": "blind"}, "lock.front_1": {}}.items():
        hass.states.async_set(entity_id, "unavailable", {**attributes, "supported_features": 15})
    names = ["cover.window_blind.open", "lock.front_1.unlock"]
    assert not controls.dead(hass, screen(*(press(n, f"b{i}") for i, n in enumerate(names))), {})
    for name in names:
        with pytest.raises(NoControl, match="unavailable now"):
            controls.step(hass, name)


async def test_the_names_of_a_players_sources_go_only_with_names(hass, home):
    """A source is called what somebody called it ("Somebody's console"): no list and no answer to a guess tells it."""
    state = {"supported_features": 2048 | 1, "source_list": ["Tuner", "Somebodys console"], "source": None}
    hass.states.async_set("media_player.den", "on", state)
    document = screen(press("media_player.den.source.tuner"), press("media_player.den.source.nope", "c"))
    for shared in (False, True):
        consent = catalog.normalise({"names": shared}, {"media_player": 1})
        answer = json.dumps(await catalog.build(hass, consent)).lower()
        found = await catalog.findings(hass, consent, document, handled={})
        assert ("console" in answer, "console" in json.dumps(found).lower()) == (shared, shared)
        assert len(found) == (1 if shared else 2)


async def test_the_assistant_learns_the_panels_as_far_as_the_person_shares(hass, ws, panel_entry):
    devices = dr.async_get(hass)
    device = devices.async_get(panel_entry.runtime_data.device_id)
    devices.async_update_device(device.id, name_by_user="Wall", area_id=ar.async_get(hass).async_create("Hall").id)
    glass = panel_entry.runtime_data.display

    async def told(**consent) -> list[dict]:
        return (await ok(ws, type=f"{T}/preview", consent=consent))["catalog"]["panels"]

    size = {"board": f"{glass.w}x{glass.h}", "dpi": glass.dpi, "shape": glass.shape}
    assert await told() == [size]
    assert await told(names=True) == [{**size, "name": "Wall"}]
    assert await told(areas=True) == [{**size, "area": "Hall"}]


async def test_an_action_home_assistant_lacks_is_a_finding_at_any_depth(hass, home, calls):
    steps = [{"if": [], "then": [{"action": "light.nonsense"}]}, {"action": "light.toggle"}, {"action": "{{ x }}"}]
    found = await catalog.findings(hass, catalog.normalise({}, {"light": 1}), screen(), {"go": steps})
    assert [f["message"] for f in found] == ["go: there is no action light.nonsense"]


async def test_a_service_that_is_not_shared_answers_as_one_that_is_not_there(hass, home, calls):
    """An assistant names services it guesses: the answer is no way to learn a script's or a phone's name."""
    for service in ("script.secret_door", "notify.phone_of_somebody"):
        hass.services.async_register(*service.split("."), lambda call: None)
    hass.states.async_set("script.secret_door", "off")
    consent = catalog.normalise({"exclude": ["script.secret_door"]}, {"light": 1, "script": 1})
    guesses = ["script.secret_door", "script.nope", "notify.phone_of_somebody", "notify.nope"]
    actions = {f"a{n}": [{"action": g}] for n, g in enumerate(guesses)}
    actions |= {f"c{n}": {"call": g} for n, g in enumerate(guesses)}
    actions |= {"ok": [{"action": "script.bell"}, {"action": "script.turn_on"}, {"action": "homeassistant.toggle"}]}
    for service in ("script.bell", "homeassistant.toggle"):
        hass.services.async_register(*service.split("."), lambda call: None)
    found = await catalog.findings(hass, consent, screen(), actions)
    want = [f"{kind}{n}: there is no action {g}" for kind in "ac" for n, g in enumerate(guesses)]
    assert [f["message"] for f in found] == want
    own = {"tile": [{"action": "notify.phone_of_somebody"}]}  # the design's own, which it was sent
    assert not await catalog.findings(hass, consent, screen(), own, handled=own)


async def test_the_review_names_every_device_a_screen_operates(ws, hass, cloud, home):
    """However many come before it: what a person agrees to is never cut short."""
    every = [*(f"light.a{n:02}" for n in range(70)), "switch.last"]
    for entity_id in every:
        hass.states.async_set(entity_id, "on")
    entry = await entry_of(ws, cloud, screen(*(press(f"{e}.on", f"b{n}") for n, e in enumerate(every))))
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    assert [c["entity_id"] for c in review["pads"][0]["controls"]] == every


async def test_a_short_name_is_reviewed_as_the_entity_it_stands_for(ws, hass, cloud, home):
    garage = "cover.the_garage_door_at_the_back_of_the_house"
    hass.states.async_set(garage, "closed", {"supported_features": 3, "device_class": "garage"})
    document = screen(press(f"{short_name(garage)}.open"), press(f"{short_name(LONG)}.toggle", "c"))
    review = await ok(ws, type=f"{C}/review", entry_id=(await entry_of(ws, cloud, document))["entry_id"])
    pad = review["pads"][0]
    assert pad["introduced"] == [{"entity_id": garage, "problem": "safety"}, {"entity_id": LONG, "problem": None}]
    assert [f["message"] for f in pad["findings"]] == [f"{garage}: a safety entity"]


async def test_a_key_that_names_an_entity_shows_that_one(ws, hass, cloud, home):
    slider = {"type": "slider", "id": "p", "value": {"$": "light.sofa.brightness"}, "min": 0, "max": 255}
    document = screen({**slider, "on": {"change": "cover.window_blind.position"}})
    _, file = await keep(ws, (await entry_of(ws, cloud, document))["entry_id"])
    assert hass.data[FILES].screens[file].sidecar["bindings"]["light.sofa.brightness"]["entity_id"] == "light.sofa"


NEW = "light.another_long_name_for_the_same_table"


@pytest.mark.parametrize(("how", "new"), [("renamed", NEW), ("repaired", NEW), ("repaired", "light.sofa")])
@pytest.mark.parametrize("by", [short_name(LONG), LONG])
async def test_a_renamed_or_replaced_entity_keeps_its_buttons_and_values(
    ws, hass, cloud, panel_entry, mqtt_mock, home, calls, how, new, by
):
    was = hass.states.get(LONG)
    hass.states.async_remove(LONG)
    entry = er.async_get(hass).async_get_or_create("light", "x", "1", suggested_object_id=LONG.partition(".")[2])
    assert entry.entity_id == LONG
    hass.states.async_set(LONG, was.state, was.attributes)
    label = {"type": "label", "id": "l", "text": f"{{{short_name(LONG)}.brightness}}"}
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press(f"{by}.toggle"), label)))["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    now = ("on", {"brightness": 9, "supported_color_modes": ["brightness"]})
    if how == "renamed":  # as Home Assistant does it: the registry first, the new state after it
        er.async_get(hass).async_update_entity(LONG, new_entity_id=new)
        hass.states.async_remove(LONG)
        hass.states.async_set(new, *now)
    else:
        hass.states.async_set(new, *now)
        er.async_get(hass).async_remove(LONG)
        hass.states.async_remove(LONG)
        await hass.async_block_till_done()
        assert [i for i in ir.async_get(hass).issues if LONG in i[1]]
        repair = EntityMissingFlow(panel_entry.entry_id, LONG)
        repair.hass = hass
        await repair.async_step_replace({"entity_id": new})
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["children"]
    verb, key = sent[0]["on"]["tap"], sent[1]["text"].strip("{}")
    assert len(verb) <= controls.VERB_LEN and len(key) <= controls.KEY_LEN
    assert panel._bindings.values[key] == 9
    await tap(hass, verb)
    assert ran(calls) == [("light.toggle", {"entity_id": new})]


async def test_a_button_alone_names_its_entity_once_that_is_gone(ws, hass, cloud, panel_entry, home, calls):
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press(f"{short_name(LONG)}.toggle"))))["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    hass.states.async_remove(LONG)
    await hass.async_block_till_done()
    assert [i for i in ir.async_get(hass).issues if LONG in i[1]]


async def test_a_short_name_does_not_leave_with_a_shared_screen(hass, home):
    """It is made from the entity's id, so a published screen would let somebody check a guess."""
    short = short_name(LONG)
    document = screen(press(f"{short}.toggle"), {"type": "slider", "id": "s", "value": {"$": f"{short}.brightness"}})
    ports = store_publish.propose(hass, document, {})
    assert [(p["from"], p["key"], p["domain"]) for p in ports] == [(f"{short}.brightness", "brightness", "light")]
    shared, _, _, leaks = store_publish.parametrize(hass, document, {}, ports)
    assert shared["root"]["children"][1]["value"] == {"$": "brightness"}
    assert [(x["path"], x["why"]) for x in leaks] == [("main.lumi.json#/root/children/0/on/tap", "entity_id")]


async def test_one_odd_entity_does_not_take_the_catalogue_down(hass, home):
    hass.states.async_set("select.odd", "a", {"options": 5, "supported_features": "all"})
    answer = await catalog.build(hass, catalog.normalise({}, {"select": 1}))
    assert {e["entity_id"] for e in answer["entities"]} == {"select.scene", "select.odd"}


async def test_a_kept_screen_is_listed_and_put_on_a_panel_in_one_step(
    ws, hass, cloud, panel_entry, hass_ws_client, hass_read_only_access_token, home, calls
):
    _, file = await keep(ws, (await entry_of(ws, cloud, screen(press("light.sofa.toggle"))))["entry_id"])
    assert await ok(ws, type=f"{DOMAIN}/screens/list") == {
        "screens": [{"file": file, "origin": "assistant", "board": "dlc35010r"}]
    }
    shown = await ok(ws, type=f"{DOMAIN}/screens/assign", file=file, panel_ids=["disp-b2"])
    assert shown["panels"][0]["file"] == file and shown["reports"] == {"disp-b2": None}
    await tap(hass, "light.sofa.toggle")
    assert ran(calls) == [("light.toggle", {"entity_id": "light.sofa"})]
    gone = await call(ws, type=f"{DOMAIN}/screens/assign", file="nope.lumi.json", panel_ids=["disp-b2"])
    assert gone["error"]["translation_key"] == "no_screen"
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    for op, ask in (("list", {}), ("assign", {"file": file, "panel_ids": []})):
        assert (await call(guest, type=f"{DOMAIN}/screens/{op}", **ask))["error"]["code"] == "unauthorized"


async def test_a_value_linked_to_no_device_is_a_finding_the_assistant_hears(hass, home):
    """R73: the assistant is told which values on its screen name no device of this home (it would show only a
    sample); an entity id, a key the panel writes itself and the page key are not."""
    hass.states.async_set("light.lamp", "on")
    document = {
        "lumilang": 1,
        "id": "u",
        "root": {
            "type": "col",
            "children": [
                {"type": "label", "text": "{kitchen_state} {light.lamp} {page}"},
                {"type": "button", "id": "v", "text": "{view}", "on": {"tap": {"set": {"view": 1}}}},
            ],
        },
    }
    found = await catalog.findings(hass, catalog.normalise({}, {"light": 1}), document, handled={})
    assert [(f["id"], f["message"].split(":")[0]) for f in found] == [("unbound", "kitchen_state")]

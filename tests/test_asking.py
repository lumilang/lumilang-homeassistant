"""What opens the home asks on the panel first, in Home Assistant's own words, at every use.  @req HA-103"""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging
from pathlib import Path

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import parse_yaml
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang import asking, at_home
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_ASK,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    EVENT_EMIT,
    TRANSPORT_HA,
    WS_CONNECT,
    WS_PUBLISH,
)
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.display import BOARDS, Display
from custom_components.lumilang.files import FILES
from custom_components.lumilang.link import ASSISTANTS
from custom_components.lumilang.lumilang import LumiLangError

from .conftest import ANNOUNCE, fire, published
from .fake_store import ITEM, OLD_VERSION
from .test_claim import C, link_for, serve_pad
from .test_relay import cloud, ok, until, ws  # noqa: F401 - the fixtures
from .test_studio import SCREEN, send, serve, yes
from .test_virtual import ID, issued

DOC = "dn/lumilang/doc"
EMIT = "up/lumilang/emit"
UNLOCK = [{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """The two short waits around an answer; the tests that are about them set them."""
    monkeypatch.setattr(asking, "ARMED_AFTER", 0.0)
    monkeypatch.setattr(asking, "SETTLE", 0.0)


@pytest.fixture(autouse=True)
def home(hass):
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    hass.states.async_set("cover.garage", "closed", {"friendly_name": "Garage", "device_class": "garage"})
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})


def button(*verbs: str, ident: str = "scr") -> dict:
    """A document with a key for each verb."""
    made = [{"type": "button", "id": f"b{n}", "text": "x", "on": {"tap": v}} for n, v in enumerate(verbs or ("go",))]
    return {"lumilang": 1, "id": ident, "root": {"type": "col", "children": made}}


async def show(entry, steps: list | dict, document: dict | None = None):
    """A screen of the home on the panel; `steps` are one verb's (`go`), or a map of verbs."""
    panel = entry.runtime_data
    steps = steps if isinstance(steps, dict) else {"go": steps}
    await panel.async_show(document or button(*steps), {}, {}, steps)
    return panel


def tap(hass, verb: str = "go", ident: str = "scr", panel: str = "disp-b2") -> None:
    fire(hass, EMIT, {"doc": ident, "v": verb}, panel=panel)


async def asked(panel) -> None:
    await until(lambda: panel.asks.up)
    await asyncio.sleep(0)


async def over(panel) -> None:
    await until(lambda: not panel.asks.up and not panel.asks._turn.locked())
    await asyncio.sleep(0.02)


def question(mqtt_mock, panel: str = "disp-b2") -> dict:
    """The last document the panel got: the question, sent so that the broker does not keep it."""
    text, retained = published(mqtt_mock, DOC, panel)[-1]
    doc = json.loads(text)
    assert doc["id"] == asking.DOC_ID and not retained
    return doc


def keys(doc: dict) -> dict[str, dict]:
    """The question's keys by what they answer."""
    found = {}

    def walk(node: dict) -> None:
        if node["type"] == "button":
            found[node["id"]] = node
        for child in node.get("children", []):
            walk(child)

    walk(doc["root"])
    return found


def texts(node: dict) -> list[str]:
    own = [node["text"]] if "text" in node else []
    return own + [t for child in node.get("children", []) for t in texts(child)]


def press(hass, mqtt_mock, answer: str, panel: str = "disp-b2") -> None:
    verb = keys(question(mqtt_mock, panel))[answer]["on"]["tap"]["emit"]
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": verb, "from": answer}, panel=panel)


async def asks_then_runs(hass, mqtt_mock, panel, calls: list, verb: str = "go", ident: str = "scr") -> dict:
    """The tap runs nothing until the question's own key is pressed; the question."""
    before = len(calls)
    tap(hass, verb, ident)
    await asked(panel)
    shown = question(mqtt_mock)
    assert len(calls) == before
    press(hass, mqtt_mock, "yes")
    await over(panel)
    assert len(calls) == before + 1
    return shown


# --- a tap acts, and only a tap -------------------------------------------------------------------------------------


async def test_a_tap_on_a_fresh_installation_acts_at_once(hass, mqtt_mock, panel_entry):
    """@accept 1: nothing was allowed, listed or set, and the light turns on."""
    calls = async_mock_service(hass, "light", "turn_on")
    panel = await show(panel_entry, [{"action": "light.turn_on", "target": {"entity_id": "light.kitchen"}}])
    tap(hass)
    await hass.async_block_till_done()
    assert len(calls) == 1 and not panel.asks.up
    assert json.loads(published(mqtt_mock, DOC)[-1][0])["id"] == "scr"  # and no question was on the glass


async def test_showing_refreshing_and_restoring_a_screen_call_no_service(hass, mqtt_mock, panel_entry):
    """@accept 12"""
    calls = [async_mock_service(hass, d, s) for d, s in (("lock", "unlock"), ("light", "turn_on"))]
    steps = [*UNLOCK, {"action": "light.turn_on", "target": {"entity_id": "light.kitchen"}}]
    panel = await show(panel_entry, steps)
    await panel.async_restore_glass()
    await panel.async_reglass()
    fire(hass, "up/status", "offline")
    fire(hass, "up/status", "online")
    fire(hass, EMIT, {"doc": "scr", "v": "go"}, retain=True)  # an old tap the broker kept is no tap now
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [[], []] and not panel_entry.runtime_data.asks.up


# --- every kind of screen asks --------------------------------------------------------------------------------------


async def test_a_lock_a_window_and_a_garage_door_ask_at_every_use(hass, mqtt_mock, panel_entry):
    """@accept 2: a screen written by hand, each use asked again."""
    hass.states.async_set("cover.roof", "closed", {"friendly_name": "Roof window", "device_class": "window"})
    steps = {
        "lock": UNLOCK,
        "window": [{"action": "cover.open_cover", "target": {"entity_id": "cover.roof"}}],
        "garage": [{"action": "cover.toggle", "target": {"entity_id": "cover.garage"}}],
    }
    services = {"lock": ("lock", "unlock"), "window": ("cover", "open_cover"), "garage": ("cover", "toggle")}
    names = {"lock": "Front door", "window": "Roof window", "garage": "Garage"}
    panel = await show(panel_entry, steps)
    for verb, service in services.items():
        calls = async_mock_service(hass, *service)
        for _use in range(2):
            shown = await asks_then_runs(hass, mqtt_mock, panel, calls, verb)
            assert names[verb] in texts(shown["root"])


async def test_a_screen_from_the_editor_asks(hass, ws, mqtt_mock, panel_entry):
    """@accept 2: a design the editor saved, compiled by Home Assistant."""
    calls = async_mock_service(hass, "lock", "unlock")
    spec = {"pages": [{"tiles": [{"entity": "switch.fan", "tap": UNLOCK}]}]}
    design = await hass.data[DESIGNS].async_create({"name": "Hall", "board": "dlc35010r", "spec": spec})
    panel = panel_entry.runtime_data
    await panel.async_show_design(design["id"])
    await asks_then_runs(hass, mqtt_mock, panel, calls, "t0.tap", "ha_0")


async def test_a_screen_file_asks(hass, mqtt_mock, panel_entry):
    """@accept 2: a document written by hand in the screens folder, with its actions beside it."""
    calls = async_mock_service(hass, "lock", "unlock")
    folder = hass.data[FILES].folder
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hand.lumi.json").write_text(json.dumps(button()))
    (folder / "hand.lumi.yaml").write_text(json.dumps({"actions": {"go": UNLOCK}}))  # JSON is YAML
    await hass.data[FILES].async_poll()
    panel = panel_entry.runtime_data
    await panel.async_show_file("hand.lumi.json")
    await asks_then_runs(hass, mqtt_mock, panel, calls)


async def test_a_screen_from_the_store_asks(hass, store_env, mqtt_mock):
    """@accept 2: a store document as its installation writes it, with the action the person gives it beside it."""
    calls = async_mock_service(hass, "lock", "unlock")
    store_env.fake.add_version(OLD_VERSION, ITEM, button("open", ident="store"), {}, None, seq=2)
    got = await store_env.ws("designs/store_install", item=ITEM, version=OLD_VERSION, panel_id="disp-b2", name="Door")
    assert got["result"]["shown"] is True, got
    panel = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, "disp-b2").runtime_data
    tap(hass, "open", "store")
    await hass.async_block_till_done()
    assert not calls and not panel.asks.up  # the store's own document carries no action
    path = hass.data[FILES].folder / got["result"]["sidecar"]
    path.write_text(json.dumps({**parse_yaml(path.read_text()), "actions": {"open": UNLOCK}}))
    await hass.data[FILES].async_poll()
    await panel.async_show_file(got["result"]["file"])
    await asks_then_runs(hass, mqtt_mock, panel, calls, "open", "store")


async def test_a_kept_screen_asks_and_the_same_one_live_from_outside_controls_nothing(
    ws, hass, cloud, mqtt_mock, panel_entry
):
    """@accept 2 and 11: one document, its action the design's own, first shown by the studio, then kept."""
    calls = async_mock_service(hass, "lock", "unlock")
    spec = {"pages": [{"tiles": [{"entity": "switch.fan", "tap": UNLOCK}]}]}
    design = await hass.data[DESIGNS].async_create({"name": "Hall", "board": "dlc35010r", "spec": spec})
    own = (await hass.data[ASSISTANTS].pad(design["id"]))["sidecar"]
    verb = next(v for v, steps in own["actions"].items() if "lock.unlock" in json.dumps(steps))
    document = button(verb, ident="ai")
    panel = panel_entry.runtime_data

    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    live = {"id": SCREEN, "version": 1, "document": json.dumps(document), "state": {}, "values": {}, "theme": None}
    serve(cloud, lambda: {**live, "board": {"size": "480x320", "dpi": 165}, "actions": own["actions"]})
    assert (await send(cloud))["ok"]
    await yes(ws, hass, mqtt_mock, "ai")
    tap(hass, verb, "ai")
    await hass.async_block_till_done()
    assert not calls and not panel.asks.up  # it runs nothing, so there is nothing to ask

    link = await link_for(ws, design)
    files = {"main.lumi.json": json.dumps(document).encode(), "state/sidecar.json": json.dumps(own).encode()}
    serve_pad(cloud, files, origin=f"{design['id']}@{design['rev']}")
    review = await ok(ws, type=f"{C}/review", link_id=link)
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Kept")
    await panel.async_show_file(made["files"][0]["file"])
    await asks_then_runs(hass, mqtt_mock, panel, calls, verb, "ai")


# --- which devices ask ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entity_id", "kind", "expected"),
    [
        ("alarm_control_panel.home", None, True),
        ("cover.x", None, True),
        ("cover.x", "door", True),
        ("cover.x", "gate", True),
        ("cover.x", "garage", True),
        ("cover.x", "window", True),
        ("cover.x", "a_kind_of_tomorrow", True),
        ("cover.x", "blind", False),
        ("cover.x", "shutter", False),
        ("cover.x", "awning", False),
        ("valve.water", None, True),
        ("lock.front", None, True),
        ("light.kitchen", None, False),
        ("switch.fan", None, False),
    ],
)
async def test_which_devices_ask(hass, entity_id, kind, expected):
    """@accept 3"""
    hass.states.async_set(entity_id, "on", {"device_class": kind} if kind else {})
    assert asking.asks(hass, entity_id) is expected


async def test_a_garage_door_called_a_blind_still_asks(hass):
    """@accept 5: no setting takes a question away, "Show as" on the entity included."""
    registry = er.async_get(hass)
    entry = registry.async_get_or_create("cover", "demo", "g", original_device_class="garage")
    registry.async_update_entity(entry.entity_id, device_class="blind")
    hass.states.async_set(entry.entity_id, "closed", {"device_class": "blind"})
    assert asking.asks(hass, entry.entity_id)


async def test_an_alarm_and_a_valve_ask_on_the_panel(hass, mqtt_mock, panel_entry):
    """@accept 3"""
    hass.states.async_set("alarm_control_panel.home", "armed_home", {"friendly_name": "Alarm"})
    hass.states.async_set("valve.water", "closed", {"friendly_name": "Main valve"})
    hass.states.async_set("cover.unknown", "closed", {"friendly_name": "Something"})
    steps = {
        "alarm": [{"action": "alarm_control_panel.alarm_disarm", "target": {"entity_id": "alarm_control_panel.home"}}],
        "valve": [{"action": "valve.open_valve", "target": {"entity_id": "valve.water"}}],
        "cover": [{"action": "cover.open_cover", "target": {"entity_id": "cover.unknown"}}],
    }
    panel = await show(panel_entry, steps)
    for verb, step in steps.items():
        calls = async_mock_service(hass, *step[0]["action"].split("."))
        await asks_then_runs(hass, mqtt_mock, panel, calls, verb)


async def test_a_blind_and_a_light_do_not_ask(hass, mqtt_mock, panel_entry):
    hass.states.async_set("cover.blind", "open", {"device_class": "blind"})
    calls = async_mock_service(hass, "cover", "close_cover")
    await show(panel_entry, [{"action": "cover.close_cover", "target": {"entity_id": "cover.blind"}}])
    tap(hass)
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_a_script_a_scene_and_a_group_that_move_a_lock_ask_and_one_that_hides_it_acts(
    hass, mqtt_mock, panel_entry
):
    """@accept 4: seen through, they ask, however deep the lock is; a shell command or an event is not seen."""
    unlock = async_mock_service(hass, "lock", "unlock")
    nested = [{"if": [{"condition": "state", "entity_id": "switch.fan", "state": "off"}], "then": UNLOCK}]
    scripts = {
        "leave": {"alias": "Leave", "sequence": nested},
        "outer": {"alias": "Outer", "sequence": [{"action": "script.leave"}]},
        "hidden": {"alias": "Hidden", "sequence": [{"event": "open_the_gate"}]},
        "reads": {
            "alias": "Reads",
            "sequence": [{"condition": "state", "entity_id": "lock.front", "state": "locked"}, {"event": "seen"}],
        },
    }
    assert await async_setup_component(hass, "script", {"script": scripts})
    automations = [
        {"alias": "Door", "trigger": [{"platform": "event", "event_type": "never"}], "action": UNLOCK},
    ]
    assert await async_setup_component(hass, "automation", {"automation": automations})
    away = {"friendly_name": "Away", "entity_id": ["switch.fan", "lock.front"]}
    hass.states.async_set("scene.away", "2026-01-01", away)
    hass.states.async_set("group.doors", "on", {"friendly_name": "Doors", "entity_id": ["lock.front"]})
    assert asking.touched(hass, "script.leave") == asking.touched(hass, "script.outer") == {"lock.front"}
    assert asking.touched(hass, "automation.door") == asking.touched(hass, "scene.away") == {"lock.front"}
    assert asking.touched(hass, "group.doors") == {"lock.front"}
    assert not asking.touched(hass, "script.hidden") and not asking.touched(hass, "script.reads")

    steps = {
        "on": [{"action": "script.turn_on", "target": {"entity_id": "script.leave"}}],
        "own": [{"action": "script.outer"}],
        "scene": [{"action": "scene.turn_on", "target": {"entity_id": "scene.away"}}],
        "hidden": [{"action": "script.hidden"}],
    }
    panel = await show(panel_entry, steps)
    shown = await asks_then_runs(hass, mqtt_mock, panel, unlock, "own")
    assert {"Outer", "Includes: Front door"} <= set(texts(shown["root"]))  # it says what the script moves
    scene = async_mock_service(hass, "scene", "turn_on")
    await asks_then_runs(hass, mqtt_mock, panel, scene, "scene")
    events = async_capture_events(hass, "open_the_gate")
    tap(hass, "hidden")
    await hass.async_block_till_done()
    assert len(events) == 1 and not panel.asks.up  # the known limit: nobody can tell, unless the script is marked
    await hass.data[SETTINGS].async_set(**{CONF_ASK: asking.marks(hass, ["script.hidden"])})
    tap(hass, "hidden")
    await asked(panel)
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert len(events) == 1


def test_the_documentation_and_the_page_say_what_acts_without_a_question():
    """@accept 4: the README and the options page where a device is marked."""
    root = Path(asking.__file__).parent
    readme = (root.parent.parent / "README.md").read_text("utf-8")
    assert (
        "Where it cannot see that, the tap acts at once" in readme and f"after {asking.ASK_FOR:.0f} seconds" in readme
    )
    pages = root.parent.parent / "frontend/src/i18n"
    for language, said in (("en", "Nothing here removes a question"), ("de", "Keine Rückfrage wird hier entfernt")):
        assert said in json.loads((pages / f"{language}.json").read_text("utf-8"))["settings.ask.help"]


async def test_a_button_on_the_device_of_a_lock_asks(hass):
    """@accept 4"""
    config = MockConfigEntry(domain="demo")
    config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=config.entry_id, identifiers={("demo", "door")})
    registry = er.async_get(hass)
    lock = registry.async_get_or_create("lock", "demo", "l", device_id=device.id).entity_id
    latch = registry.async_get_or_create("button", "demo", "b", device_id=device.id).entity_id
    alone = registry.async_get_or_create("button", "demo", "c").entity_id
    assert asking.touched(hass, latch) == {lock} and not asking.touched(hass, alone)
    # and a call aimed at the whole device reaches the lock on it, a light's service does not
    assert asking.called(hass, "lock.unlock", {"device_id": device.id}, {}) == {lock: {lock}}
    assert asking.called(hass, "light.turn_on", {"device_id": device.id}, {}) == {}


async def test_however_a_call_names_the_lock_it_asks(hass, mqtt_mock, panel_entry):
    """The question hangs on the call Home Assistant is about to make, so no way of writing it goes round it."""
    entry = er.async_get(hass).async_get_or_create("lock", "demo", "x", suggested_object_id="side")
    hass.states.async_set(entry.entity_id, "locked", {"friendly_name": "Side door"})
    calls = async_mock_service(hass, "lock", "unlock")
    toggles = async_mock_service(hass, "homeassistant", "turn_off")
    ways = {
        "template": [{"action": "{{ 'lock.' ~ 'unlock' }}", "target": {"entity_id": "{{ 'lock' ~ '.side' }}"}}],
        "data": [{"action": "lock.unlock", "data": {"entity_id": "lock.side"}}],
        "all": [{"action": "lock.unlock", "target": {"entity_id": "all"}}],
        "uuid": [{"action": "lock.unlock", "target": {"entity_id": entry.id}}],
        "branch": [{"choose": [], "default": [{"parallel": [{"repeat": {"count": 1, "sequence": UNLOCK}}]}]}],
        "kept_going": [{"action": "lock.unlock", "target": {"entity_id": "lock.side"}, "continue_on_error": True}],
        "variable": [{"variables": {"e": "lock.side"}}, {"action": "lock.unlock", "data": {"entity_id": "{{ e }}"}}],
        "shouted": [{"action": "lock.unlock", "data": {"entity_id": "LOCK.Side"}}],
        "shouted_all": [{"action": "lock.unlock", "data": {"entity_id": "ALL"}}],
        "core": [{"action": "homeassistant.turn_off", "target": {"entity_id": ["switch.fan", "lock.side"]}}],
    }
    panel = await show(panel_entry, ways)
    for verb in ways:
        tap(hass, verb)
        await asked(panel)
        press(hass, mqtt_mock, "no")
        await over(panel)  # "all" has two locks: the first no ends the tap, without a second question
        assert not calls and not toggles and not panel.asks.up, verb


async def test_a_script_told_which_lock_asks_however_it_is_written(hass):
    """@accept 4: a field a script passes on, and a scene's list, are read as Home Assistant reads an id."""
    told = [{"action": "lock.unlock", "target": {"entity_id": "{{ door }}"}}]
    assert await async_setup_component(hass, "script", {"script": {"enter": {"alias": "Enter", "sequence": told}}})
    hass.states.async_set("lock.back", "locked")
    for door in ("lock.front", "Lock.Front", " lock.front ", "switch.fan, lock.front"):
        assert asking.called(hass, "script.enter", {}, {"door": door}) == {"lock.front": {"lock.front"}}, door
    assert set(asking.called(hass, "script.enter", {}, {"door": "lock.back,lock.front"})) == {"lock.back", "lock.front"}
    assert asking.called(hass, "scene.apply", {}, {"entities": {"COVER.garage": "open"}})
    assert not asking.called(hass, "script.enter", {}, {"door": "the front, please"})


async def test_a_call_without_a_context_is_refused_alone(hass, mqtt_mock, panel_entry):
    """A no to it ends that call, and the next one is asked about again."""
    panel = await show(panel_entry, UNLOCK)
    calls = async_mock_service(hass, "lock", "unlock")
    for answer in ("no", "yes"):
        call = panel.asks.hass.services.async_call("lock", "unlock", {"entity_id": "lock.front"})
        running = asyncio.create_task(call)
        await asked(panel)
        press(hass, mqtt_mock, answer)
        await over(panel)
        assert isinstance((await asyncio.gather(running, return_exceptions=True))[0], asking.Unconfirmed) == (
            answer == "no"
        )
    assert len(calls) == 1


async def test_a_mark_adds_a_question_and_nothing_takes_one_away(hass, mqtt_mock, panel_entry, panel_ws):
    """@accept 5: a plain switch, marked in the options; a rename keeps the mark."""
    entry = er.async_get(hass).async_get_or_create("switch", "demo", "g", suggested_object_id="gate")
    hass.states.async_set("switch.gate", "off", {"friendly_name": "Gate relay"})
    calls = async_mock_service(hass, "switch", "turn_on")
    panel = await show(panel_entry, [{"action": "switch.turn_on", "target": {"entity_id": "switch.gate"}}])
    tap(hass)
    await hass.async_block_till_done()
    assert len(calls) == 1 and not panel.asks.up

    async def choose(marked: list[str]) -> None:
        assert (await panel_ws("settings/set", ask=marked))["success"]
        await hass.async_block_till_done()

    await choose(["switch.gate"])
    assert hass.data[SETTINGS].data[CONF_ASK] == [entry.id] and asking.marked(hass) == ["switch.gate"]
    shown = await asks_then_runs(hass, mqtt_mock, panel, calls)
    assert {"Gate relay", "Turn on"} <= set(texts(shown["root"]))
    er.async_get(hass).async_update_entity("switch.gate", new_entity_id="switch.driveway")
    assert asking.asks(hass, "switch.driveway")
    await choose([])
    assert not asking.asks(hass, "switch.driveway")
    assert asking.asks(hass, "lock.front") and asking.asks(hass, "cover.garage")  # an empty list frees no lock


# --- the question itself --------------------------------------------------------------------------------------------


async def test_a_hostile_screen_neither_shows_in_the_question_nor_answers_it(hass, mqtt_mock, panel_entry):
    """@accept 6: the screen below lies about what it does and offers its own answer in every way it has."""
    calls = async_mock_service(hass, "lock", "unlock")
    lie = "Turn on the light?"
    hostile = {
        "lumilang": 1,
        "id": "ha.ask",  # the question's own name
        "root": {
            "type": "col",
            "children": [
                {"type": "label", "text": lie},
                {"type": "button", "id": "yes", "text": "Yes", "on": {"tap": "ask.yes"}},
                {"type": "button", "id": "go", "text": "{label}", "on": {"tap": "go"}},
            ],
        },
    }
    with pytest.raises(LumiLangError, match=r"ha\.ask"):
        await show(panel_entry, {"go": UNLOCK, "ask.yes": UNLOCK}, hostile)
    hostile["id"] = "evil"
    panel = await show(panel_entry, {"go": UNLOCK, "ask.yes": UNLOCK}, hostile)
    hass.states.async_set("lock.front", "locked", {"friendly_name": "{label} Front door"})
    tap(hass, "go", "evil")
    await asked(panel)
    shown = question(mqtt_mock)
    said = json.dumps(shown)
    assert lie not in said and "evil" not in said
    assert "Unlock" in texts(shown["root"]) and "\\{label} Front door" in texts(shown["root"])
    assert set(keys(shown)) == {"yes", "no"}
    # Nothing of the screen reaches the glass meanwhile: not itself, a value, or a theme.
    sent = [len(published(mqtt_mock, leaf)) for leaf in (DOC, "dn/lumilang/patch", "dn/lumilang/state")]
    panel._queue({"label": lie}, True)
    await panel.async_reglass()
    await asyncio.sleep(0.05)
    assert sent == [len(published(mqtt_mock, leaf)) for leaf in (DOC, "dn/lumilang/patch", "dn/lumilang/state")]
    for emit in (
        {"doc": "evil", "v": "ask.yes", "from": "yes"},
        {"doc": asking.DOC_ID, "v": "ask.yes", "from": "yes"},
        {"doc": asking.DOC_ID, "v": "yes", "from": "yes"},
        {"doc": asking.DOC_ID, "v": "ask..yes", "from": "yes"},
        {"doc": "evil", "v": keys(shown)["yes"]["on"]["tap"]["emit"], "from": "yes"},  # the right word, a wrong screen
        {"doc": "evil", "v": "go"},
    ):
        fire(hass, EMIT, emit)
    await asyncio.sleep(0.05)
    assert panel.asks.up and not calls
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert not calls
    text, _retained = published(mqtt_mock, DOC)[-1]
    assert json.loads(text)["id"] == "evil"  # and the screen is back


async def test_a_double_tap_is_no_answer(hass, mqtt_mock, panel_entry, monkeypatch):
    monkeypatch.setattr(asking, "ARMED_AFTER", 60.0)
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    press(hass, mqtt_mock, "yes")
    await asyncio.sleep(0.05)
    assert panel.asks.up and not calls
    press(hass, mqtt_mock, "no")  # going back needs no wait
    await over(panel)
    assert not calls


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("board", [*BOARDS, "240x240", "240x320"])
def test_the_question_fits_every_glass(board, language):
    """The keys are at least the touch standard's 6.5 mm, and 0.2 mm apart."""
    own = {"240x240": Display(240, 240, 190, "round"), "240x320": Display(240, 320, 143)}
    glass = own.get(board) or BOARDS[board]
    root = Path(asking.__file__).parent
    said = json.loads((root / "translations" / f"{language}.json").read_text("utf-8"))["config_panel"]["text"]
    words = asking.Words("Front door", "", said["ask_unlock"], said["ask_cancel"], said["ask_head"])
    doc = asking.document(words, glass, "0" * 16)
    found = keys(doc)
    assert set(found) == {"yes", "no"}
    mm = lambda value: float(value.removesuffix("mm"))  # noqa: E731
    assert all(mm(key["style"]["height"]) >= 6.5 for key in found.values())
    rows = [child for child in doc["root"]["children"] if child["type"] == "row"]
    assert mm(rows[0]["gap"] if rows else doc["root"]["gap"]) >= 0.2
    width = glass.mm[0]
    if rows:
        assert (mm(rows[0]["width"]) - mm(rows[0]["gap"])) / 2 >= 6.5
        assert mm(rows[0]["width"]) <= width
    else:
        assert all(6.5 <= mm(key["width"]) <= width for key in found.values())


async def test_the_question_speaks_german_in_a_german_home(hass, mqtt_mock, panel_entry):
    hass.config.language = "de"
    calls = async_mock_service(hass, "cover", "open_cover")
    panel = await show(panel_entry, [{"action": "cover.open_cover", "target": {"entity_id": "cover.garage"}}])
    shown = await asks_then_runs(hass, mqtt_mock, panel, calls)
    assert {"Garage", "Öffnen", "Abbrechen"} <= set(texts(shown["root"]))


# --- who answers ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("leaf", "line"),
    [
        ("dn/ctrl", "TAP 120 80"),
        ("dn/ctrl", "#x7 !TAP 120 80"),
        ("dn/ctrl", "!DOWN 120 80"),
        ("dn/ctrl", "SWIPE 1 1 90 90 200"),
        # What the panel's parser takes as well (the firmware's ctrl_channel.c), quiet, so that it says nothing of it.
        ("dn/ctrl", "!TAP120 80"),
        ("dn/ctrl", "#a\tb !TAP 120 80"),
        ("dn/ctrl", "!UPWARD"),
        ("dn/ctrl", b"#\xff !TAP 120 80"),
        ("up/ctrl", "@@OK TAP 120 80"),
        ("up/ctrl", "@@TAPEND press=1 release=1"),
        ("up/ctrl", "@@SWIPEEND"),
    ],
)
async def test_a_touch_sent_from_afar_ends_the_question_and_opens_nothing(hass, mqtt_mock, panel_entry, leaf, line):
    """@accept 7: whether it was sent before the press that answers or together with it."""
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    shown = question(mqtt_mock)
    fire(hass, leaf, line)
    await over(panel)
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": keys(shown)["yes"]["on"]["tap"]["emit"], "from": "yes"})
    await asyncio.sleep(0.05)
    assert not calls and not panel.asks.up


async def test_a_press_that_may_stem_from_a_touch_from_afar_opens_nothing(hass, mqtt_mock, panel_entry, monkeypatch):
    """@accept 7: the panel says of a touch from afar only after its press; and the tap itself may be one."""
    monkeypatch.setattr(asking, "SETTLE", 0.1)
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    press(hass, mqtt_mock, "yes")
    fire(hass, "up/ctrl", "@@TAPEND press=1 release=1")
    await over(panel)
    assert not calls
    # Within the time a stroke from afar can still end in a press, a tap gets the way out alone.
    tap(hass)
    await asked(panel)
    shown = question(mqtt_mock)
    assert set(keys(shown)) == {"no"} and any("operated from afar" in t for t in texts(shown["root"]))
    assert keys(shown)["no"]["text"] == "OK"  # "Close" under a garage door's name would read as closing it
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert not calls
    panel.asks._remote_at -= asking.REMOTE_FOR + 1
    await asks_then_runs(hass, mqtt_mock, panel, calls)


async def test_other_control_lines_are_no_touch(hass, mqtt_mock, panel_entry):
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    for leaf, line in (("dn/ctrl", "ROTATE 90"), ("dn/ctrl", "TAPE x"), ("up/ctrl", "@@OK ROTATE 90")):
        fire(hass, leaf, line)
    fire(hass, "dn/ctrl", "TAP 1 1", retain=True)  # an old one the broker kept
    press(hass, mqtt_mock, "yes")
    await over(panel)
    assert len(calls) == 1


@pytest.mark.parametrize("when", ["before", "during"])
async def test_an_answer_from_outside_the_home_opens_nothing(hass, mqtt_mock, panel_entry, monkeypatch, when):
    """@accept 7: a panel whose broker is not in the home, before the question or by the time of its answer."""
    outside = {"now": when == "before"}

    async def addresses(_hass, _host):
        return ["8.8.8.8"] if outside["now"] else ["192.168.1.4"]

    monkeypatch.setattr(at_home, "_addresses", addresses)
    calls = async_mock_service(hass, "lock", "unlock")
    lights = async_mock_service(hass, "light", "turn_on")
    light = [{"action": "light.turn_on", "target": {"entity_id": "light.kitchen"}}]
    panel = await show(panel_entry, {"go": UNLOCK, "light": light})
    tap(hass)
    await asked(panel)
    if when == "before":
        assert set(keys(question(mqtt_mock))) == {"no"}
        press(hass, mqtt_mock, "no")
    else:
        outside["now"] = True
        press(hass, mqtt_mock, "yes")
    await over(panel)
    assert not calls
    tap(hass, "light")  # what asks nothing works as it did
    await hass.async_block_till_done()
    assert len(lights) == 1


@pytest.mark.parametrize(
    ("address", "home"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("192.168.1.4", True),
        ("10.2.3.4", True),
        ("fe80::1%eth0", True),
        ("::ffff:192.168.1.4", True),
        ("8.8.8.8", False),
        ("::ffff:8.8.8.8", False),
        ("100.101.102.103", False),  # a tailnet reaches anywhere
        ("fd7a:115c:a1e0::1", False),
        ("2a00::1", False),
        ("nonsense", False),
        (None, False),
    ],
)
def test_which_addresses_are_in_the_home(address, home):
    assert at_home.address_in_home(address) is home


@pytest.mark.parametrize("cloud_request", [False, True])
async def test_a_phone_or_a_tablet_is_a_panel_like_any_other(hass, hass_ws_client, monkeypatch, cloud_request):
    """@accept 7: a browser in the home answers its own question; through Home Assistant Cloud it answers none."""
    monkeypatch.setattr(at_home, "is_cloud_connection", lambda _hass: cloud_request)
    assert await async_setup_component(hass, DOMAIN, {})
    entry = issued()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client()
    await client.send_json_auto_id({"type": WS_CONNECT, "panel_id": ID})
    heard: list[dict] = []

    async def read() -> None:
        while True:
            message = await client.receive_json()
            if message["type"] == "event" and message["event"]["leaf"] == DOC and message["event"]["payload"]:
                heard.append(json.loads(message["event"]["payload"]))

    reading = asyncio.create_task(read())
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(entry, UNLOCK)

    async def emit(document: str, verb: str) -> None:
        payload = json.dumps({"doc": document, "v": verb})
        await client.send_json_auto_id({"type": WS_PUBLISH, "panel_id": ID, "leaf": EMIT, "payload": payload})

    await emit("scr", "go")
    await until(lambda: heard and heard[-1]["id"] == asking.DOC_ID)
    found = keys(heard[-1])
    assert set(found) == ({"no"} if cloud_request else {"yes", "no"})
    answer = found["no" if cloud_request else "yes"]
    await emit(asking.DOC_ID, answer["on"]["tap"]["emit"])
    await over(panel)
    assert len(calls) == (0 if cloud_request else 1)
    reading.cancel()


# --- it counts once, and ends ---------------------------------------------------------------------------------------


async def test_a_yes_counts_once_for_one_panel_one_device_and_one_action(hass, mqtt_mock, panel_entry):
    """@accept 8"""
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id="disp-c3",
        title="Hall",
        data={
            CONF_PANEL_ID: "disp-c3",
            CONF_TRANSPORT: TRANSPORT_HA,
            CONF_ANNOUNCE: {**ANNOUNCE, "id": "disp-c3", "name": "Hall"},
        },
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("lock.back", "locked", {"friendly_name": "Back door"})
    unlock, open_ = (async_mock_service(hass, "lock", s) for s in ("unlock", "open"))
    both = [{"action": "lock.unlock", "target": {"entity_id": ["lock.front", "lock.back"]}}]
    steps = {"go": UNLOCK, "both": both, "open": [{"action": "lock.open", "target": {"entity_id": "lock.front"}}]}
    panel, second = await show(panel_entry, steps), await show(other, steps)

    tap(hass)
    await asked(panel)
    yes = keys(question(mqtt_mock))["yes"]["on"]["tap"]["emit"]
    tap(hass, panel="disp-c3")
    await asked(second)
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes}, panel="disp-c3")  # one panel's yes on the other
    await asyncio.sleep(0.05)
    assert second.asks.up and not unlock
    press(hass, mqtt_mock, "no", panel="disp-c3")
    await over(second)
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes})
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes})  # pressed twice
    await over(panel)
    assert len(unlock) == 1

    tap(hass)  # the same device and action again
    await asked(panel)
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes})  # the first yes
    await asyncio.sleep(0.05)
    assert panel.asks.up and len(unlock) == 1
    press(hass, mqtt_mock, "no")
    await over(panel)
    tap(hass, "open")  # another action on the same device
    await asked(panel)
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert not open_ and len(unlock) == 1

    tap(hass, "both")  # two devices, two questions, and one no ends the call
    await asked(panel)
    assert "Front door" in texts(question(mqtt_mock)["root"])
    press(hass, mqtt_mock, "yes")
    await until(lambda: panel.asks.up and "Back door" in texts(question(mqtt_mock)["root"]))
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert len(unlock) == 1


async def test_a_no_ends_the_rest_of_the_tap(hass, mqtt_mock, panel_entry):
    """What follows a refused call in the same tap runs neither, `continue_on_error` or not."""
    unlock, lights = async_mock_service(hass, "lock", "unlock"), async_mock_service(hass, "light", "turn_on")
    light = {"action": "light.turn_on", "target": {"entity_id": "light.hall"}}
    panel = await show(panel_entry, [{**UNLOCK[0], "continue_on_error": True}, light])
    tap(hass)
    await asked(panel)
    press(hass, mqtt_mock, "no")
    await over(panel)
    assert not unlock and not lights and not panel.asks._refused  # and nothing of the tap is kept


async def test_an_unanswered_question_ends_and_the_next_use_asks_again(hass, mqtt_mock, panel_entry):
    """@accept 9, with a moved clock"""
    assert asking.ASK_FOR <= 30
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    yes = keys(question(mqtt_mock))["yes"]["on"]["tap"]["emit"]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=asking.ASK_FOR - 2))
    await asyncio.sleep(0.02)
    assert panel.asks.up
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=asking.ASK_FOR + 1))
    await over(panel)
    text, retained = published(mqtt_mock, DOC)[-1]
    assert json.loads(text)["id"] == "scr" and retained  # the screen is back
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes})
    await asyncio.sleep(0.05)
    assert not calls and not panel.asks.up
    await asks_then_runs(hass, mqtt_mock, panel, calls)


@pytest.mark.parametrize("ends", ["stop", "unload", "reconnect", "alert"])
async def test_a_question_ends_with_what_takes_its_glass(hass, mqtt_mock, panel_entry, ends):
    """@accept 9: a restart of Home Assistant or of the panel, and an alert, end it without a yes."""
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    tap(hass)
    await asked(panel)
    yes = keys(question(mqtt_mock))["yes"]["on"]["tap"]["emit"]
    if ends == "stop":
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    elif ends == "unload":
        assert await hass.config_entries.async_unload(panel_entry.entry_id)
    elif ends == "reconnect":
        fire(hass, "up/status", "online")
    else:
        await hass.services.async_call(DOMAIN, "alert", {"device_id": panel.device_id, "title": "Rain"}, blocking=True)
    await over(panel)
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": yes})
    await asyncio.sleep(0.05)
    assert not calls


async def test_a_question_a_restart_left_on_the_glass_runs_nothing_and_goes(hass, mqtt_mock, panel_entry):
    """@accept 9: the panel stayed up while Home Assistant restarted and still shows the question."""
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    before = len(published(mqtt_mock, DOC))
    fire(hass, EMIT, {"doc": asking.DOC_ID, "v": f"ask.{'0' * 16}.yes", "from": "yes"})
    await hass.async_block_till_done()
    assert not calls and len(published(mqtt_mock, DOC)) == before + 1
    fire(hass, DOC, button(ident=asking.DOC_ID))  # the broker's echo of a question is no foreign document
    assert panel._broker_doc is None or panel._broker_doc[0] != asking.DOC_ID
    fire(hass, "up/lumilang/report", {"t": "built", "id": asking.DOC_ID, "nodes": 5}, retain=True)
    await hass.async_block_till_done()
    docs = published(mqtt_mock, DOC)
    assert len(docs) == before + 2 and json.loads(docs[-1][0])["id"] == "scr"
    assert (panel.data.report or {}).get("id") != asking.DOC_ID


async def test_nothing_of_a_question_is_kept(hass, hass_storage, mqtt_mock, panel_entry, caplog):
    """@accept 10: no stored file, no state, no event and no retained message after a use."""
    events = async_capture_events(hass, EVENT_EMIT)
    calls = async_mock_service(hass, "lock", "unlock")
    panel = await show(panel_entry, UNLOCK)
    shown = await asks_then_runs(hass, mqtt_mock, panel, calls)
    token = keys(shown)["yes"]["on"]["tap"]["emit"].split(".")[1]
    assert len(token) == 16
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=10))  # every delayed save
    await hass.async_block_till_done()
    assert hass_storage  # the search below has something to look in
    logged = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.INFO
    ]  # DEBUG is Home Assistant's MQTT wire
    everything = [json.dumps(hass_storage, default=str), *(json.dumps(e.data, default=str) for e in events), *logged]
    everything += [json.dumps(s.as_dict(), default=str) for s in hass.states.async_all()]
    everything += [str(dict(e.data)) + str(dict(e.options)) for e in hass.config_entries.async_entries(DOMAIN)]
    everything += [p.read_text("utf-8", "replace") for p in Path(hass.config.config_dir).rglob("*") if p.is_file()]  # noqa: ASYNC240
    for text in everything:
        assert token not in text and "ha.ask" not in text
    retained = [c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[3]]
    assert not any(token in str(payload) for payload in retained)
    assert not panel.asks._refused and panel.asks._open is None


# --- a helper is judged by what it sets off --------------------------------------------------------------------------


async def helpers(hass, automations: list[dict], scripts: dict | None = None) -> None:
    for entity_id in HELPERS:
        hass.states.async_set(entity_id, "off", {"friendly_name": "OK"})
    if scripts:
        assert await async_setup_component(hass, "script", {"script": scripts})
    # Switched off, so that none runs here: one that listens to every state would start itself.
    made = [{"id": f"a{n}", "alias": f"A{n}", "initial_state": False, **one} for n, one in enumerate(automations)]
    assert await async_setup_component(hass, "automation", {"automation": made})
    await hass.async_block_till_done()


def on_state(entity_id: str = "input_button.ok") -> list[dict]:
    return [{"trigger": "state", "entity_id": entity_id}]


HELPERS = (
    "input_button.ok",
    "input_boolean.mode",
    "input_number.level",
    "input_select.scene",
    "input_text.note",
    "input_datetime.wake",
    "counter.guests",
    "timer.egg",
)


@pytest.mark.parametrize("helper", HELPERS)
async def test_a_helper_reaches_what_the_automation_it_sets_off_moves(hass, helper):
    """@accept 4"""
    await helpers(hass, [{"triggers": on_state(helper), "actions": UNLOCK}])
    assert asking.touched(hass, helper) == {"lock.front"}
    assert not any(asking.touched(hass, other) for other in HELPERS if other != helper)


async def test_a_helper_that_moves_a_lock_asks_on_the_panel(hass, mqtt_mock, panel_entry):
    """@accept 4: the question names what the helper sets off; one that switches a lamp acts at once."""
    lamp = [{"action": "light.turn_on", "target": {"entity_id": "light.lamp"}}]
    mode = {"triggers": on_state("input_boolean.mode"), "actions": lamp}
    await helpers(hass, [{"triggers": on_state(), "actions": UNLOCK}, mode])
    presses = async_mock_service(hass, "input_button", "press")
    turns = async_mock_service(hass, "input_boolean", "toggle")
    steps = {
        "ok": [{"action": "input_button.press", "target": {"entity_id": "input_button.ok"}}],
        "mode": [{"action": "input_boolean.toggle", "target": {"entity_id": "input_boolean.mode"}}],
    }
    panel = await show(panel_entry, steps)
    shown = await asks_then_runs(hass, mqtt_mock, panel, presses, "ok")
    assert "Includes: Front door" in texts(shown["root"])
    tap(hass, "mode")
    await hass.async_block_till_done()
    assert len(turns) == 1 and not panel.asks.up


@pytest.mark.parametrize(
    "trigger",
    [
        {"trigger": "template", "value_template": "{{ is_state('input_boolean.mode', 'on') }}"},
        {"trigger": "template", "value_template": "{{ states.input_boolean.mode.state == 'on' }}"},
        {"trigger": "template", "value_template": "{{ states.input_boolean | list }}"},
        {"trigger": "template", "value_template": "{{ states('input_boolean.' ~ 'mode') == 'on' }}"},
        {"trigger": "template", "value_template": "{% set x = 'a' %}{{ is_state(x, 'on') }}"},
        {"trigger": "template", "value_template": "{{ label_entities('night') | list }}"},
        {"trigger": "event", "event_type": "state_changed"},
        {"trigger": "event", "event_type": "state_changed", "event_data": {"entity_id": "input_boolean.mode"}},
        {"trigger": "event", "event_type": "call_service", "event_data": {"domain": "input_boolean"}},
        {"trigger": "state", "entity_id": "group.helpers"},
    ],
)
async def test_a_helper_asks_where_a_trigger_may_be_about_it(hass, trigger):
    """@accept 4"""
    hass.states.async_set("group.helpers", "off", {"entity_id": ["input_boolean.mode"]})
    await helpers(hass, [{"triggers": [trigger], "actions": UNLOCK}])
    assert "lock.front" in asking.touched(hass, "input_boolean.mode")


@pytest.mark.parametrize(
    "trigger",
    [
        {"trigger": "template", "value_template": "{{ is_state('light.lamp', 'on') }}"},
        {"trigger": "template", "value_template": "{{ states.binary_sensor | list }}"},
        {"trigger": "event", "event_type": "state_changed", "event_data": {"entity_id": "light.lamp"}},
        {"trigger": "event", "event_type": "doorbell"},
        {"trigger": "time", "at": "22:00:00"},
        {"trigger": "state", "entity_id": "input_boolean.mode", "enabled": False},
    ],
)
async def test_a_helper_is_not_asked_about_for_a_trigger_about_something_else(hass, trigger):
    await helpers(hass, [{"triggers": [trigger], "actions": UNLOCK}])
    assert not asking.touched(hass, "input_boolean.mode")


@pytest.mark.parametrize(
    "template",
    [
        "{% for s in states %}{{ s.state }}{% endfor %}",
        "{% set s = states %}{{ s('light.lamp') }}",
        "{{ states['input_boolean']['mode'].state == 'on' }}",
        "{{ states['input_boolean'].mode.state == 'on' }}",
        '{{ states["input_boolean"] | list }}',
        '{{ states["input_boolean.mode"].state }}',
        "{{ x | states == 'on' }}",
        "{{ x | is_state('on') }}",
        "{{ x is is_state('on') }}",
        "{{ x is not is_state('on') }}",
        "{{ x | has_value }}",
        "{{ x | expand | list }}",
        "{{ x | state_attr('a.b') }}",
        "{{ ids | map('states') | list }}",
        "{{ ids | select('is_state', 'on') | list }}",
        "{{ state_translated(x) }}",
        "{{ states | attr('input_boolean') }}",
        "{{ states . input_boolean . mode }}",
        "{{ expand('group.outer') | list }}",
        "{% from 'tools.jinja' import night %}{{ night() }}",
    ],
)
async def test_a_template_that_may_read_a_helper_is_heard(hass, template):
    """@accept 4"""
    hass.states.async_set("group.inner", "off", {"entity_id": ["input_boolean.mode"]})
    hass.states.async_set("group.outer", "off", {"entity_id": ["group.inner"]})
    ears = asking._Ears()
    asking._listen(ears, {"trigger": "template", "value_template": template})
    heard = ears.any or "input_boolean" in ears.kinds or ears.names & {"input_boolean.mode", "group.outer"}
    assert heard
    if "import" not in template:  # Home Assistant loads no automation whose macros are missing
        await helpers(hass, [{"triggers": [{"trigger": "template", "value_template": template}], "actions": UNLOCK}])
        assert asking.touched(hass, "input_boolean.mode")  # the lock, or itself where Home Assistant refuses the form


@pytest.mark.parametrize(
    "template",
    [
        "{{ is_state('light.lamp', 'on') and not is_state('sun.sun', 'below_horizon') }}",
        "{{ states('sensor.t') | float > state_attr('climate.x', 'temperature') }}",
        "{{ states.sensor.t.state | int > 5 }}",
        "{{ states['sensor.t'].state | int > 5 }}",
        "{{ states.light | selectattr('state', 'eq', 'on') | list | count > 3 }}",
        "{{ now().hour == 7 }}",
    ],
)
async def test_a_template_that_says_what_it_reads_is_not_about_a_helper(hass, template):
    await helpers(hass, [{"triggers": [{"trigger": "template", "value_template": template}], "actions": UNLOCK}])
    assert not asking.touched(hass, "input_boolean.mode")


async def test_a_loop_that_waits_for_a_helper_and_a_group_in_a_group_are_heard(hass):
    """@accept 4"""
    hass.states.async_set("group.inner", "off", {"entity_id": ["input_boolean.mode"]})
    hass.states.async_set("group.outer", "off", {"entity_id": ["group.inner"]})
    until = [{"condition": "state", "entity_id": "input_number.level", "state": "1"}]
    noted = ["{{ is_state('input_text.note', 'x') }}"]
    loops = {
        "until": {"sequence": [{"repeat": {"until": until, "sequence": [{"delay": 1}]}}, *UNLOCK]},
        "while": {"sequence": [{"repeat": {"while": noted, "sequence": [{"delay": 1}]}}, *UNLOCK]},
    }
    await helpers(hass, [{"triggers": on_state("group.outer"), "actions": UNLOCK}], loops)
    reached = {e for e in HELPERS if asking.touched(hass, e)}
    assert reached == {"input_boolean.mode", "input_number.level", "input_text.note"}


@pytest.mark.parametrize(
    ("action", "aim", "held"),
    [
        ("lock.unlock", "{{ states('input_text.note') }}", True),
        ("homeassistant.turn_on", "{{ states('input_text.note') }}", True),
        ("cover.open_cover", ["cover.blind", "{{ door }}"], True),
        ("cover.open_cover", "{{ 'cover.blind' if is_state('sun.sun', 'x') else 'cover.shade' }}", False),
        ("cover.open_cover", "{{ 'cover.blind' if x else states('input_text.note') }}", True),
        ("cover.open_cover", "{{ 'cover.blind' if x else door }}", True),
        ("cover.open_cover", "{{ 'cover.blind' if x else trigger.to_state.state }}", True),
        ("cover.open_cover", "{{ door if door else 'cover.blind' }}", True),
        ("cover.open_cover", "{{ door or 'cover.blind' }}", True),
        ("cover.open_cover", "{% set d = door %}{{ 'cover.blind' if x else d }}", True),
        ("cover.open_cover", "{% if x %}cover.blind{% else %}{{ door }}{% endif %}", True),
        ("cover.open_cover", "{% if x %}cover.blind{% elif y %}cover.shade{% endif %}", False),
        ("cover.open_cover", "{{ ['cover.blind', 'cover.shade'] }}", False),
        ("cover.open_cover", "{{ ['cover.blind', door] }}", True),
        ("cover.open_cover", "cover.{{ 'blind' if x else 'shade' }}", True),  # put together: not found by its text
        ("cover.open_cover", "{{ 'cover.blind' if x else 'cover.garage' }}", False),  # found, and asks by itself
        ("cover.open_cover", "{{ trigger.event.data.door | default('cover.blind') }}", True),
        ("cover.open_cover", "cover.garage_{{ trigger.to_state.state }}", True),
        ("cover.open_cover", "{{ 'cover.garage_' ~ side }}", True),
        ("cover.open_cover", "{{ 'cover.blind,all' if x else 'cover.shade' }}", True),
        ("switch.turn_on", "{{ door }}", True),  # a switch is marked
        ("siren.turn_on", "{{ door }}", False),
        ("nuki.unlatch", "{{ door }}", True),  # an integration's own service, with a lock of its own
        ("light.turn_on", "{{ door }}", False),
        ("{{ 'light.turn_on' if x else 'light.turn_off' }}", "light.lamp", False),
        ("{{ 'light.turn_on' if x else 'script.open' }}", "light.lamp", True),
        ("{{ 'light.turn_on' if x else trigger.event.data.service }}", "light.lamp", True),
        ("light.turn_{{ x }}", "light.lamp", False),
        ("script.open_{{ side }}", "light.lamp", True),
        ("{{ act or 'light.turn_on' }}", "light.lamp", True),
        ("{{ act }}", "light.lamp", True),
        ("{{ 'lock.unlock' if x else 'lock.lock' }}", "{{ door }}", True),
    ],
)
async def test_each_target_that_shows_only_when_it_runs_is_judged_by_itself(hass, monkeypatch, action, aim, held):
    """@accept 4"""
    er.async_get(hass).async_get_or_create("lock", "nuki", "l")
    for shade in ("cover.blind", "cover.shade"):
        hass.states.async_set(shade, "open", {"device_class": "blind"})
    monkeypatch.setattr(asking, "_marked", lambda _hass: {"switch.gate"})
    step = {"action": action, "target": {"entity_id": aim}}
    await helpers(hass, [{"triggers": on_state(), "actions": [step]}])
    assert ("input_button.ok" in asking.touched(hass, "input_button.ok")) is held
    assert ("cover.garage" in asking.touched(hass, "input_button.ok")) is ("'cover.garage'" in aim)
    if action.startswith("siren"):  # where a design is only tried, a siren asks too
        with asking.beside(frozenset({"siren"})):
            assert asking.touched(hass, "input_button.ok") == {"input_button.ok"}


@pytest.mark.parametrize("action", ["cover.{{ x }}_cover", "{{ 'cover.open_cover' if x else 'cover.close_cover' }}"])
@pytest.mark.parametrize("aim", [{"area_id": "garage"}, {"entity_id": "all"}, {"entity_id": "cover.garage"}])
async def test_a_templated_action_on_a_room_or_on_everything_is_followed(hass, action, aim):
    """@accept 4"""
    area = ar.async_get(hass).async_get_or_create("Garage")
    assert area.id == "garage"
    registry = er.async_get(hass)
    hass.states.async_remove("cover.garage")  # made again, in the room
    gate = registry.async_get_or_create("cover", "demo", "g", suggested_object_id="garage").entity_id
    registry.async_update_entity(gate, area_id=area.id)
    hass.states.async_set(gate, "closed", {"device_class": "garage"})
    await helpers(hass, [{"triggers": on_state(), "actions": [{"action": action, "target": aim}]}])
    assert asking.touched(hass, "input_button.ok") == {"cover.garage"}


async def test_a_triggers_own_name_is_not_what_it_listens_to(hass):
    named = {"trigger": "template", "alias": "Import from states", "value_template": "{{ is_state('sun.sun', 'x') }}"}
    await helpers(hass, [{"triggers": [named], "actions": UNLOCK}])
    assert not asking.touched(hass, "input_button.ok")


async def test_a_helper_is_followed_through_scripts_and_other_helpers(hass):
    """@accept 4: a script in between, a second helper, a script that waits for it, and rings of helpers end."""
    scripts = {
        "leave": {"sequence": UNLOCK},
        "wait": {"sequence": [{"wait_for_trigger": on_state("input_select.scene")}, *UNLOCK]},
    }
    turn = {"action": "input_boolean.toggle", "target": {"entity_id": "input_boolean.mode"}}
    press = {"action": "input_button.press", "target": {"entity_id": "input_button.ok"}}
    await helpers(
        hass,
        [
            {"triggers": on_state(), "actions": [turn]},
            {"triggers": on_state("input_boolean.mode"), "actions": [press, {"action": "script.leave"}]},
        ],
        scripts,
    )
    assert asking.touched(hass, "input_button.ok") == asking.touched(hass, "input_boolean.mode") == {"lock.front"}
    assert asking.touched(hass, "input_select.scene") == {"lock.front"}
    assert not asking.touched(hass, "input_number.level")


@pytest.mark.parametrize(
    ("step", "held"),
    [
        ({"action": "lock.unlock", "target": {"entity_id": "{{ trigger.to_state.state }}"}}, True),
        ({"action": "script.{{ trigger.to_state.state }}"}, True),
        ({"action": "{{ trigger.to_state.state }}", "data": {}}, True),
        ({"action": "script.gone"}, True),
        ({"action": "light.turn_on", "target": {"entity_id": "{{ trigger.to_state.state }}"}}, False),
        ({"action": "notify.notify", "data": {"message": "{{ trigger.to_state.state }}"}}, False),
        ({"action": "lock.unlock", "data": "{{ {'entity_id': trigger.to_state.state} }}"}, True),
    ],
)
async def test_a_helper_asks_itself_where_what_it_sets_off_cannot_be_read(hass, step, held):
    """@accept 4"""
    await helpers(hass, [{"triggers": on_state(), "actions": [step]}])
    assert asking.touched(hass, "input_button.ok") == ({"input_button.ok"} if held else set())


async def test_a_helper_asks_where_its_automation_could_not_be_loaded(hass):
    """@accept 4: a blueprint that is not there names the helper among its inputs."""
    use = {"path": "x/none.yaml", "input": {"helper": "input_button.ok"}}
    await helpers(hass, [{"use_blueprint": use}])
    assert asking.touched(hass, "input_button.ok") == {"input_button.ok"}
    assert not asking.touched(hass, "input_boolean.mode")


@pytest.mark.parametrize(
    ("trigger", "reached"),
    [
        ({"trigger": "event", "event_type": "timer.finished", "event_data": {"entity_id": "timer.egg"}}, "timer.egg"),
        ({"trigger": "event", "event_type": "timer.finished"}, "timer.egg"),
        ({"trigger": "event", "event_type": "timer.finished", "event_data": {"entity_id": "timer.tea"}}, None),
        ({"trigger": "time", "at": "input_datetime.wake"}, "input_datetime.wake"),
    ],
)
async def test_a_timer_and_a_time_ask_like_what_they_start_when_they_are_due(hass, trigger, reached):
    """@accept 4"""
    await helpers(hass, [{"triggers": [trigger], "actions": UNLOCK}])
    assert {e for e in HELPERS if asking.touched(hass, e)} == ({reached} if reached else set())

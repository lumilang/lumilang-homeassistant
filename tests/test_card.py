"""LumiLang screens as dashboard cards (HA-110): who sees what, who may press, and what asks first."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
from typing import Any

from homeassistant.auth.models import Group, User
from homeassistant.auth.permissions import PolicyPermissions
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang import asking, card, theme, tiles
from custom_components.lumilang.const import DOMAIN, SETPOINT_QUIET
from custom_components.lumilang.designs import DESIGNS

GLASS = {"w": 360, "h": 182}  # three of Home Assistant's rows, less the card's frame
BLIND = {"device_class": "blind", "supported_features": 15, "current_position": 40, "friendly_name": "Front blinds"}
SESSION = "card-0001"


@pytest.fixture
async def home(hass: HomeAssistant) -> HomeAssistant:
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("cover.front", "open", BLIND)
    hass.states.async_set("cover.garage", "closed", {**BLIND, "device_class": "garage", "friendly_name": "Garage door"})
    hass.states.async_set(
        "light.sofa", "on", {"supported_color_modes": ["brightness"], "brightness": 128, "friendly_name": "Sofa"}
    )
    hass.states.async_set("light.secret", "on", {"supported_color_modes": ["onoff"], "friendly_name": "Hidden lamp"})
    await hass.async_block_till_done()
    return hass


class Card:
    """One card over a real WebSocket connection."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.events: list[dict[str, Any]] = []
        self.early: list[dict[str, Any]] = []

    async def open(self, **what: Any) -> None:
        await self.client.send_json_auto_id(
            {"type": "lumilang/card/open", "session": SESSION, "glass": GLASS, "caps": ["mdi", "while"], **what}
        )
        assert (await self.client.receive_json())["success"]

    async def until(self, want: Any) -> dict[str, Any]:
        for _ in range(12):
            event = self.early.pop(0) if self.early else (await self.client.receive_json(timeout=5))["event"]
            self.events.append(event)
            if want(event):
                return event
        raise AssertionError(self.events)

    async def leaf(self, leaf: str) -> Any:
        return json.loads((await self.until(lambda e: e.get("leaf") == leaf))["payload"])

    async def send(self, **what: Any) -> None:
        await self.client.send_json_auto_id({"type": "lumilang/card/press", "session": SESSION, **what})
        while "event" in (got := await self.client.receive_json(timeout=5)):
            self.early.append(got["event"])
        assert got["success"], got

    async def press(self, verb: str, **more: Any) -> None:
        await self.send(payload=json.dumps({"doc": "x", "v": verb, **more}))

    async def yes(self, token: str) -> None:
        await self.send(confirm=token)


def limit(user: User, policy: dict[str, Any]) -> None:
    """The user is no admin and has only `policy`."""
    user.groups = [Group(name="limited", policy=policy, id="limited")]
    user.invalidate_cache()
    user.mock_policy = policy
    user._permissions = PolicyPermissions(policy, None)


async def test_a_blind_is_keys_and_a_slider(home: HomeAssistant, hass_ws_client: Any) -> None:
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.front"])
    doc, state = await c.leaf("dn/lumilang/doc"), await c.leaf("dn/lumilang/state")
    assert "card_blind_rail" in json.dumps(doc)
    assert state["t0.lvl"] == 40
    moved = async_mock_service(home, "cover", "open_cover")
    await c.press("t0.raise")
    await home.async_block_till_done()
    assert [call.data["entity_id"] for call in moved] == [["cover.front"]]
    assert moved[0].context.user_id  # the person's own, never the integration's


async def test_a_change_follows(home: HomeAssistant, hass_ws_client: Any) -> None:
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.front"])
    await c.leaf("dn/lumilang/state")
    home.states.async_set("cover.front", "open", {**BLIND, "current_position": 70})
    assert (await c.leaf("dn/lumilang/patch"))["t0.lvl"] == 70


async def test_what_opens_the_home_asks_once(home: HomeAssistant, hass_ws_client: Any) -> None:
    opened = async_mock_service(home, "cover", "open_cover")
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.garage"])
    await c.leaf("dn/lumilang/state")
    await c.press("t0.raise")
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert (asked["does"], asked["name"], asked["also"]) == ("open", "Garage door", [])
    assert not opened
    await c.yes("not-the-token")
    assert (await c.until(lambda e: "say" in e))["say"] == "too_late"
    await c.yes(asked["id"])  # a wrong answer ended the question
    assert (await c.until(lambda e: "say" in e))["say"] == "too_late"
    await home.async_block_till_done()
    await c.press("t0.raise")
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    await c.yes(asked["id"])
    await home.async_block_till_done()
    assert len(opened) == 1
    await c.yes(asked["id"])  # once
    assert (await c.until(lambda e: "say" in e))["say"] == "too_late"
    assert len(opened) == 1


async def test_a_late_yes_does_nothing(home: HomeAssistant, hass_ws_client: Any, monkeypatch: Any) -> None:
    opened = async_mock_service(home, "cover", "open_cover")
    monkeypatch.setattr(asking, "ASK_FOR", 0.05)
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.garage"])
    await c.leaf("dn/lumilang/state")
    await c.press("t0.raise")
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    await asyncio.sleep(0.2)
    await c.yes(asked["id"])
    assert (await c.until(lambda e: "say" in e))["say"] == "too_late"
    assert not opened


async def test_a_press_with_nobody_there_does_nothing(home: HomeAssistant, hass_ws_client: Any) -> None:
    opened = async_mock_service(home, "cover", "open_cover")
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.garage"])
    await c.leaf("dn/lumilang/state")
    await c.press("t0.raise")
    await c.until(lambda e: "confirm" in e)
    await c.client.close()
    await home.async_block_till_done()
    assert not opened and not home.data[card.CARDS]


async def test_a_value_the_person_may_not_read_is_never_sent(
    home: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": True}}})
    c = Card(await hass_ws_client(home))
    await c.open(ready="lights", entities=["light.sofa", "light.secret"])
    doc = await c.leaf("dn/lumilang/doc")
    state = await c.leaf("dn/lumilang/state")
    said = json.dumps(c.events) + json.dumps(doc) + json.dumps(state)
    assert "t0.on" in state and not any(k.startswith("t1.") for k in state)
    assert "Hidden lamp" not in said and "secret" not in said
    home.states.async_set("light.secret", "off", {"friendly_name": "Hidden lamp"})
    home.states.async_set("light.sofa", "off", {"supported_color_modes": ["brightness"], "friendly_name": "Sofa"})
    patch = await c.leaf("dn/lumilang/patch")
    assert patch["t0.on"] == 0 and not any(k.startswith("t1.") for k in patch)


async def test_who_may_only_look_is_told(home: HomeAssistant, hass_ws_client: Any, hass_admin_user: User) -> None:
    turned = async_mock_service(home, "light", "turn_off")
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": {"read": True}}}})
    c = Card(await hass_ws_client(home))
    await c.open(ready="lights", entities=["light.sofa"])
    await c.leaf("dn/lumilang/state")
    await c.press("t0.tap", value=0)
    said = await c.until(lambda e: "say" in e)
    assert said == {"say": "not_allowed", "with": {"name": "Sofa"}}
    assert not turned


async def test_a_device_that_is_gone_and_a_screen_that_is_gone(home: HomeAssistant, hass_ws_client: Any) -> None:
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.living_room_blinds"])
    assert (await c.until(lambda e: "gone" in e)) == {"gone": ["Living room blinds"], "all": True, "shows": []}
    d = Card(await hass_ws_client(home))
    await d.open(screen="nothing")
    assert (await d.until(lambda e: "deleted" in e))["deleted"]


async def test_one_card_per_session(home: HomeAssistant, hass_ws_client: Any) -> None:
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.front"])
    await c.leaf("dn/lumilang/state")
    await c.open(ready="lights", entities=["light.sofa"])
    await c.leaf("dn/lumilang/state")
    assert len(home.data[card.CARDS]) == 1


def test_every_ready_screen_is_plain_controls() -> None:
    for ready, (domain, most) in card.READY.items():
        spec = card.ready_spec(ready, [f"{domain}.x{i}" for i in range(5)] + ["lock.front"])
        shown = spec["pages"][0]["tiles"]
        assert len(shown) == most and all(t["entity"].startswith(f"{domain}.") for t in shown)
    assert {"card_blind", "card_blind_rail", "card_climate_modes", "card_media_volume"} <= set(tiles.COMPONENTS)


@pytest.mark.parametrize(
    ("card", "key", "text"),
    [
        ("#ffffff", "#e5e5e5", "#141414"),
        ("#1c1c1c", "#282828", "#e1e1e1"),
        ("#434c5e", "#4c566a", "#aab3c5"),
        ("#323a4a", "#e5e5e5", "#ffffff"),
    ],
)
def test_a_key_stands_out_from_its_card_and_its_text_reads(card, key, text):
    colors = theme.keyed(
        {"seed": "#0099cc", "mode": "dark", "colors": {"surface-1": card, "surface-2": key, "fg": text}}
    )
    now = colors["colors"]["surface-2"]
    assert theme._wcag(now, card) >= theme.KEY_CONTRAST
    assert theme._wcag(text, now) >= min(4.5, theme._wcag(text, card) * 0.7)


def test_a_compared_word_is_no_colour():
    """`mode == 'heat'` asks for the mode; only what a choice gives is a colour."""
    colours = {
        "seed": "#0099cc",
        "mode": "light",
        "colors": {t: "#141414" for t in (*theme.TINTED, "fg", "muted", "bg", "surface-1", "surface-2", "outline")},
    }
    colours["colors"]["on-accent"] = "#ffffff"
    said = "{mode=='heat' ? 'on-accent' : 'heat'!=mode ? 'fg' : 'heat'}"
    got = theme.apply({"root": {"type": "label", "style": {"color": said}}}, "ha", colours)["root"]["style"]["color"]
    assert "mode=='heat'" in got and "'heat'!=mode" in got and "'on-accent'" not in got and got.endswith("'}")


def _nodes(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [n for x in node for n in _nodes(x)]
    return [node, *(n for x in node.values() for n in _nodes(x))] if isinstance(node, dict) else []


async def _opened(home: HomeAssistant, client: Any, ready: str, entity: str) -> tuple[Card, dict[str, Any], Any]:
    c = Card(await client(home))
    await c.open(ready=ready, entities=[entity])
    return c, await c.leaf("dn/lumilang/doc"), await c.leaf("dn/lumilang/state")


async def test_a_name_opens_details_and_nothing_else(home: HomeAssistant, hass_ws_client: Any) -> None:
    """Only a key, a switch or a slider acts; what a panel opens in a sheet is Home Assistant's own dialog here."""
    looks = {"supported_color_modes": ["hs", "color_temp"], "brightness": 128, "friendly_name": "Colour"}
    home.states.async_set("light.colour", "on", looks)
    acted = [async_mock_service(home, *s.split(".")) for s in ("light.turn_on", "light.turn_off", "cover.open_cover")]
    for ready, entity in (("lights", "light.colour"), ("blinds", "cover.front")):
        c, doc, _ = await _opened(home, hass_ws_client, ready, entity)
        assert "layers" not in doc and '"sheet"' not in json.dumps(doc)
        head = next(n for n in _nodes(doc["components"]) if n.get("id") == "head")
        assert head["on"] == {"tap": "more"}
        await c.press("t0.more")
        assert (await c.until(lambda e: "more" in e))["more"] == entity
    assert not any(acted)


async def test_a_blinds_slider_fills_as_home_assistants(home: HomeAssistant, hass_ws_client: Any) -> None:
    """Filled as far as the blind is closed, so a drag to the right closes it."""
    _, doc, state = await _opened(home, hass_ws_client, "blinds", "cover.front")
    rail = next(n for n in _nodes(doc["components"]) if n.get("id") == "lvl")
    assert rail["drag"]["x"]["direction"] == "to-left" and "hi - lvl" in rail["children"][0]["width"]
    assert "{lvl >= hi ? 'low' : ''}" in rail["children"][0]["class"]  # a value beside a name, not the word "hi"
    assert state["t0.lvl"] == 40


async def test_a_thermostat_shows_no_made_up_target(home: HomeAssistant, hass_ws_client: Any) -> None:
    looks = {"hvac_modes": ["cool", "heat_cool", "heat", "off"], "current_temperature": 21.5, "min_temp": 7}
    looks |= {"max_temp": 30, "friendly_name": "Hall", "supported_features": 3, "temperature": None}
    home.states.async_set("climate.hall", "heat_cool", {**looks, "target_temp_low": 19, "target_temp_high": 23.5})
    c, doc, state = await _opened(home, hass_ws_client, "heating", "climate.hall")
    assert state["t0.one"] == 0 and state["t0.aim"].startswith("19") and state["t0.aim"].endswith("23.5 °C")
    keys = [n for n in _nodes(doc["components"]) if n.get("id") in ("down", "up")]
    assert len(keys) == 2 and all(n["hidden"] == "{one == 0}" for n in keys)
    # Off is always the first key, and grey when chosen.
    tile = next(n for n in _nodes(doc["root"]) if n.get("type") == "card_climate_modes")
    assert (tile["m0"], tile["has_off"]) == ("Off", 1)
    home.states.async_set("climate.hall", "heat", {**looks, "temperature": 20.5})
    patch = await c.leaf("dn/lumilang/patch")
    assert patch["t0.one"] == 1 and patch["t0.sp"] == 20.5


@pytest.mark.usefixtures("instant_setpoints")
async def test_a_thermostat_with_two_targets_has_keys_for_both(home: HomeAssistant, hass_ws_client: Any) -> None:
    """One that keeps a range is as easy to change as one with a single target."""
    looks = {"hvac_modes": ["heat_cool", "off"], "min_temp": 7, "max_temp": 35, "supported_features": 442}
    looks |= {"friendly_name": "Hall", "temperature": None, "target_temp_low": 20, "target_temp_high": 24}
    home.states.async_set("climate.hall", "heat_cool", looks)
    c, doc, state = await _opened(home, hass_ws_client, "heating", "climate.hall")
    assert (state["t0.two"], state["t0.low"], state["t0.high"]) == (1, 20, 24)
    keys = {n["id"]: n for n in _nodes(doc["components"]) if str(n.get("id")).startswith(("low_", "high_"))}
    assert set(keys) == {"low_down", "low_up", "high_down", "high_up"}
    sent = async_mock_service(home, "climate", "set_temperature")
    await c.press("t0.low", value=20.5)
    await home.async_block_till_done()
    await c.press("t0.high", value=23)
    await home.async_block_till_done()
    got = [(s.data["target_temp_low"], s.data["target_temp_high"]) for s in sent]
    assert got == [(20.5, 24), (20, 23)]
    home.states.async_set("climate.hall", "off", {**looks, "target_temp_low": None, "target_temp_high": None})
    assert (await c.leaf("dn/lumilang/patch"))["t0.two"] == 0


async def test_a_water_heater_with_both_ends_has_one_target(home: HomeAssistant, hass_ws_client: Any) -> None:
    """Its feature 2 is the operation mode, and no service of it sets a range."""
    looks = {"supported_features": 3, "min_temp": 40, "max_temp": 65, "temperature": 50, "friendly_name": "Boiler"}
    looks |= {"target_temp_low": 45, "target_temp_high": 55, "operation_list": ["eco", "off"]}
    home.states.async_set("water_heater.boiler", "eco", looks)
    tile = {"entity": "water_heater.boiler", "size": "2x2"}
    spec = {"header": "none", "theme": "ha", "pages": [{"layout": "grid", "tiles": [tile]}]}
    made = await home.data[DESIGNS].async_create({"name": "T", "spec": spec})
    c = Card(await hass_ws_client(home))
    await c.open(screen=made.get("id") or made["design_id"])
    state = await c.leaf("dn/lumilang/state")
    assert (state["t0.two"], state["t0.sp"]) == (0, 50)


async def test_a_narrow_card_cuts_no_number_of_a_range(home: HomeAssistant, hass_ws_client: Any) -> None:
    looks = {"hvac_modes": ["off", "heat", "cool", "heat_cool"], "min_temp": 7, "max_temp": 35, "supported_features": 2}
    looks |= {"friendly_name": "Hall", "temperature": None, "target_temp_low": 20, "target_temp_high": 24}
    home.states.async_set("climate.hall", "heat_cool", looks)
    for w, narrow, modes in ((360, 0, 4), (264, 1, 2)):
        c = Card(await hass_ws_client(home))
        await c.open(ready="heating", entities=["climate.hall"], glass={"w": w, "h": 182})
        doc = await c.leaf("dn/lumilang/doc")
        tile = next(n for n in _nodes(doc["root"]) if n.get("type") == "card_climate_modes")
        assert (tile["narrow"], tile["modes"]) == (narrow, modes), w
    key = next(n for n in _nodes(doc["components"]) if n.get("id") == "ends")
    assert key["on"] == {"tap": "more"} and (await c.leaf("dn/lumilang/state"))["t0.aim"] == "20–24 °C"


async def test_more_modes_than_keys_leads_to_all(home: HomeAssistant, hass_ws_client: Any) -> None:
    modes = ["off", "heat", "cool", "heat_cool", "dry", "fan_only"]
    looks = {"hvac_modes": modes, "min_temp": 7, "max_temp": 35, "supported_features": 1, "temperature": 20}
    home.states.async_set("climate.hall", "heat", looks)
    c, doc, _ = await _opened(home, hass_ws_client, "heating", "climate.hall")
    tile = next(n for n in _nodes(doc["root"]) if n.get("type") == "card_climate_modes")
    assert (tile["modes"], tile["more"]) == (3, 1)
    assert next(n for n in _nodes(doc["components"]) if n.get("id") == "modes")["on"] == {"tap": "more"}
    await c.press("t0.more")
    assert (await c.until(lambda e: "more" in e))["more"] == "climate.hall"


async def test_the_card_is_told_which_devices_it_shows(
    home: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    """What a screen reader hears follows them, so none may be missing and none the person may not read is named."""
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": True}}})
    c = Card(await hass_ws_client(home))
    await c.open(ready="lights", entities=["light.sofa", "light.secret"])
    assert (await c.until(lambda e: "shows" in e))["shows"] == ["light.sofa"]


async def test_todays_energy_is_read_by_who_may_read_its_meters(
    home: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    from homeassistant.components.energy.data import async_get_manager

    from .test_card_press import NODE, screen

    manager = await async_get_manager(home)
    source = {"type": "solar", "stat_energy_from": "sensor.sun", "config_entry_solar_forecast": None}
    await manager.async_update({"energy_sources": [source]})
    home.states.async_set("sensor.sun", "4", {"device_class": "energy", "unit_of_measurement": "kWh"})
    node = {**NODE, "children": [{"type": "label", "text": "{sun}"}]}
    design = await screen(home, [], {"sun": {"energy": "zone.home", "part": "solar"}}, node)

    async def hidden() -> bool:
        c = Card(await hass_ws_client(home))
        await c.open(screen=design)
        await c.leaf("dn/lumilang/state")
        session = next(iter(home.data[card.CARDS].values()))
        return bool(session.hidden) if hasattr(session, "hidden") else "sun" not in str(c.events[-1])

    limit(hass_admin_user, {"entities": {"entity_ids": {"zone.home": True}}})
    assert await hidden()
    limit(hass_admin_user, {"entities": {"entity_ids": {"zone.home": True, "sensor.sun": True}}})
    assert not await hidden()


def test_a_lamps_colour_is_the_themes_own_in_light_mode() -> None:
    """Home Assistant's amber on white, not a brown made of it; words keep the contrast words need."""
    look = theme.keyed(
        {
            "seed": "#0099cc",
            "mode": "light",
            "colors": {
                **{t: "#ffc107" for t in theme.TINTED},
                **{t: "#ffffff" for t in ("bg", "surface-1", "on-accent")},
                **{"fg": "#141414", "muted": "#5e5e5e", "surface-2": "#e5e5e5", "outline": "#e0e0e0"},
            },
        }
    )
    node = {"type": "label", "style": {"color": "light", "background-color": "light"}}
    style = theme.apply({"root": node}, "ha", look)["root"]["style"]
    assert style["background-color"] == "#ffc107" and theme._wcag(style["color"], "#ffffff") >= 3


async def test_quick_taps_on_a_cards_thermostat_make_two_calls(home: HomeAssistant, hass_ws_client: Any) -> None:
    """@req HA-201: the card's + and - too make two calls, the last with the last value."""
    looks = {"hvac_modes": ["heat", "off"], "min_temp": 7, "max_temp": 35, "supported_features": 1}
    home.states.async_set("climate.hall", "heat", {**looks, "friendly_name": "Hall", "temperature": 20})
    c, _doc, _state = await _opened(home, hass_ws_client, "heating", "climate.hall")
    sent = async_mock_service(home, "climate", "set_temperature")
    for value in (20.5, 21, 21.5):
        await c.press("t0.sp", value=value)
    await home.async_block_till_done()
    assert [s.data["temperature"] for s in sent] == [20.5]  # the first at once
    async_fire_time_changed(home, dt_util.utcnow() + timedelta(seconds=SETPOINT_QUIET + 0.1))
    await home.async_block_till_done()
    assert [s.data["temperature"] for s in sent] == [20.5, 21.5]

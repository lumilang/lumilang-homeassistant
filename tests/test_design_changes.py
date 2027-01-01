"""HA-312: what a save changed, in the history, and a panel whose glass nobody knows."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import display as displays
from custom_components.lumilang.const import CONF_ANNOUNCE, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN
from custom_components.lumilang.designs import DesignStore

from .conftest import ANNOUNCE

LAMP, COFFEE, FAN = ({"entity": e} for e in ("light.lamp", "switch.coffee", "fan.hall"))


def spec(*tiles: dict, **more) -> dict:
    return {"spec": {"pages": [{"tiles": list(tiles)}], **more}}


@pytest.mark.parametrize(
    ("edit", "said"),
    [
        (spec(LAMP, COFFEE, FAN | {"name": "Fan"}), [{"what": "renamed", "n": 1, "name": "fan.hall"}]),
        (spec(FAN, LAMP, COFFEE), [{"what": "moved", "n": 1, "name": "fan.hall"}]),
        (spec(LAMP, COFFEE | {"at": [1, 1]}, FAN), [{"what": "moved", "n": 1, "name": "switch.coffee"}]),
        (spec(LAMP), [{"what": "removed", "n": 2, "name": "switch.coffee"}]),
        (spec(LAMP, COFFEE, FAN, LAMP), [{"what": "added", "n": 1, "name": "Lamp"}]),
        (spec(LAMP | {"size": "2x1"}, COFFEE, FAN), [{"what": "changed", "n": 1, "name": "Lamp"}]),
        (spec(LAMP, COFFEE, FAN, layout="scroll", theme="ha_dark"), [{"what": "layout"}, {"what": "colours"}]),
        ({"name": "Hall"}, [{"what": "design_name"}]),
        ({"board": "esp32_8048s070c"}, [{"what": "size"}]),
    ],
)
async def test_the_history_says_what_a_save_changed(hass, edit, said):  # @req HA-312
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen", "board": "dlc35010r", **spec(LAMP, COFFEE, FAN)})
    await store.async_update(made["id"], edit)
    newest, oldest = (await store.async_history(made["id"]))["versions"]
    assert newest["changes"] == said and "changes" not in oldest


def test_a_glass_nobody_knows_is_not_guessed():  # @req HA-312
    assert displays.known({}, None) is None and displays.resolve({}) == displays.DEFAULT
    assert displays.known({"board": "dlc35010r"}, None).w == 480


@pytest.mark.parametrize("glass", [ANNOUNCE["display"], None])
async def test_the_panels_list_gives_no_size_it_does_not_know(hass, mqtt_mock, hass_ws_client, glass):  # @req HA-312
    told = {"id": ANNOUNCE["id"], "name": "Wall", **({"display": glass} if glass else {})}
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ANNOUNCE["id"],
        data={CONF_PANEL_ID: ANNOUNCE["id"], CONF_TRANSPORT: "ha_mqtt", CONF_ANNOUNCE: told},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "lumilang/panels/list"})
    (panel,) = (await ws.receive_json())["result"]["panels"]
    assert (panel["display"] or {}).get("w") == (glass["w"] if glass else None)

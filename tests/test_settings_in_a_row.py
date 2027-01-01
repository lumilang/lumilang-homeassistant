"""Any two of a panel's settings, set one right after the other or together: the panel ends up with both."""

from __future__ import annotations

import asyncio
from itertools import permutations
import json

import pytest

from custom_components.lumilang import control

from .conftest import fire, published

# What a person or an automation sets: the service, its value, and what the panel then has.
SETTINGS = {
    "brightness": ("number.kitchen_panel_brightness", {"value": 40}),
    "dim": ("number.kitchen_panel_dim_after", {"value": 2}),
    "off": ("number.kitchen_panel_off_after", {"value": 10}),
    "rotation": ("select.kitchen_panel_rotation", {"option": "90"}),
    "method": ("select.kitchen_panel_rotation_method", {"option": "cpu"}),
    "next": ("switch.kitchen_panel_wake_by_next", {}),
    "act": ("switch.kitchen_panel_wake_by_act", {}),
}
BEFORE = {"brightness": 80, "dim": 60, "off": 180, "rotation": 0, "method": "auto", "next": True, "act": True}
AFTER = {"brightness": 40, "dim": 120, "off": 600, "rotation": 90, "method": "cpu", "next": False, "act": False}
SERVICE = {"number": "set_value", "select": "select_option", "switch": "turn_off"}


class _Panel:
    """Takes every message in order and answers on the control channel; reports nothing else. It keeps a turn at once,
    where a real panel first asks at the glass: this is about what Home Assistant sends."""

    def __init__(self, hass, mqtt_mock) -> None:
        self.hass, self.mqtt, self.has = hass, mqtt_mock, dict(BEFORE)

    def _answer(self, tag: str, verb: str, said: dict) -> None:
        fire(self.hass, "up/ctrl", f"@@BEGIN {tag}\n@@{verb} {json.dumps(said)}\n@@DONE {tag}")

    def _line(self, line: str) -> None:
        tag, verb, *words = line.split(" ")
        if verb == "DISPLAY" and words[0] == "TIMEOUT":
            self.has |= {"dim": int(words[1]), "off": int(words[2])}
            said = {"state": "active", "dim_s": self.has["dim"], "off_s": self.has["off"], "held_s": 0, "result": "ok"}
            self._answer(tag[1:], verb, said)
        elif verb == "ROTATE":
            for word in words:
                self.has |= {"rotation": int(word)} if word.isdigit() else {"method": word}
            self._answer(tag[1:], verb, {"rotation": self.has["rotation"], "by": "cpu", "result": "ESP_OK"})

    async def run(self) -> None:
        seen = {"dn/ctrl": 0, "dn/brightness": 0, "dn/config/power": 0}
        while True:
            await asyncio.sleep(0)
            for leaf, n in seen.items():
                new = published(self.mqtt, leaf)[n:]
                seen[leaf] += len(new)
                for payload, _retained in new:
                    if leaf == "dn/ctrl":
                        self._line(payload)
                    elif leaf == "dn/brightness":
                        self.has["brightness"] = int(payload)
                    else:
                        off = json.loads(payload)["wake_off"]
                        self.has |= {name: name not in off for name in ("next", "act")}


@pytest.mark.parametrize("together", [False, True], ids=["in_a_row", "together"])
@pytest.mark.parametrize(("first", "second"), list(permutations(SETTINGS, 2)))
async def test_two_settings_both_reach_the_panel(
    hass, mqtt_mock, entry, announce, monkeypatch, first, second, together
):  # @req HA-131, HA-89, HA-87, HA-130
    """The second comes before the panel has reported the first."""
    monkeypatch.setattr(control, "ANSWER_WITHIN", 1)
    data = {**entry.data, "announce": {**announce, "brightness": True}}
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data=data)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/brightness", "80", retain=True)
    fire(hass, "up/health", {"version": "0.1.2", "up_ms": 5000, "present": "active", "timeouts": [60, 180, 0]}, True)
    display = {"rotation": 0, "rotate_by": "cpu", "rotate_set": "auto", "rotate_modes": "auto,controller,cpu"}
    fire(hass, "up/device", {"v": 1, "display": display}, retain=True)
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": 900, "wake_allowed": ["next", "act"]}, retain=True)
    await hass.async_block_till_done()
    publish = mqtt_mock.async_publish.side_effect

    async def slow(*args, **kwargs):
        """A broker takes its time, so that calls made together do meet."""
        for _ in range(3):
            await asyncio.sleep(0)
        return await publish(*args, **kwargs) if publish else None

    mqtt_mock.async_publish.side_effect = slow
    panel = _Panel(hass, mqtt_mock)
    running = asyncio.create_task(panel.run())

    def calls():
        for name in (first, second):
            entity_id, value = SETTINGS[name]
            domain = entity_id.split(".")[0]
            yield hass.services.async_call(domain, SERVICE[domain], {"entity_id": entity_id, **value}, blocking=True)

    try:
        if together:
            await asyncio.gather(*calls())
        else:
            for call in calls():
                await call
        for _ in range(5):
            await asyncio.sleep(0)
    finally:
        running.cancel()
        mqtt_mock.async_publish.side_effect = publish
    assert panel.has == BEFORE | {name: AFTER[name] for name in (first, second)}

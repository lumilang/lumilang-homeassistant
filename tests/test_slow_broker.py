"""Behind a slow broker a panel's changes leave at once; its whole state is sent one at a time, the newest waiting."""

from __future__ import annotations

import asyncio
import json

from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.const import PATCH_DEBOUNCE
from custom_components.lumilang.transport import HaMqttTransport

from .conftest import published

SPEC = {"tiles": [{"entity": "light.a", "size": "2x2"}]}


class Slow:
    """A broker that answers a retained state only once `free` is set."""

    def __init__(self, hass, mqtt_mock, freezer, monkeypatch) -> None:
        self.hass, self.mqtt, self.freezer = hass, mqtt_mock, freezer
        self.free, self.asked, self.ends = asyncio.Event(), [], None
        self.before = {leaf: len(published(mqtt_mock, f"dn/lumilang/{leaf}")) for leaf in ("patch", "state")}
        real = HaMqttTransport.async_publish

        async def publish(transport, topic, payload, retain=False, qos=1):
            if topic.endswith("dn/lumilang/state") and not self.free.is_set():
                self.asked.append(json.loads(payload))
                await self.free.wait()
                if self.ends is not None:
                    raise self.ends
            await real(transport, topic, payload, retain, qos)

        monkeypatch.setattr(HaMqttTransport, "async_publish", publish)

    def sent(self, leaf: str) -> list[dict]:
        return [json.loads(p) for p, _ in published(self.mqtt, f"dn/lumilang/{leaf}")[self.before[leaf] :]]

    async def turn(self) -> None:
        for _ in range(8):
            await asyncio.sleep(0)

    async def wait(self) -> None:
        await self.turn()
        self.freezer.tick(PATCH_DEBOUNCE + 0.05)
        async_fire_time_changed(self.hass)
        await self.turn()

    async def level(self, percent: int) -> None:
        light(self.hass, percent)
        await self.wait()

    async def answer(self) -> None:
        self.free.set()
        await self.wait()
        await self.hass.async_block_till_done()


def light(hass, percent: int) -> None:
    attributes = {"brightness": round(percent * 2.55), "supported_color_modes": ["brightness"]}
    hass.states.async_set("light.a", "on", attributes)


@pytest.fixture
async def slow(hass, mqtt_mock, panel_entry, freezer, monkeypatch) -> Slow:
    light(hass, 100)
    await panel_entry.runtime_data.async_show_spec(SPEC)
    await hass.async_block_till_done()
    return Slow(hass, mqtt_mock, freezer, monkeypatch)


@pytest.mark.parametrize("ends", [None, HomeAssistantError("No answer from the broker."), asyncio.CancelledError()])
async def test_changes_leave_at_once_and_one_state_waits(slow, ends):  # @req HA-95
    for percent in (10, 20, 30, 40, 50):
        await slow.level(percent)
    assert [p["t0.lvl"] for p in slow.sent("patch")] == [10, 20, 30, 40, 50]
    assert [s["t0.lvl"] for s in slow.asked] == [10]
    slow.ends = ends
    await slow.answer()
    if isinstance(ends, asyncio.CancelledError):  # its task ended: the next change sends the state again
        await slow.level(60)
        await slow.hass.async_block_till_done()
    newest = slow.sent("patch")[-1]
    assert slow.sent("state")[-1]["t0.lvl"] == newest["t0.lvl"]
    assert len(slow.sent("state")) == (2 if ends is None else 1)


async def test_a_state_carries_the_revision_of_the_changes_in_it(slow, panel_entry, monkeypatch):  # @req HA-95
    """So a panel never takes an older state over a newer change: it has the change with that revision already."""
    monkeypatch.setattr(type(panel_entry.runtime_data), "stamped", True)
    for percent in (10, 20, 30):
        await slow.level(percent)
    await slow.answer()
    patches, states = slow.sent("patch"), slow.sent("state")
    of = {p["~r"]: p["t0.lvl"] for p in patches}
    assert list(of) == sorted(of) and [of[s["~r"]] for s in states] == [s["t0.lvl"] for s in states] == [10, 30]


async def test_a_value_set_by_an_automation_is_not_replaced_by_one_still_waiting(slow, panel_entry):  # @req HA-95
    light(slow.hass, 10)
    await slow.turn()  # bound, and waiting for the debounce
    await panel_entry.runtime_data.async_patch({"t0.lvl": 77})
    await slow.wait()
    await slow.answer()
    assert [p["t0.lvl"] for p in slow.sent("patch") if "t0.lvl" in p] == [77]
    assert slow.sent("state")[-1]["t0.lvl"] == 77


async def test_an_unload_during_a_send_sends_nothing_after_it(slow, panel_entry):  # @req HA-95
    await slow.level(10)
    await slow.level(20)
    await slow.hass.config_entries.async_unload(panel_entry.entry_id)
    await slow.answer()
    assert [s["t0.lvl"] for s in slow.sent("state")] == [10]


async def test_a_new_screen_during_a_send_ends_with_its_own_state(slow, panel_entry):  # @req HA-95
    await slow.level(10)
    await slow.level(20)
    slow.hass.states.async_set("switch.b", "on")
    shown = slow.hass.async_create_task(panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "switch.b"}]}))
    await slow.turn()
    await slow.answer()
    await shown
    last = slow.sent("state")[-1]
    assert "t0.lvl" not in last and last["t0.on"] == 1
    assert json.loads(panel_entry.runtime_data.sent["dn/lumilang/state"]) == last

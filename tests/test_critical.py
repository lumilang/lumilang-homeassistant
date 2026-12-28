"""HA-147: a screen an assistant drew operates no critical device unless a person allowed it in Home Assistant."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.lumilang import asking
from custom_components.lumilang.const import EVENT_ASSISTANT_EMIT, EVENT_EMIT
from custom_components.lumilang.files import FILES

from .test_claim import C
from .test_controls import calls, entry_of, home, keep, press, ran, screen, tap  # noqa: F401
from .test_relay import cloud, ok, ws  # noqa: F401 - the fixtures

SCRIPT = {"script": {"night": {"sequence": [{"action": "lock.unlock", "target": {"entity_id": "lock.front_1"}}]}}}


@pytest.fixture
def asked(monkeypatch):
    """Every question put on the panel; each is answered yes, so only the block itself can keep a call from running."""
    put: list[str] = []

    async def yes(_self, words) -> bool:
        put.append(words.name)
        return True

    monkeypatch.setattr(asking.Asks, "_async_put", yes)
    monkeypatch.setattr(asking, "SETTLE", 0.0)
    return put


async def shown(ws, hass, cloud, panel_entry, *names: str, allow: bool = False):
    entry = await entry_of(ws, cloud, screen(*[press(n, f"b{i}") for i, n in enumerate(names)]))
    _, file = await keep(ws, entry["entry_id"], allow=allow)
    await panel_entry.runtime_data.async_show_file(file)
    return entry, file


@pytest.mark.parametrize(
    "name", ["lock.front_1.unlock", "cover.garage_1.open", "cover.skylight.position.50", "cover.everything.open"]
)
async def test_a_critical_button_not_allowed_runs_nothing_and_asks_nothing(
    ws, hass, cloud, panel_entry, home, calls, asked, name
):
    _, file = await shown(ws, hass, cloud, panel_entry, name, "light.sofa.toggle")
    await tap(hass, name)
    assert not ran(calls) and not asked
    assert list(hass.data[FILES].screens[file].sidecar["claim"]["controls"]) == ["light.sofa.toggle"]
    await tap(hass, "light.sofa.toggle")  # the rest of the screen works
    assert [service for service, _ in ran(calls)] == ["light.toggle"]


async def test_the_review_names_the_critical_devices_and_only_those_can_be_allowed(ws, hass, cloud, home, calls):
    hass.states.async_set("siren.roof", "off")
    hass.services.async_register("siren", "turn_on", lambda call: None)
    document = screen(press("lock.front_1.unlock", "a"), press("light.sofa.toggle", "b"))
    entry = await entry_of(ws, cloud, document)
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    assert [c["entity_id"] for c in review["critical"]] == ["lock.front_1"]
    made = await ok(
        ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="K", allow=["siren.roof", "lock.other"]
    )
    kept = hass.data[FILES].screens[made["files"][0]["file"]].sidecar["claim"]
    assert kept["critical"] == [] and list(kept["controls"]) == ["light.sofa.toggle"]


async def test_a_script_that_opens_the_door_is_critical(ws, hass, cloud, panel_entry, home, calls, asked):
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "script", SCRIPT)
    await hass.async_block_till_done()
    entry, _ = await shown(ws, hass, cloud, panel_entry, "script.night.run")
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    assert [c["entity_id"] for c in review["critical"]] == ["lock.front_1"]
    await tap(hass, "script.night.run")
    assert not ran(calls) and not asked


async def test_a_device_that_becomes_critical_after_keeping_stops_running(
    ws, hass, cloud, panel_entry, home, calls, asked
):
    await shown(ws, hass, cloud, panel_entry, "light.sofa.toggle", "cover.window_blind.open")
    await tap(hass, "cover.window_blind.open")
    assert [service for service, _ in ran(calls)] == ["cover.open_cover"]
    calls.clear()
    hass.states.async_set("cover.window_blind", "closed", {"supported_features": 15, "device_class": "door"})
    await tap(hass, "cover.window_blind.open")
    assert not ran(calls) and not asked


async def test_an_allowed_device_still_asks_at_every_use(ws, hass, cloud, panel_entry, home, calls, asked):
    await shown(ws, hass, cloud, panel_entry, "lock.front_1.unlock", allow=True)
    await tap(hass, "lock.front_1.unlock")
    await tap(hass, "lock.front_1.unlock")
    assert len(asked) == 2 and len(ran(calls)) == 2


async def test_a_tap_on_a_drawn_screen_reaches_no_automation_made_for_a_panels_taps(
    ws, hass, cloud, panel_entry, home, calls, asked
):
    usual, drawn = async_capture_events(hass, EVENT_EMIT), async_capture_events(hass, EVENT_ASSISTANT_EMIT)
    await shown(ws, hass, cloud, panel_entry, "light.sofa.toggle", "open_the_door")
    for verb in ("light.sofa.toggle", "open_the_door"):
        await tap(hass, verb)
    assert not usual and [e.data["verb"] for e in drawn] == ["light.sofa.toggle", "open_the_door"]
    entity = next(e for e in hass.states.async_entity_ids("event") if e.endswith("_emit"))
    assert hass.states.get(entity).state == "unknown"  # nor the panel's event entity

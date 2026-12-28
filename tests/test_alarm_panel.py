"""The alarm panel (display-fleet HA-74): its state and who changed it as texts, the 2x2 tile, and the keys that arm
and disarm only where asked to and never with a code."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang import alarm_panel, display as displays
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.panel import ACTIONS_SCHEMA, action_scripts
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec
from custom_components.lumilang.tiles import COMPONENTS, TEXTS, Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "alarm_control_panel.shed.2x2.json"
NOW = datetime(2026, 10, 9, 12, 20, tzinfo=UTC)
EID = "alarm_control_panel.shed"
GLASSES = [
    displays.Display(480, 320, 165, nodes=200),
    displays.Display(800, 480, 133, nodes=200),
    displays.Display(320, 240, 167),
    displays.Display(466, 466, 326, "round", nodes=200),
    displays.Display(400, 300, 119, color="bwr"),
]


def _alarm(**attrs):
    return {EID: Entity(EID, "Shed", attributes={"friendly_name": "Shed", **attrs})}


def _compile(entities, glass=GLASSES[0], **tile):
    ctx = type(CTX)(CTX.entities | entities, CTX.translations, CTX.temp_unit)
    return compile_spec({"tiles": [{"entity": EID, "size": "2x2", "features": ["status"], **tile}]}, glass, ctx)


def _bindings(hass, parts=alarm_panel.PARTS):
    return parse_bindings(hass, {f"a.{p}": {"alarm": EID, "part": p} for p in parts})


async def test_the_state_is_in_homes_words_and_the_changer_is_read_with_a_dash_for_none(hass):  # @req HA-74
    hass.states.async_set(EID, "armed_away", {"changed_by": "Anna"})
    bs = BindingSet(hass, _bindings(hass), lambda _d: None)
    assert bs.async_start()["a.state"] == "–"  # the declared default, at once
    await hass.async_block_till_done()
    assert bs.values == {"a.state": "Armed away", "a.by": "Anna"}
    hass.states.async_set(EID, "disarmed", {})
    await hass.async_block_till_done()
    assert bs.values == {"a.state": "Disarmed", "a.by": "–"}
    bs.async_stop()


@pytest.mark.parametrize("state", [None, "unavailable", "unknown"])
async def test_a_panel_that_is_gone_or_has_no_state_reads_it_in_home_assistants_words(hass, state):  # @req HA-74
    if state:
        hass.states.async_set(EID, state, {"changed_by": "Anna"})
    bs = BindingSet(hass, _bindings(hass), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert bs.values == {"a.state": TEXTS["not_found" if state is None else state], "a.by": "–"}
    bs.async_stop()


async def test_a_state_event_reads_at_once_and_the_interval_catches_a_missed_one(hass, freezer):  # @req HA-74
    freezer.move_to(NOW)
    hass.states.async_set(EID, "disarmed")
    seen = []
    bs = BindingSet(hass, _bindings(hass, ("state",)), seen.append)
    bs.async_start()
    await hass.async_block_till_done()
    for state in ("arming", "armed_home", "triggered"):  # three events inside a second: three reads
        hass.states.async_set(EID, state)
        await hass.async_block_till_done()
    assert [d["a.state"] for d in seen] == ["Disarmed", "Arming", "Armed home", "Triggered"]
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-74
    with pytest.raises(vol.Invalid, match="an alarm panel takes no options, not count"):
        parse_bindings(None, {"a.x": {"alarm": EID, "count": 2}})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"a.x": {"alarm": "light.kitchen"}})
    with pytest.raises(vol.Invalid, match=r"a alarm has no part 'first'"):
        parse_bindings(None, {"a.x": {"alarm": EID, "part": "first"}})


@pytest.mark.parametrize("glass", GLASSES)
def test_a_panels_2x2_tile_reads_two_texts_and_a_tone_and_has_no_key_unless_asked(glass):  # @req HA-74
    screen = _compile(_alarm(), glass)
    _ok(screen)
    assert '"type": "alarm_card"' in json.dumps(screen["document"]["root"])
    assert set(screen["bindings"]) == {"t0.state", "t0.by", "t0.tone"} and not screen["actions"]
    assert "alarm_arm" not in json.dumps(screen) and "alarm_disarm" not in json.dumps(screen)


@pytest.mark.parametrize("glass", GLASSES)
def test_write_true_draws_keys_for_an_alarm_with_no_code_and_never_a_code_field(glass):  # @req HA-74
    screen = _compile(_alarm(supported_features=3), glass, write=True)
    _ok(screen)
    verbs = {k for k in screen["actions"]}
    assert verbs == ({"t0.arm_home", "t0.arm_away", "t0.disarm"} if glass.touch else set())
    assert "code" not in json.dumps(screen["actions"]) and "data" not in json.dumps(screen["actions"])


def test_the_keys_are_the_ones_the_panel_supports_and_disarm_always():  # @req HA-74
    screen = _compile(_alarm(supported_features=2), write=True)
    assert set(screen["actions"]) == {"t0.arm_away", "t0.disarm"}
    inst = next(c for c in json.dumps(screen["document"]).split('"type": "alarm_card_keys"')[1:2])
    assert '"no_arm_home": 1' in inst and '"no_arm_away": 0' in inst


def test_an_alarm_that_asks_for_a_code_gets_a_line_and_no_key_and_no_call():  # @req HA-74
    screen = _compile(_alarm(code_format="number", supported_features=3), write=True)
    _ok(screen)
    assert not screen["actions"] and TEXTS["alarm_code"] in json.dumps(screen["document"])
    assert "alarm_card_keys" not in json.dumps(screen["document"])


def test_a_glass_without_touch_or_a_tile_with_its_tap_off_has_no_key_even_when_asked():  # @req HA-74
    assert not _compile(_alarm(), GLASSES[4].__class__(400, 300, 119, touch=False, color="bwr"), write=True)["actions"]
    assert not _compile(_alarm(), tap="none", write=True)["actions"]


def test_write_is_a_switch_and_nothing_else():  # @req HA-74
    SPEC_SCHEMA({"tiles": [{"entity": EID, "size": "2x2", "write": True}]})
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": EID, "size": "2x2", "write": "yes please"}]})


async def _press(hass, screen, verb, state):
    """What the verb's action asked of the alarm panel, with the panel in `state`."""
    asked = []

    async def record(call):
        asked.append((call.service, dict(call.data)))

    for service in ("alarm_arm_home", "alarm_arm_away", "alarm_disarm"):
        hass.services.async_register("alarm_control_panel", service, record)
    hass.states.async_set(EID, state)
    run = action_scripts(hass, ACTIONS_SCHEMA(screen["actions"]), "test")[f"t0.{verb}"]
    await run.async_run({})
    await hass.async_block_till_done()
    return asked


async def test_a_key_calls_its_service_with_no_code_and_a_key_for_the_state_it_is_in_calls_nothing(hass):  # @req HA-74
    screen = _compile(_alarm(supported_features=3), write=True)
    assert await _press(hass, screen, "arm_home", "disarmed") == [("alarm_arm_home", {"entity_id": [EID]})]
    assert await _press(hass, screen, "arm_away", "armed_home") == [("alarm_arm_away", {"entity_id": [EID]})]
    assert await _press(hass, screen, "disarm", "armed_away") == [("alarm_disarm", {"entity_id": [EID]})]
    assert await _press(hass, screen, "arm_home", "armed_home") == []
    assert await _press(hass, screen, "disarm", "disarmed") == []


def test_every_keys_verb_is_declared_by_the_document():  # @req HA-74
    from custom_components.lumilang.lumilang import declared_verbs

    screen = _compile(_alarm(supported_features=3), write=True)
    verbs = declared_verbs(screen["document"])
    assert verbs is not None and set(screen["actions"]) <= verbs


def test_alarm_golden():
    """The 3.5" 2x2 tile with its keys; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    screen = _compile(_alarm(supported_features=3), write=True)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


def test_a_2x2_alarm_keeps_its_keypad_tile_until_the_state_card_is_asked_for():  # @req HA-74
    ctx = type(CTX)(CTX.entities | _alarm(code_format="number"), CTX.translations, CTX.temp_unit)
    screen = compile_spec({"tiles": [{"entity": EID, "size": "2x2"}]}, GLASSES[0], ctx)
    assert "alarm_card" not in json.dumps(screen["document"]) and "t0.state" not in screen["bindings"]


def test_the_who_changed_it_line_is_gone_when_nobody_is_named():
    """ "Changed by -" (a dash) says nothing: the line is hidden while `by` is the dash, shown once a name is there."""
    by_row = COMPONENTS["alarm_card"]["root"]["children"][1]
    assert by_row["children"][1]["text"] == "{by}"
    assert by_row["hidden"] == "{lean > 0 || by == '–'}"

"""#55: what only a sender reads (`ticks`, `needle`, `scale`, library parts) is written out on every way to a panel.

The documents are lumilang-engine's own examples: a clock face, an espresso machine, a gauge and an instrument made of
library parts. A panel that gets one as it is written draws a dial without hands, or a grey box. @req HA-101
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import write_out
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR
from custom_components.lumilang.lumilang import NODE_TYPES, LumiLangError, parse_document, state_keys
from custom_components.lumilang.write_out import async_write_out, needs_writing

from .conftest import published
from .fake_store import ITEM, VERSION
from .test_ai import ai, call as assistant  # noqa: F401 - the assistant's fixture

DOCUMENTS = {
    path.name.removesuffix(".lumi.json"): path.read_text()
    for path in sorted((Path(__file__).parent / "fixtures" / "write_out").glob("*.lumi.json"))
}
CLOCK = json.loads(DOCUMENTS["clock-face"])
SCALE = {"type": "scale", "id": "gauge", "width": 200, "height": 200, "scale-ticks": 11, "min": 0, "max": 100}
UNKNOWN = {"lumilang": 1, "id": "odd", "use": {"std": "std@99"}, "root": {"type": "std.scale_dial"}}
REASON = "std 99.x is not available"


def _nodes(value) -> list[dict]:
    """Every node of a document, wherever it stands."""
    if isinstance(value, list):
        return [node for item in value for node in _nodes(item)]
    if not isinstance(value, dict):
        return []
    return ([value] if isinstance(value.get("type"), str) else []) + [n for x in value.values() for n in _nodes(x)]


def _drawable(document: dict) -> None:
    """What a panel is sent holds only what its engine reads."""
    known = NODE_TYPES - {"scale"} | set(document.get("components") or {})
    assert "use" not in document and not needs_writing(document)
    assert {node["type"] for node in _nodes(document.get("root"))} <= known


def _sent(mqtt_mock) -> dict:
    return json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])


async def _previewed(mqtt_mock) -> dict:
    """The document of a preview, which goes out after its answer (the first write-out loads the script)."""
    for _ in range(1000):
        if published(mqtt_mock, "dn/lumilang/doc"):
            break
        await asyncio.sleep(0.01)
    return _sent(mqtt_mock)


async def _saved(hass, name: str, text: str) -> None:
    path = Path(hass.config.path(*SCREENS_DIR), name)
    await hass.async_add_executor_job(lambda: path.parent.mkdir(parents=True, exist_ok=True))
    await hass.async_add_executor_job(path.write_text, text)
    await hass.data[FILES].async_poll()
    await hass.async_block_till_done()


async def _repair(hass) -> str:
    """The one file repair's reason; a document that is written out is checked beside the poll."""
    for _ in range(1000):
        if _repairs(hass):
            break
        await asyncio.sleep(0.01)
    (error,) = _repairs(hass).values()
    return error


def _repairs(hass) -> dict[str, str]:
    return {
        key: issue.translation_placeholders["error"]
        for (domain, key), issue in ir.async_get(hass).issues.items()
        if domain == DOMAIN and key.startswith("file_broken")
    }


@pytest.mark.parametrize("name", DOCUMENTS)
async def test_a_users_own_file_reaches_the_panel_written_out(hass, mqtt_mock, panel_entry, name):
    await _saved(hass, f"{name}.lumi.json", DOCUMENTS[name])
    assert _repairs(hass) == {}
    panel = panel_entry.runtime_data
    await panel.async_show_file(f"{name}.lumi.json")
    _drawable(_sent(mqtt_mock))
    assert panel.screen["source"] == json.loads(DOCUMENTS[name])  # HA keeps the user's own beside it


@pytest.mark.parametrize("name", DOCUMENTS)
async def test_the_keys_and_ids_an_update_addresses_are_still_there(hass, name):
    source = parse_document(DOCUMENTS[name])
    written = await async_write_out(hass, source)
    assert state_keys(source) <= state_keys(written)
    ids = {node["id"] for node in _nodes(source) if "id" in node}
    assert ids <= {node["id"] for node in _nodes(written) if "id" in node}


async def test_an_update_moves_the_clocks_hands(hass, mqtt_mock, panel_entry):
    bindings = {"h12m": {"entity_id": "sensor.minutes", "as": "number"}}
    hass.states.async_set("sensor.minutes", "90")
    panel = panel_entry.runtime_data
    await panel.async_show(CLOCK, bindings)
    assert "h12m" in state_keys(_sent(mqtt_mock))
    await panel.async_patch({"h12m": 195})
    assert json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0])["h12m"] == 195


async def test_a_store_install_is_written_out_and_the_file_kept_as_published(hass, mqtt_mock, store_env):
    store_env.fake.add_version(VERSION, ITEM, json.loads(DOCUMENTS["std-instrument"]), {}, None, seq=3)
    asked = {"item": ITEM, "version": VERSION, "panel_id": "disp-b2", "name": "Weather"}
    answer = await store_env.ws("designs/store_install", **asked)
    assert answer["success"], answer
    got = answer["result"]
    assert got["shown"] is True and got["problem"] is None
    _drawable(_sent(mqtt_mock))
    kept = json.loads((Path(hass.config.path(*SCREENS_DIR)) / got["file"]).read_text())
    assert kept == json.loads(DOCUMENTS["std-instrument"])


async def test_a_store_install_that_cannot_be_written_out_says_why(hass, store_env):
    store_env.fake.add_version(VERSION, ITEM, UNKNOWN, {}, None, seq=3)
    asked = {"item": ITEM, "version": VERSION, "panel_id": "disp-b2", "name": "Weather"}
    answer = await store_env.ws("designs/store_install", **asked)
    assert answer["success"], answer
    got = answer["result"]
    assert got["shown"] is False and REASON in got["problem"]


async def test_a_raw_node_in_a_design_is_written_out_on_the_panel_and_in_the_preview(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    design = {"pages": [{"tiles": [{"tile": "lumilang", "node": SCALE}]}]}
    await panel_entry.runtime_data.async_show_spec(design)
    _drawable(_sent(mqtt_mock))
    mqtt_mock.async_publish.reset_mock()
    client = await hass_ws_client(hass)
    asked = {"type": f"{DOMAIN}/designs/preview", "panel_id": "disp-b2", "design": design}
    await client.send_json_auto_id(asked)
    assert (await client.receive_json())["success"]
    _drawable(await _previewed(mqtt_mock))


async def test_an_assistants_document_is_written_out_in_its_preview(hass, mqtt_mock, panel_entry, hass_ws_client):
    history = hass.data[HISTORY]
    clock = await history.async_add("link1abc", CLOCK, [], [], None, "480x320", {})
    odd = await history.async_add("link1abc", UNKNOWN, [], [], None, "480x320", {})
    client = await hass_ws_client(hass)
    asked = {"type": f"{DOMAIN}/assist/preview", "panel_id": "disp-b2"}
    await client.send_json_auto_id({**asked, "entry_id": clock["id"]})
    assert (await client.receive_json())["success"]
    _drawable(await _previewed(mqtt_mock))
    await client.send_json_auto_id({**asked, "entry_id": odd["id"]})
    while (answer := await client.receive_json())["type"] != "result":  # the first preview's events
        pass
    assert REASON in answer["error"]["message"]


async def test_the_assistants_tool_shows_a_document_written_out(hass, mqtt_mock, ai):  # noqa: F811
    await assistant(hass, "apply_screen", panel="disp-b2", document=CLOCK)
    _drawable(_sent(mqtt_mock))


async def test_a_file_that_cannot_be_written_out_is_a_repair_that_says_why(hass, mqtt_mock, panel_entry):
    await _saved(hass, "odd.lumi.json", json.dumps(UNKNOWN))
    assert REASON in await _repair(hass)
    await _saved(hass, "odd.lumi.json", DOCUMENTS["clock-face"])
    assert _repairs(hass) == {}


async def test_the_service_says_why_a_document_cannot_be_written_out(hass, mqtt_mock, panel_entry):
    asked = {"device_id": panel_entry.runtime_data.device_id, "document": UNKNOWN}
    mqtt_mock.async_publish.reset_mock()
    with pytest.raises(ServiceValidationError, match=REASON):
        await hass.services.async_call(DOMAIN, "show", asked, blocking=True)
    assert published(mqtt_mock, "dn/lumilang/doc") == []  # the panel keeps its screen


@pytest.mark.parametrize("limit", [{"SECONDS": 0.001}, {"MEMORY": 1 << 20}, {"STACK": 16 << 10}])
async def test_a_document_past_a_limit_is_refused_and_home_assistant_goes_on(hass, monkeypatch, limit):
    write_out.written_text.cache_clear()
    for name, value in limit.items():
        monkeypatch.setattr(write_out, name, value)
    with pytest.raises(LumiLangError, match="too large or nests too deeply"):
        await async_write_out(hass, CLOCK)


async def test_a_document_with_nothing_to_write_out_is_the_same_object(hass):
    styled = {"type": "box", "style": {"scale": 90}, "children": [{"type": "label", "text": "ticks needle scale use"}]}
    plain = {"lumilang": 1, "id": "plain", "root": styled}
    assert await async_write_out(hass, plain) is plain


def _lines(document: dict) -> list[dict]:
    return [node for node in _nodes(document) if node["type"] == "line"]


@pytest.mark.parametrize("name", ["trend", "poc-trend"])
@pytest.mark.parametrize("paint", [{}, {"stroke-color": "accent"}])
async def test_a_line_keeps_its_history_on_a_panel_that_knows_the_old_name_alone(hass, name, paint):
    """`trend` was `poc-trend`: software before the change refuses the new name, the one after reads both."""
    readings = {"value": "{shot}", "count": 8}
    line = {"type": "line", "id": "l", "width": 90, "height": 30, name: readings, "when": {"round": {name: readings}}}
    document = {"lumilang": 1, "id": "d", "state": {"trend": 1}, "root": {**line, **paint}}
    (sent,) = _lines(written := await async_write_out(hass, document))
    assert sent["poc-trend"] == sent["when"]["round"]["poc-trend"] == readings
    assert "trend" not in sent and "trend" not in sent["when"]["round"]
    assert written["state"] == {"trend": 1}  # a key of the person's own
    assert name in document["root"]  # theirs stays as written


async def test_the_same_document_after_a_restart_is_not_sent_again(hass, mqtt_mock, panel_entry):
    await _saved(hass, "clock.lumi.json", DOCUMENTS["clock-face"])
    panel = panel_entry.runtime_data
    await panel.async_show_file("clock.lumi.json")
    mqtt_mock.async_publish.reset_mock()
    await panel.async_show_file("clock.lumi.json", previous=panel.screen["document"])
    assert published(mqtt_mock, "dn/lumilang/doc") == []


PLAIN = {"lumilang": 1, "id": "plain", "root": {"type": "label", "text": "{temp}"}}


@pytest.fixture
def held(monkeypatch) -> asyncio.Event:
    """The clock's write-out waits for this."""
    event = asyncio.Event()

    async def slow(hass, document):
        if document["id"] == CLOCK["id"]:
            await event.wait()
        return await async_write_out(hass, document)

    monkeypatch.setattr("custom_components.lumilang.panel.async_write_out", slow)
    return event


async def test_the_screen_asked_for_last_stays(hass, mqtt_mock, panel_entry, held):
    panel = panel_entry.runtime_data
    first = hass.async_create_task(panel.async_show(CLOCK))
    await asyncio.sleep(0)
    await panel.async_show(PLAIN)
    held.set()
    await first
    assert panel.screen["document"]["id"] == "plain" and _sent(mqtt_mock)["id"] == "plain"


async def test_the_old_screen_brought_up_to_date_meanwhile_does_not_replace_the_new_one(
    hass, mqtt_mock, panel_entry, held
):
    panel = panel_entry.runtime_data
    await panel.async_show(PLAIN)
    clock = hass.async_create_task(panel.async_show(CLOCK))
    await asyncio.sleep(0)
    await panel.async_show(PLAIN, refresh=True)
    held.set()
    await clock
    assert panel.screen["document"]["id"] == CLOCK["id"] and _sent(mqtt_mock)["id"] == CLOCK["id"]


async def test_a_screen_taken_off_meanwhile_stays_off(hass, mqtt_mock, panel_entry, held):
    panel = panel_entry.runtime_data
    clock = hass.async_create_task(panel.async_show(CLOCK))
    await asyncio.sleep(0)
    await panel.async_clear()
    held.set()
    await clock
    assert panel.screen is None and published(mqtt_mock, "dn/lumilang/doc")[-1][0] == ""


def test_a_refresh_gives_way_to_a_later_quicker_one_and_to_another_screen():
    order = write_out.Order()
    assert order.start(refresh=False)()
    slow, quick = order.start(refresh=True), order.start(refresh=True)
    assert quick() and not slow()
    late = order.start(refresh=True)
    assert order.start(refresh=False)() and not late()
    first, second = order.start(refresh=True), order.start(refresh=True)
    assert first() and second()


@pytest.fixture
def not_written(monkeypatch):
    def unloadable() -> None:
        monkeypatch.setitem(sys.modules, "quickjs", None)
        write_out.written_text.cache_clear()

    return unloadable


async def test_a_package_that_cannot_be_loaded_refuses_only_these_documents(hass, mqtt_mock, panel_entry, not_written):
    not_written()
    panel = panel_entry.runtime_data
    with pytest.raises(LumiLangError, match="quickjs-ng cannot be loaded"):
        await panel.async_show(CLOCK)
    await panel.async_show(PLAIN)
    assert _sent(mqtt_mock)["id"] == "plain"


async def test_a_stored_screen_comes_back_as_it_was_written_out(hass, mqtt_mock, panel_entry, not_written):
    await _saved(hass, "clock.lumi.json", DOCUMENTS["clock-face"])
    panel = panel_entry.runtime_data
    await panel.async_show_file("clock.lumi.json")
    stored = panel.screen
    not_written()
    await panel._async_restore(stored, previous=stored["document"], automatic=True)
    assert panel.screen == stored  # with its file and the user's own document, for when it can be written out again


async def test_a_refused_design_leaves_the_panels_theme(hass, mqtt_mock, panel_entry, not_written):
    not_written()
    mqtt_mock.async_publish.reset_mock()
    with pytest.raises(LumiLangError):
        await panel_entry.runtime_data.async_show_spec(
            {"theme": "ha_light", "tiles": [{"tile": "lumilang", "node": SCALE}]}
        )
    assert published(mqtt_mock, "dn/lumilang/theme") == []


async def test_reading_the_files_does_not_wait_for_the_write_out(hass, mqtt_mock, panel_entry, monkeypatch):
    never = asyncio.Event()

    async def slow(*_a) -> None:
        await never.wait()

    monkeypatch.setattr(write_out, "_async_written", slow)
    async with asyncio.timeout(5):
        await _saved(hass, "clock.lumi.json", DOCUMENTS["clock-face"])
        await _saved(hass, "plain.lumi.json", json.dumps(PLAIN))
    assert {"clock.lumi.json", "plain.lumi.json"} <= set(hass.data[FILES].screens)


async def test_a_part_imported_by_its_bare_name_is_written_out(hass, mqtt_mock, panel_entry):
    dial = {"type": "scale_dial", "id": "g", "width": 200, "height": 200}
    use = {"std": {"lib": "std@2", "import": ["scale_dial"]}}
    await panel_entry.runtime_data.async_show({"lumilang": 1, "id": "bare", "use": use, "root": dial})
    _drawable(_sent(mqtt_mock))
    with pytest.raises(LumiLangError):
        await panel_entry.runtime_data.async_show(
            {"lumilang": 1, "id": "typo", "use": use, "root": {"type": "scale_dail"}}
        )


async def test_a_use_that_is_no_object_is_a_repair(hass, mqtt_mock, panel_entry):
    await _saved(hass, "odd.lumi.json", json.dumps({**PLAIN, "use": 1}))
    assert "not an object" in await _repair(hass)


async def test_a_key_inside_a_library_part_is_checked_too(hass, mqtt_mock, panel_entry):
    await _saved(hass, "lamp.lumi.json", json.dumps(PLAIN))
    good = hass.data[FILES].screens["lamp.lumi.json"]
    lamp = {"type": "ha.lamp", "id": "living_room_lamp"}
    await _saved(hass, "lamp.lumi.json", json.dumps({**PLAIN, "use": {"ha": "ha@4"}, "root": lamp}))
    assert "living_room_lamp" in await _repair(hass)
    assert hass.data[FILES].screens["lamp.lumi.json"] is good


def _pressing(on):
    key = {"type": "box", "id": "key", "width": 200, "height": 100, "on": on}
    return {"lumilang": 1, "id": "keys", "root": {"type": "box", "width": "fill", "height": "fill", "children": [key]}}


@pytest.mark.parametrize("action", [{"emit": "lamp.toggle"}, {"set": {"k": 1}}, "lamp.toggle"])
async def test_a_saved_press_reaches_the_panel_as_a_tap_and_the_file_stays(hass, mqtt_mock, panel_entry, action):
    text = json.dumps(_pressing({"press": action}))
    await _saved(hass, "keys.lumi.json", text)
    await panel_entry.runtime_data.async_show_file("keys.lumi.json")
    assert _sent(mqtt_mock)["root"]["children"][0]["on"] == {"tap": action}
    assert (Path(hass.config.path(*SCREENS_DIR)) / "keys.lumi.json").read_text() == text


def test_a_press_beside_a_tap_and_a_document_without_one_stay_as_they_are():
    for on in ({"press": "a", "tap": "b"}, {"tap": "b"}, {"press": {"opacity": 50}}):
        document = _pressing(on)
        assert write_out.press_as_tap(document) is document

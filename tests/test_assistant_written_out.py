"""HA-82, HA-101: an assistant's document is judged as its panel would get it, its library parts written out.

A part hands its parameters on under names of its own (`icon` becomes a picture's `src`), so the document as the
assistant wrote it shows no link where the one that reaches the panel holds one.
"""

# ruff: noqa: F811

from __future__ import annotations

import asyncio
import json
import time

from homeassistant.helpers import issue_registry as ir
from homeassistant.requirements import RequirementsNotFound
import pytest

from custom_components.lumilang import catalog, write_out
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.assistant_document import Refused, async_refusal, refusal
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES
from custom_components.lumilang.write_out import LIBRARIES, async_write_out, needs_writing

from .conftest import published
from .test_assistant_document import CLAIM, put
from .test_claim import C, serve_pad
from .test_relay import SHOT, T, call, cloud, ok, proto, ws  # noqa: F401
from .test_write_out import DOCUMENTS, UNKNOWN

LINK = "http://evil.example/{lock.front}"
USE = {"ha": "ha@4", "std": "std@2"}


def using(*parts: dict, **more: object) -> dict:
    return {"lumilang": 1, "id": "s", "use": USE, "root": {"type": "col", "children": list(parts)}, **more}


def tile(icon: object, kind: str = "tile_info", **more: object) -> dict:
    return {"type": f"ha.{kind}", "id": "a", "icon": icon, "name": "Door", **more}


BAD, GOOD = using(tile(LINK)), using(tile("mdi:lamp"))
KINDS = ["link", "cannot be written out", "good"]
LEAKS = {
    "an icon": (BAD, {}),
    "a mode's icon": (using({"type": "ha.climate_card", "id": "c", "name": "Heat", "m2": LINK}), {}),
    "an icon picked": (using(tile("{lock.front == 'locked' ? 'https://evil.example/1' : 'mdi:lock'}")), {}),
    "an icon from a key a tap sets": (
        using(tile("{pic}"), {"type": "button", "text": "x", "on": {"tap": {"set": {"pic": LINK}}}}),
        {},
    ),
    "a sample under a part's own key": (
        using({"type": "ha.media_card", "id": "m", "name": "Radio"}),
        {"state": {"m.art": "http://evil.example/a"}},
    ),
    "a binding of a part's own key": (
        using({"type": "ha.media_card", "id": "m", "name": "Radio"}),
        {"bindings": {"m.art": {"entity_id": "lock.front", "map": {"locked": "http://evil.example/1"}}}},
    ),
    "what an entity reports under a part's own key": (
        using({"type": "ha.tile_picture", "id": "m", "name": "News"}),
        {"bindings": {"m.picture": "sensor.news"}},
    ),
    "a part of the document's own that hands it on": (
        using(
            {"type": "door", "id": "d", "art": LINK},
            components={"door": {"params": {"art": None}, "root": {**tile({"param": "art"}), "id": "t"}}},
        ),
        {},
    ),
    "a part imported by its bare name": (
        {**using({**tile(LINK), "type": "tile_info"}), "use": {"ha": {"lib": "ha@4", "import": ["tile_info"]}}},
        {},
    ),
    "a part in a layer": (using(layers=[{"id": "l", "root": tile(LINK)}]), {}),
    "a picture beside a scale": (
        {
            "lumilang": 1,
            "id": "s",
            "root": {"type": "col", "children": [{"type": "scale"}, {"type": "image", "src": LINK}]},
        },
        {},
    ),
}


@pytest.mark.parametrize("way", LEAKS)
async def test_a_link_a_library_part_makes_is_refused(hass, way):
    assert await async_refusal(hass, *LEAKS[way])


@pytest.mark.parametrize("document", [BAD, GOOD, *map(json.loads, DOCUMENTS.values())], ids=lambda d: d["id"])
async def test_a_document_not_written_out_yet_is_never_taken(hass, document):
    """So a caller that judges what the assistant wrote refuses everything, and its own tests say so."""
    assert "written out" in refusal(document)


TAP = {"type": "button", "id": "b", "text": "x", "on": {"tap": {"set": {"type": "scale"}}}}
DATA = {
    "a key named type": using({"type": "label", "text": "{type}"}, TAP),
    "rows": using(
        {"type": "col", "each": [{"type": "line", "ticks": 3}], "children": [{"type": "label", "text": "x"}]}
    ),
}


@pytest.mark.parametrize("way", DATA)
async def test_data_that_looks_like_a_scale_is_no_reason_to_refuse(hass, panel_entry, mqtt_mock, way):
    assert await async_refusal(hass, DATA[way]) is None
    await panel_entry.runtime_data.async_show(DATA[way], extra={"assistant": True})
    assert published(mqtt_mock, "dn/lumilang/doc")


ICONS = {"icon": "mdi:lamp", "name": "Sofa"}
MORE = {
    "camera_view": {"bindings": {"p.cam": {"camera": "camera.door"}}},
    "media_card": {"bindings": {"p.art": "media_player.radio.entity_picture"}},
    "tile_picture": {"bindings": {"p.picture": "person.anna.entity_picture"}},
}
PARTS = [
    (path.name.partition("-")[0], name, part.get("params") or {})
    for path in LIBRARIES
    for name, part in json.loads(path.read_text())["components"].items()
]
ROWS = {f"p.{key}": ["mdi:weather-sunny"] for key in ("glyphs", "hour_glyphs")}


@pytest.mark.parametrize("part", PARTS, ids=lambda p: f"{p[0]}.{p[1]}")
async def test_every_library_part_passes_as_it_is_meant_to_be_used(hass, part):
    library, name, params = part
    given = {k: v for k, v in ICONS.items() if k in params}
    document = using({"type": f"{library}.{name}", "id": "p", "width": 200, "height": 200, **given})
    side = {"state": ROWS, **MORE.get(name, {})}
    assert not needs_writing(await async_write_out(hass, document))
    assert await async_refusal(hass, document, side) is None


@pytest.mark.parametrize("name", DOCUMENTS)
async def test_the_engines_examples_pass(hass, name):
    assert await async_refusal(hass, json.loads(DOCUMENTS[name])) is None


async def _versions(ws, cloud, document) -> tuple[str, dict]:
    """A link and the answer to a version the assistant made in it."""
    link = (await ok(ws, type=f"{T}/create", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))["link_id"]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT)
    return link, got["result"]


async def _asked(ws, **msg) -> dict:
    """The answer to a command, the events of what an earlier one opened passed over."""
    await ws.send_json_auto_id(msg)
    while (answer := await ws.receive_json())["type"] != "result":
        pass
    return answer


def _outside(mqtt_mock) -> bool:
    return any("evil.example" in str(sent[0]) for sent in published(mqtt_mock, "dn/lumilang/doc"))


@pytest.mark.parametrize(("document", "taken"), [(BAD, False), (UNKNOWN, False), (GOOD, True)], ids=KINDS)
async def test_it_is_checked_tried_previewed_and_kept_as_written_out(
    ws, hass, cloud, panel_entry, mqtt_mock, document, taken
):
    link, answer = await _versions(ws, cloud, document)
    assert any(f["severity"] == "error" for f in answer["findings"]) is not taken
    asked = {"entry_id": answer["entry_id"], "panel_id": panel_entry.runtime_data.panel_id, "confirm_errors": True}
    shown = await _asked(ws, type=f"{DOMAIN}/assist/preview", **asked)
    assert shown["success"] is taken
    assert (await _asked(ws, type=f"{DOMAIN}/assist/try", entry_id=answer["entry_id"]))["success"] is taken
    review = (await _asked(ws, type=f"{C}/review", entry_id=answer["entry_id"]))["result"]
    assert review["blocked"] is not taken
    serve_pad(cloud, {"main.lumi.json": json.dumps(document).encode()})
    review = (await _asked(ws, type=f"{C}/review", link_id=link))["result"]
    assert review["blocked"] is not taken
    kept = await _asked(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new")
    assert kept["success"] is taken
    await hass.async_block_till_done()
    assert not _outside(mqtt_mock)


@pytest.mark.parametrize(("document", "found"), [(BAD, True), (UNKNOWN, True), (GOOD, False)], ids=KINDS)
async def test_the_assistants_own_check_says_it(hass, document, found):
    everything = {"domains": [], "names": True, "areas": True, "safety": [], "exclude": []}
    findings = await catalog.findings(hass, everything, document)
    assert any(f["id"] == "picture" for f in findings) is found


async def test_the_review_reports_no_error_for_a_picture_its_samples_name(ws, hass):
    document = using({"type": "ha.media_card", "id": "m", "name": "Radio"})
    history = hass.data[HISTORY]
    entry = await history.async_add("link1abc", document, [], [], None, "480x320", {"m.art": "mdi:music"})
    review = await ok(ws, type=f"{C}/review", entry_id=entry["id"])
    assert (review["blocked"], review["pads"][0]["errors"]) == (False, 0), review


async def _file(hass, document, name="s", **side) -> None:
    await put(hass, name, document, {"claim": {**CLAIM, "actions": "design"}, **side})
    await hass.data[FILES].async_checked()
    await hass.async_block_till_done()


def _repair(hass, name="s"):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"file_broken.{name}.lumi.json")


async def test_a_kept_file_is_offered_only_once_it_is_judged(hass, panel_entry, mqtt_mock, monkeypatch):
    files, go = hass.data[FILES], asyncio.Event()

    async def slow(hass, document):
        await go.wait()
        return await async_write_out(hass, document)

    monkeypatch.setattr("custom_components.lumilang.files.async_write_out", slow)
    await put(hass, "s", BAD, {"claim": CLAIM})
    await put(hass, "t", GOOD, {"claim": CLAIM})
    assert not {"s.lumi.json", "t.lumi.json"} & set(files.screens)
    go.set()
    await files.async_checked()
    assert "t.lumi.json" in files.screens and "s.lumi.json" not in files.screens
    assert "s.lumi.json" in files.outside and _repair(hass).translation_key == "file_refused"
    assert _repair(hass, "t") is None


async def test_a_screen_just_kept_can_be_shown_at_once(ws, hass, monkeypatch):
    async def slow(hass, document):
        await asyncio.sleep(0.2)
        return await async_write_out(hass, document)

    monkeypatch.setattr("custom_components.lumilang.files.async_write_out", slow)
    entry = await hass.data[HISTORY].async_add("link1abc", GOOD, [], [], None, "480x320", {})
    review = await ok(ws, type=f"{C}/review", entry_id=entry["id"])
    kept = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new")
    assert kept["files"][0]["file"] in hass.data[FILES].screens


async def test_a_kept_file_that_turns_bad_leaves_the_panel_and_a_good_one_comes_back(hass, panel_entry, mqtt_mock):
    panel = panel_entry.runtime_data
    await _file(hass, GOOD)
    await panel.async_show_file("s.lumi.json")
    assert "mdi:lamp" in published(mqtt_mock, "dn/lumilang/doc")[-1][0]
    await _file(hass, BAD)
    assert panel.screen is None and published(mqtt_mock, "dn/lumilang/doc")[-1][0] in ("", b"")
    await _file(hass, GOOD)
    assert _repair(hass) is None
    await panel.async_show_file("s.lumi.json")
    assert not _outside(mqtt_mock)


async def test_a_kept_file_that_cannot_be_written_out_is_not_offered(hass, panel_entry):
    await _file(hass, UNKNOWN)
    assert "s.lumi.json" not in hass.data[FILES].screens
    assert "std 99.x" in _repair(hass).translation_placeholders["error"]


async def test_a_file_a_person_wrote_is_offered_at_once_whatever_it_links_to(hass, panel_entry, mqtt_mock):
    await put(hass, "s", BAD, {})
    assert "s.lumi.json" in hass.data[FILES].screens
    await panel_entry.runtime_data.async_show_file("s.lumi.json")
    assert _outside(mqtt_mock)


@pytest.mark.parametrize("mark", [{}, {"assistant": True}])
@pytest.mark.parametrize("copy", ["as written", "with the one written out", "only written out"])
async def test_a_stored_copy_is_judged_as_it_goes_to_the_panel(hass, panel_entry, mqtt_mock, mark, copy):
    panel, written = panel_entry.runtime_data, await async_write_out(hass, BAD)
    shape = {
        "as written": {"document": BAD},
        "with the one written out": {"document": written, "source": BAD},
        "only written out": {"document": written},
    }
    await panel._async_restore({**shape[copy], "bindings": {}, "state": {}, "file": "gone.lumi.json", **mark})
    assert panel.screen is None and not _outside(mqtt_mock)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"copy_stopped.{panel_entry.entry_id}")
    assert issue is not None


@pytest.mark.parametrize(("document", "stays"), [(BAD, False), (GOOD, True)], ids=["link", "ok"])
async def test_a_stored_copy_that_cannot_be_written_out_again_is_judged_too(
    hass, panel_entry, mqtt_mock, monkeypatch, document, stays
):
    panel, written = panel_entry.runtime_data, await async_write_out(hass, document)

    async def missing(_hass, _name, requirements) -> None:
        raise RequirementsNotFound(DOMAIN, requirements)

    monkeypatch.setattr(write_out, "async_process_requirements", missing)
    stored = {"document": written, "source": document, "bindings": {}, "state": {}, "actions": {}}
    await panel._async_restore({**stored, "file": "gone.lumi.json"})
    assert (panel.screen is not None) is stays and not _outside(mqtt_mock)
    if stays:
        assert panel.screen["assistant"] is True and panel.screen["source"] == document


@pytest.mark.parametrize("fault", [None, write_out.WriteOutError("no package")])
async def test_a_refused_copy_does_not_take_a_newer_screen_off(hass, panel_entry, mqtt_mock, monkeypatch, fault):
    go = asyncio.Event()

    async def slow(hass, document):
        if document is BAD:
            await go.wait()
            if fault:
                raise fault
        return await async_write_out(hass, document)

    monkeypatch.setattr("custom_components.lumilang.panel.async_write_out", slow)
    monkeypatch.setattr("custom_components.lumilang.panel.parse_document", lambda document: document)
    panel = panel_entry.runtime_data
    copy = {"document": BAD, "bindings": {}, "state": {}, "assistant": True}
    restore = hass.async_create_task(panel._async_restore(copy, automatic=True))
    await asyncio.sleep(0)
    await panel.async_show({**GOOD, "id": "newer"})
    go.set()
    await restore
    assert panel.screen["document"]["id"] == "newer"


@pytest.mark.parametrize("mark", [{}, {"assistant": True}, {"assistant": False}])
async def test_a_copy_from_before_that_cannot_be_judged_leaves_the_panel(
    hass, panel_entry, mqtt_mock, monkeypatch, mark
):
    """Kept as written, before anything was written out: the panel may still hold it. A person's own stays there."""

    async def missing(_hass, _name, requirements) -> None:
        raise RequirementsNotFound(DOMAIN, requirements)

    monkeypatch.setattr(write_out, "async_process_requirements", missing)
    panel, copy = panel_entry.runtime_data, {"document": BAD, "bindings": {}, "state": {}, "file": "gone.lumi.json"}
    mqtt_mock.async_publish.reset_mock()
    if mark.get("assistant") is False:
        with pytest.raises(write_out.WriteOutError):
            await panel._async_restore({**copy, **mark}, previous=BAD, automatic=True)
        assert not published(mqtt_mock, "dn/lumilang/doc")
        return
    await panel._async_restore({**copy, **mark}, previous=BAD, automatic=True)
    assert published(mqtt_mock, "dn/lumilang/doc")[-1][0] in ("", b"")
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"copy_stopped.{panel_entry.entry_id}")


@pytest.mark.parametrize("document", [BAD, {**GOOD, "use": {}, "root": {"type": "image", "src": LINK, "alt": "x"}}])
async def test_the_last_step_before_the_panel_judges_an_assistants_screen(hass, panel_entry, mqtt_mock, document):
    """Whoever calls it and whatever was judged before: nothing marked as an assistant's goes out unjudged."""
    with pytest.raises(Refused):
        await panel_entry.runtime_data.async_show(document, extra={"assistant": True})
    assert not _outside(mqtt_mock)


async def test_a_binding_made_for_a_parts_own_key_is_judged(ws, hass, cloud, panel_entry, mqtt_mock):
    """`sensor` as a part's id makes its own key `picture` the entity sensor.picture, whose state anybody may set."""
    hass.states.async_set("sensor.picture", "http://evil.example/locked")
    document = using({"type": "ha.tile_picture", "id": "sensor", "name": "News"})
    entry = await hass.data[HISTORY].async_add(
        "link1abc", document, [], [], None, "480x320", {"x": {"picture": "mdi:x"}}
    )
    asked = {"entry_id": entry["id"], "panel_id": panel_entry.runtime_data.panel_id}
    assert not (await call(ws, type=f"{DOMAIN}/assist/preview", **asked))["success"]


@pytest.mark.parametrize(
    "odd",
    [
        {"use": 1},
        {"use": {"ha": 1}},
        {"use": {"ha": ["ha@4"]}},
        {"root": {"type": "ha.tile_info", "icon": [LINK]}},
        {"root": {"type": "ha.tile_info", "icon": {"param": {}}}},
        {"root": {"type": "ha.tile_info", "children": 5}},
        {"root": {"type": "ha.constructor"}},
        {"root": {"type": "scale", "min": "a", "max": {}}},
        {"root": {"type": "line", "ticks": 5}},
        {"root": {"type": "line", "needle": [1]}},
        {"root": {"type": ["ha.tile_info"]}},
        {"root": []},
        {"components": {"__proto__": {"root": tile(LINK)}}},
    ],
)
async def test_odd_types_are_refused_not_a_crash(hass, odd):
    answer = await async_refusal(hass, {**GOOD, **odd})
    assert answer is None or isinstance(answer, str)


def test_many_brackets_do_not_hold_home_assistant_up():
    def pictures(depth: int, count: int) -> dict:
        texts = ["{" + "(" * depth + f"a{n % 9}" + ")" * depth + "}" for n in range(count)]
        return {"type": "col", "children": [{"type": "image", "src": text, "alt": "x"} for text in texts]}

    samples = {"state": {f"a{n}": "mdi:x" for n in range(9)}}
    started = time.thread_time()
    assert refusal({"lumilang": 1, "id": "s", "root": pictures(450, 200)}, samples)
    assert refusal({"lumilang": 1, "id": "s", "root": pictures(30, 2000)}, samples) is None
    assert time.thread_time() - started < 2


async def test_a_large_document_is_judged_quickly(hass):
    document = using(*[{**tile("mdi:lamp"), "id": f"a{n}"} for n in range(2700)])
    assert len(json.dumps(document)) > 200_000
    written = await async_write_out(hass, document)
    started = time.process_time()
    assert refusal(written) is None
    assert time.process_time() - started < 5

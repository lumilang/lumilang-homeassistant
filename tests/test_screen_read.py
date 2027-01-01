"""HA-146, HA-148, HA-149: the assistant reads the home and its screens by name, and asks a person to save."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import json

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang import relay_protocol as proto
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.files import FILES
from custom_components.lumilang.link import ASSISTANTS
from custom_components.lumilang.lumilang import state_keys

from .conftest import published
from .test_claim import C
from .test_controls import calls, home, press, screen  # noqa: F401
from .test_relay import SHOT, T, call, cloud, ok, ws  # noqa: F401 - the fixtures

A = "lumilang/assist"
ALL = {"all": True}


async def connect(ws, consent=ALL) -> str:
    shown = await ok(ws, type=f"{T}/preview", consent=consent)
    made = await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"], consent=shown["consent"])
    return made["link_id"]


async def read(cloud, link: str, **args) -> dict:
    got = await cloud.ask(proto.SCREENS_READ, link_id=link, **args)
    assert got["ok"], got
    return got["result"]


def files(hass) -> dict[str, str]:
    folder = hass.data[FILES].folder
    return {p.name: p.read_text() for p in sorted(folder.glob("*"))} if folder.exists() else {}


@pytest.fixture
async def design(hass, home):
    async_mock_service(hass, "lock", "lock")  # a lock's tile locks and unlocks with one tap
    spec = {"pages": [{"tiles": [{"entity": "light.sofa"}, {"entity": "lock.front_1"}]}]}
    return await hass.data[DESIGNS].async_create({"name": "Living Room", "board": "dlc35010r", "spec": spec})


async def test_everything_is_read_without_picking_and_gives_no_control(ws, hass, cloud, home):
    hass.states.async_set("person.anna", "home", {"latitude": 1.5, "longitude": 2.5, "friendly_name": "Anna"})
    link = await connect(ws)
    got = (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["result"]
    listed = {e["entity_id"]: e for e in got["entities"]}
    assert {"lock.front_1", "cover.garage_1", "person.anna"} <= set(listed) and got["safety"] == {}
    assert "1.5" not in json.dumps(listed["person.anna"])  # where people are is not part of it
    hass.states.async_set("sensor.added_later", "1")
    got = (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["result"]
    assert "sensor.added_later" in {e["entity_id"] for e in got["entities"]}


@pytest.mark.parametrize("asked", ["Living Room", "living-room", "LIVING  ROOM"])
async def test_a_design_is_read_by_its_name_as_a_person_says_it(ws, cloud, design, asked):
    got = await read(cloud, await connect(ws), name=asked)
    assert got["name"] == "Living Room" and got["kind"] == "design" and got["documents"]
    assert "lock.front_1" in json.dumps(got["shows"])
    assert "actions" not in got and "lock.unlock" not in json.dumps(got)  # what a tap runs is not read


async def test_the_names_are_listed_and_an_unknown_one_says_which_there_are(ws, cloud, design):
    link = await connect(ws)
    assert [s["name"] for s in (await read(cloud, link))["screens"]] == ["Living Room"]
    got = await read(cloud, link, name="abc")
    assert got["problem"] == "screen_unknown" and [s["name"] for s in got["screens"]] == ["Living Room"]


async def test_a_panels_name_stands_for_what_it_shows(ws, hass, cloud, panel_entry, design):
    await panel_entry.runtime_data.async_show_design(design["id"])
    link = await connect(ws)
    (row,) = (await read(cloud, link))["screens"]
    assert (await read(cloud, link, name=row["panels"][0]))["name"] == "Living Room"


async def test_a_connection_made_with_a_picked_list_reads_no_screen(ws, cloud, design):
    link = await connect(ws, consent={"domains": ["light"]})
    got = await cloud.ask(proto.SCREENS_READ, link_id=link, name="Living Room")
    assert not got["ok"] and got["error"]["code"] == "reconnect_needed"


async def test_no_call_of_the_cloud_writes_a_screen(ws, hass, cloud, design, panel_entry, mqtt_mock):  # @req HA-149
    link = await connect(ws)
    shown = list(published(mqtt_mock, "dn/lumilang/doc"))
    before, designs = files(hass), json.dumps(hass.data[DESIGNS].list())
    got = await read(cloud, link, name="Living Room")
    made = await cloud.ask(
        proto.HISTORY_ADD, link_id=link, document=got["documents"][0], renderings=SHOT, save={"name": "Living Room"}
    )
    assert made["result"]["save_requested"] is True
    for op in ("claim/apply", "claim.apply", "screens.save", "assist/save"):
        assert not (await cloud.ask(op, link_id=link, claim_id="x", mode="replace"))["ok"]
    assert files(hass) == before and json.dumps(hass.data[DESIGNS].list()) == designs
    await hass.async_block_till_done()
    assert list(published(mqtt_mock, "dn/lumilang/doc")) == shown  # and no panel was sent anything


async def test_an_edit_shows_the_homes_values_and_waits_for_the_persons_yes(
    ws, hass, hass_ws_client, cloud, panel_entry, mqtt_mock, design
):
    link = await connect(ws)
    document = (await read(cloud, link, name="Living Room"))["documents"][0]
    added = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, save={})
    entry = hass.data[HISTORY].get(added["result"]["entry_id"])
    assert entry["screen"]["name"] == "Living Room" and entry["save_request"]["name"] == "Living Room"
    assert not [f for f in added["result"]["findings"] if f["id"] == "unbound"]  # the design's own bindings hold
    viewer = await hass_ws_client(hass)
    await ok(viewer, type=f"{A}/preview", entry_id=entry["id"], panel_id="disp-b2", confirm_errors=True)
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert any(k in sent and sent[k] not in (None, "") for k in state_keys(document))
    await viewer.close()

    review = await ok(ws, type=f"{C}/review", entry_id=entry["id"])
    assert review["name"] == "living-room"
    assert "linked to no device" not in json.dumps(review["pads"])  # the design's own values are linked
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name=review["name"])
    side = hass.data[FILES].screens[made["files"][0]["file"]].sidecar
    assert side["bindings"] and "save_request" not in entry and "lock.unlock" in json.dumps(side["actions"])

    # the design and the screen saved from it share a name: the saved one is the newer, and the name means it
    link = await connect(ws)
    again = await read(cloud, link, name="living room")
    assert again["kind"] == "file" and again["documents"]
    # once the design has changed since, neither is guessed
    kept = hass.data[DESIGNS].get(design["id"])
    await hass.data[DESIGNS].async_update(design["id"], {**kept, "name": kept["name"], "title": "New"}, kept["rev"])
    again = await read(cloud, link, name="living room")
    assert again["problem"] == "screen_ambiguous" and [s["kind"] for s in again["screens"]] == ["file", "design"]
    # @req HA-176 Planted: the ids left out of the answer. Watched: two rows of one name and nothing to tell them by;
    # the prompt of the card that hands a design over carries the id, which the assistant can read by.
    by_id = {s["kind"]: s["id"] for s in again["screens"]}
    assert by_id["design"] == design["id"] and by_id["file"].startswith("living-room")
    assert (await read(cloud, link, name=design["id"]))["kind"] == "design"


async def test_a_kept_screen_is_edited_in_place(ws, hass, cloud, home):
    link = await connect(ws)
    first = screen(press("light.sofa.toggle"))
    entry = (await cloud.ask(proto.HISTORY_ADD, link_id=link, document=first, renderings=SHOT))["result"]
    review = await ok(ws, type=f"{C}/review", entry_id=entry["entry_id"])
    made = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="abc")
    file = made["files"][0]["file"]
    got = await read(cloud, link, name="abc")
    edited = got["documents"][0]
    edited["root"]["children"].append(press("light.lamp.toggle", "c"))
    added = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=edited, renderings=SHOT, save={})
    before = files(hass)
    review = await ok(ws, type=f"{C}/review", entry_id=added["result"]["entry_id"])
    assert review["name"] == "abc" and review["existing"] == ["abc"] and files(hass) == before
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="replace", name="abc")
    assert "light.lamp.toggle" in hass.data[FILES].screens[file].sidecar["claim"]["controls"]


async def test_the_person_can_say_no(ws, hass, cloud, home):
    link = await connect(ws)
    added = await cloud.ask(
        proto.HISTORY_ADD, link_id=link, document=screen(press("light.sofa.toggle")), renderings=SHOT, save={}
    )
    entry = hass.data[HISTORY].get(added["result"]["entry_id"])
    before = files(hass)
    await ok(ws, type=f"{A}/save_dismiss", entry_id=entry["id"])
    assert "save_request" not in entry and files(hass) == before


async def test_a_reading_tile_is_not_called_unlinked(ws, hass, cloud, home):
    """A tile that only reads (no tap, so no wait) still draws its component's `busy`: that is no device's value."""
    hass.states.async_set("sensor.hall", "21.5", {"device_class": "temperature", "unit_of_measurement": "°C"})
    spec = {"pages": [{"tiles": [{"entity": "sensor.hall"}, {"entity": "light.sofa"}]}]}
    await hass.data[DESIGNS].async_create({"name": "Hall", "board": "dlc35010r", "spec": spec})
    link = await connect(ws)
    document = (await read(cloud, link, name="Hall"))["documents"][0]
    assert "t0.busy" in state_keys(document)
    added = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, save={})
    assert [f["message"] for f in added["result"]["findings"] if f["id"] == "unbound"] == []


async def test_a_reading_tiles_template_keys_are_named_and_its_marks_declared(ws, hass, cloud, home):
    """R101: a sensor's reading is a template Home Assistant fills: the answer names its key (`formatted`, never the
    template), so an assistant does not say the tile is unlinked; each `busy` and `sheet` a document draws is
    declared."""
    hass.states.async_set("sensor.hall", "21.5", {"device_class": "temperature", "unit_of_measurement": "°C"})
    spec = {"pages": [{"tiles": [{"entity": "sensor.hall"}, {"entity": "lock.front_1"}]}]}
    await hass.data[DESIGNS].async_create({"name": "Hall", "board": "dlc35010r", "spec": spec})
    got = await read(cloud, await connect(ws), name="Hall")
    assert "t0.num" in got["formatted"] and "t0.num" not in got["shows"]
    assert "{{" not in json.dumps(got["formatted"]) and "sensor.hall" not in json.dumps(got["formatted"])
    assert "lock.front_1" in json.dumps(got["shows"])
    marks = {k for k in state_keys(got["documents"][0]) if k.endswith((".busy", ".sheet"))}
    assert "t0.busy" in marks and marks <= set(got["state"])


async def _two(ws, hass, cloud):
    """Two designs without a title, so their documents have one id, both read over one connection."""
    spec = {"pages": [{"tiles": [{"entity": "light.sofa"}]}]}
    one, two = [
        await hass.data[DESIGNS].async_create({"name": name, "board": "dlc35010r", "spec": spec})
        for name in ("Hall", "Attic")
    ]
    link = await connect(ws)
    first, second = [(await read(cloud, link, name=d["id"]))["documents"][0] for d in (one, two)]
    return link, one, two, first, second


async def _added(hass, cloud, link, document, **more) -> dict:
    made = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, **more)
    return hass.data[HISTORY].get(made["result"]["entry_id"])


async def test_a_version_is_of_the_design_it_was_made_from_not_of_the_one_read_last(ws, hass, cloud, home):
    """@req HA-148 Planted: the screen read last taken for every version. Watched: with two designs open, an edit of
    the first appeared as a version of the second."""
    link, one, two, first, second = await _two(ws, hass, cloud)
    assert first["id"] != second["id"]
    a = await _added(hass, cloud, link, first)
    b = await _added(hass, cloud, link, second)
    assert (a["screen"]["id"], a["screen"]["rev"], b["screen"]["id"]) == (one["id"], one["rev"], two["id"])
    assert a["id"] != b["id"]  # the same drawing of two designs is two versions
    # what is kept and shown has the document's own id, never the mark
    assert a["document"]["id"] == b["document"]["id"] and "__" not in a["document"]["id"]


async def test_a_version_made_while_home_assistant_was_away_finds_its_design_and_is_held_once(ws, hass, cloud, home):
    """@req HA-148 Planted: a pulled document kept with the mark in its id. Watched: a version caught up was of no
    design, and one that had come by a push without the pad's hash was added a second time."""
    link, one, two, first, second = await _two(ws, hass, cloud)
    held = await _added(hass, cloud, link, first)
    second["root"] = {"type": "label", "text": "another drawing"}
    cloud.versions = [{"seq": 2, "document": first}, {"seq": 3, "document": second}]
    grant = hass.data[ASSISTANTS].grants[link]
    grant.missed = [{"pad_id": "p1", "seq": n, "sha": str(n) * 64, "at": None, "again": False} for n in (2, 3)]
    assert (await ok(ws, type=f"{T}/catch_up", link_id=link))["added"] == 1
    entries = hass.data[HISTORY].entries
    assert [e["screen"]["id"] for e in entries] == [one["id"], two["id"]] and entries[0] is held
    assert entries[1]["caught_up"] and "__" not in entries[1]["document"]["id"]


async def test_a_version_finds_its_design_after_a_restart(ws, hass, cloud, home):
    """@req HA-148 Planted: what was read held in memory only. Watched: after a restart of Home Assistant the versions
    of an assistant still at work belonged to no design."""
    link, one, _, first, _ = await _two(ws, hass, cloud)
    grant = hass.data[ASSISTANTS].grants[link]
    grant.editing, grant.read = None, []
    assert (await _added(hass, cloud, link, first))["screen"]["id"] == one["id"]


async def test_a_version_that_does_not_say_what_it_is_of_is_never_guessed_and_the_person_says_it(ws, hass, cloud, home):
    """@req HA-148 Planted: a version without a mark given to the only design read. Watched: a new screen the person
    had asked for stood as a version of the design their assistant had looked at before."""
    link, one, two, first, _ = await _two(ws, hass, cloud)
    fresh = {**first, "id": "scene"}
    entry = await _added(hass, cloud, link, fresh)
    assert "screen" not in entry and [r["id"] for r in entry["read"]] == [one["id"], two["id"]]
    before = entry["errors"] + entry["warnings"]
    done = await ok(ws, type=f"{A}/assign", entry_id=entry["id"], kind="design", screen_id=one["id"])
    assert done["screen"] == entry["screen"] and entry["screen"]["rev"] == one["rev"] and "read" not in entry
    assert entry["errors"] + entry["warnings"] <= before and not [f for f in entry["findings"] if f["id"] == "unbound"]
    # said once: a version that has its design is not moved, and a design there is none of is refused
    assert not (await call(ws, type=f"{A}/assign", entry_id=entry["id"], kind="design", screen_id=two["id"]))["success"]
    other = await _added(hass, cloud, link, {**fresh, "id": "other"})
    gone = await call(ws, type=f"{A}/assign", entry_id=other["id"], kind="file", screen_id="no.lumi.json")
    assert not gone["success"]


async def test_a_version_of_a_design_read_in_two_revisions_takes_no_tap_from_either(ws, hass, cloud, home):
    """@req HA-148 Planted: the newest revision taken. Watched: `t0` of the older drawing ran the device that is
    first now. Assigned without a revision, it can still be kept; its taps are judged by name alone."""
    link, one, _, first, _ = await _two(ws, hass, cloud)
    kept = hass.data[DESIGNS].get(one["id"])
    spec = {"pages": [{"tiles": [{"entity": "lock.front_1"}]}]}
    await hass.data[DESIGNS].async_update(one["id"], {**kept, "spec": spec}, kept["rev"])
    await read(cloud, link, name=one["id"])
    entry = await _added(hass, cloud, link, {**first, "id": "scene"})
    await ok(ws, type=f"{A}/assign", entry_id=entry["id"], kind="design", screen_id=one["id"])
    assert "rev" not in entry["screen"]
    review = await ok(ws, type=f"{C}/review", entry_id=entry["id"])
    assert "lock.front_1" not in str(review["pads"][0]["controls"])


async def test_only_an_administrator_may_assign(ws, hass, hass_ws_client, hass_read_only_access_token):
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    got = await call(guest, type=f"{A}/assign", entry_id="x", kind="design", screen_id="y")
    assert got["error"]["code"] == "unauthorized"


async def test_a_try_that_was_not_drawn_is_shown_by_its_problems_until_a_version_comes(ws, hass, cloud, home):
    """@req HA-176 Planted: a refused try dropped. Watched: nothing told the person why no picture came."""
    link, one, _, first, second = await _two(ws, hass, cloud)
    problems = [
        {"severity": "error", "code": "touch", "message": "x" * 999, "part": "TV", "at": 1},
        {"message": 5},
        "odd",
    ]

    async def refused(document_id, **more) -> bool:
        got = await cloud.ask(proto.HISTORY_REFUSED, link_id=link, document_id=document_id, findings=problems, **more)
        assert got["ok"], got
        return got["result"]["shown"]

    async def shown() -> dict | None:
        return (await ok(ws, type=f"{T}/status"))["assistants"][0]["refused"]

    assert await refused(first["id"], errors=3)
    now = await shown()
    assert now["screen"]["id"] == one["id"] and now["errors"] == 3
    assert now["problems"] == [{"message": "x" * 300, "code": "touch", "part": "TV"}]
    assert not hass.data[HISTORY].entries  # it is no version
    await _added(hass, cloud, link, second)
    assert await shown()  # another design's version says nothing of this one
    pushed: list[None] = []
    stop = hass.data[ASSISTANTS].listen(lambda: pushed.append(hass.data[ASSISTANTS].grants[link].refused))
    await _added(hass, cloud, link, first)
    stop()
    assert await shown() is None and pushed[-1] is None  # and an open card hears of it
    assert not await refused("scene") and await shown() is None  # of no known design: never guessed

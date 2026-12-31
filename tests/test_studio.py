"""HA-100: the studio's way to a panel, against a fake hub on a real socket and a panel on the MQTT mock."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import time
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang import relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import MAX_MESSAGE
from custom_components.lumilang.relay import RelayError
from custom_components.lumilang.studio import BURST, MOST, SAVE_DELAY, STUDIO, WAITS, Studio

from .conftest import fire, published
from .test_relay import CANARY, FakeAccount, call, cloud, ok, until, ws  # noqa: F401 - fixtures

SCREEN = "0b7c6f1e-4d2a-4c55-9a51-3e2f8d1c0a11"
DOCUMENT = {"lumilang": 1, "id": "hall", "root": {"type": "label", "id": "t", "text": "{temp}"}}


def screen(version: int = 1, values: dict | None = None, text: str = "{temp}") -> dict:
    doc = {**DOCUMENT, "root": {**DOCUMENT["root"], "text": text}}
    return {
        "id": SCREEN,
        "version": version,
        "document": json.dumps(doc),
        "state": {"temp": 0},
        "values": {"temp": CANARY} if values is None else values,
        "board": {"size": "480x480", "dpi": 170},
        "theme": None,
    }


def serve(cloud, answer) -> list[dict]:  # noqa: F811
    """The hub's screen.get: `answer` is the screen it holds; returns the list of asks."""
    asked: list[dict] = []

    def hook(op, args):
        if op == proto.SCREEN_GET:
            asked.append(args)
            return answer()
        return None

    cloud.hook = hook
    return asked


async def send(cloud, version: int = 1, follow: bool = False, **more) -> dict:  # noqa: F811
    """What the studio does: panel.show, and Home Assistant's answer to it."""
    asked = {"panel": "disp-b2", "screen": SCREEN, "version": version, "follow": follow, **more}
    return await cloud.ask(proto.PANEL_SHOW, **asked)


async def yes(ws, hass, mqtt_mock, doc_id: str = "hall") -> dict:  # noqa: F811
    """The person's yes to the one design that waits, with the panel's render report for the document it was sent."""
    (waiting,) = hass.data[STUDIO].waiting()
    before = len(docs(mqtt_mock))
    answering = asyncio.create_task(ok(ws, type="lumilang/studio/answer", entry_id=waiting["id"], show=True))
    await until(lambda: len(docs(mqtt_mock)) > before)
    fire(hass, "up/lumilang/report", {"t": "built", "id": doc_id, "nodes": 1})
    return await answering


async def show(ws, cloud, hass, mqtt_mock, version: int = 1, follow: bool = False) -> dict:  # noqa: F811
    """A design sent from the studio and said yes to: the answer the studio got."""
    answer = await send(cloud, version, follow)
    assert answer["ok"], answer
    assert (await yes(ws, hass, mqtt_mock))["report"] == {"t": "built"}
    return answer


async def saved(cloud, version: int) -> None:  # noqa: F811
    evt = {"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN, "version": version}}
    await cloud.ws.send_str(json.dumps(evt))


def waits(hass) -> list[int]:
    return [w["version"] for w in hass.data[STUDIO].waiting()]


@pytest.fixture
async def studio_on(ws, hass, cloud, panel_entry):  # noqa: F811
    """An admin allowed the studio; `screen.get` answers the version asked for, its text naming it."""
    asked = serve(cloud, lambda: screen(version=asked[-1]["version"], text=f"v{asked[-1]['version']} {{temp}}"))
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    return asked


def docs(mqtt_mock) -> list[dict]:
    return [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/doc") if p]


def states(mqtt_mock) -> list[dict]:
    return [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/state") if p]


async def test_a_linked_account_holds_the_socket_but_nothing_is_answered_until_an_admin_allows_it(
    ws,  # noqa: F811
    hass,
    cloud,  # noqa: F811
    mqtt_mock,
    panel_entry,
):
    hass.data[STUDIO].assistants.relay.keep()
    await cloud.connected.wait()  # no link: the account alone keeps it, so the studio can say "not allowed yet"
    for op, args in ((proto.PANELS_LIST, {}), (proto.PANEL_SHOW, {"panel": "disp-b2", "screen": SCREEN})):
        answer = await cloud.ask(op, **args)
        assert (answer["ok"], answer["error"]["code"]) == (False, "consent_missing")


async def test_a_design_waits_for_a_yes_and_then_shows_its_values(ws, hass, cloud, mqtt_mock, panel_entry, studio_on):  # noqa: F811
    listed = (await cloud.ask(proto.PANELS_LIST))["result"]["panels"]
    assert listed == [
        {
            "id": "disp-b2",
            "name": "Kitchen panel",
            "board": {"size": "480x320", "dpi": 165, "round": False},
            "online": False,
            "screen": None,
            "following": False,
            "waiting": None,
        }
    ]
    before = len(docs(mqtt_mock))
    result = (await send(cloud, follow=True))["result"]
    assert (result["waiting"], result["version"], result["report"]) == (True, 1, None)
    assert "shown_at" not in result  # it claims no picture
    assert studio_on == [{"screen": SCREEN, "version": 1}]  # exactly the version the studio named
    await hass.async_block_till_done()
    assert len(docs(mqtt_mock)) == before  # nothing reached the panel
    listed = (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]
    assert (listed["screen"], listed["waiting"]) == (None, {"screen": SCREEN, "version": 1})

    assert (await yes(ws, hass, mqtt_mock))["report"] == {"t": "built"}
    assert docs(mqtt_mock)[-1]["root"]["text"] == "v1 {temp}"
    assert states(mqtt_mock)[-1]["temp"] == 21.5  # the canary sensor's value, not the studio's test value
    hass.states.async_set(CANARY, "23.0", {"unit_of_measurement": "°C", "device_class": "temperature"})
    await until(
        lambda: any(json.loads(p).get("temp") == 23.0 for p, _ in published(mqtt_mock, "dn/lumilang/patch") if p)
    )
    listed = (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]
    assert (listed["screen"], listed["following"], listed["waiting"]) == (SCREEN, True, None)


async def test_a_followed_version_waits_and_the_newest_takes_the_place(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    await show(ws, cloud, hass, mqtt_mock, follow=True)
    before = len(docs(mqtt_mock))
    await saved(cloud, 2)
    await until(lambda: waits(hass) == [2])
    assert studio_on[-1] == {"screen": SCREEN, "version": 2, "follow": True}  # the saved version, as a follow
    (first,) = hass.data[STUDIO].waiting()
    assert first["newer"] and first["follow"]
    await saved(cloud, 3)
    await until(lambda: waits(hass) == [3])  # one a panel, never a pile
    await saved(cloud, 2)  # a late one
    await asyncio.sleep(0.1)
    assert waits(hass) == [3]
    late = await call(ws, type="lumilang/studio/answer", entry_id=first["id"], show=True)
    assert late["error"]["code"] == "not_waiting"  # a yes counts for the version that was looked at
    await hass.async_block_till_done()
    assert len(docs(mqtt_mock)) == before and docs(mqtt_mock)[-1]["root"]["text"] == "v1 {temp}"
    await yes(ws, hass, mqtt_mock)
    assert docs(mqtt_mock)[-1]["root"]["text"] == "v3 {temp}"
    assert hass.data[STUDIO]._panels()[0].screen["studio_follow"] is True

    # A version an AI client wrote: the hub refuses it to a follow, and nothing waits
    cloud.hook = lambda op, args: ("screen_not_followed", "send it to show it") if op == proto.SCREEN_GET else None
    await saved(cloud, 4)
    await asyncio.sleep(0.2)
    assert waits(hass) == []


async def test_a_no_shows_nothing_and_the_next_version_asks_again(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    await show(ws, cloud, hass, mqtt_mock, follow=True)
    before = len(docs(mqtt_mock))
    await saved(cloud, 2)
    await until(lambda: waits(hass) == [2])
    (waiting,) = hass.data[STUDIO].waiting()
    await ok(ws, type="lumilang/studio/answer", entry_id=waiting["id"], show=False)
    assert waits(hass) == [] and len(docs(mqtt_mock)) == before
    await saved(cloud, 3)
    await until(lambda: waits(hass) == [3])


async def test_following_is_turned_off_at_once_and_on_without_a_picture(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    """The studio has no call that only turns it: it sends the screen again."""
    await show(ws, cloud, hass, mqtt_mock)
    before, fetched = len(docs(mqtt_mock)), len(studio_on)
    for follow in (True, False):
        assert (await send(cloud, follow=follow))["result"]["waiting"] is False
        assert (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]["following"] is follow
    assert (len(docs(mqtt_mock)), len(studio_on), waits(hass)) == (before, fetched, [])
    await send(cloud, follow=True)
    assert (await send(cloud, version=2))["result"]["waiting"]  # another version waits, but follows no more
    assert (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]["following"] is False
    # and other devices for the version that is up are another picture: they wait too
    assert (await send(cloud, mapping={"values": {"temp": "sensor.other_1"}}))["error"]["code"] == "value_not_shared"
    assert (await send(cloud, mapping={"controls": {"lamp": "light.a.toggle"}}))["result"]["waiting"]


async def test_connecting_a_followed_design_ends_following_and_says_so(
    ws,  # noqa: F811
    hass,
    cloud,  # noqa: F811
    mqtt_mock,
    studio_on,
    panel_entry,
    tmp_path,
):
    hass.config.config_dir = str(tmp_path)
    hass.states.async_set("light.a", "on", {"friendly_name": "Table lamp"})
    assert (await send(cloud, follow=True, mapping={"controls": {}, "values": {"temp": CANARY}}))["ok"]
    await yes(ws, hass, mqtt_mock)
    (row,) = (await ok(ws, type="lumilang/panels/list"))["panels"]
    assert row["connect"]["follows"] is True  # what the sheet's note goes by
    await saved(cloud, 2)
    await until(lambda: waits(hass) == [2])
    mapping = {"values": {"temp": CANARY}, "controls": {}}
    done = await ok(ws, type="lumilang/screens/connect", panel_id="disp-b2", mapping=mapping, allow=[])
    assert done["shown"], done
    assert panel_entry.runtime_data.file == done["file"]
    await until(lambda: hass.data[STUDIO].queue == [])  # what waited only because it followed
    assert (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]["following"] is False
    (row,) = (await ok(ws, type="lumilang/panels/list"))["panels"]
    assert "follows" not in row["connect"]
    await saved(cloud, 3)
    await asyncio.sleep(0.2)
    assert waits(hass) == [] and panel_entry.runtime_data.file == done["file"]
    assert (await send(cloud, version=3))["result"]["waiting"]  # sent again, it asks


async def test_the_person_reads_what_it_asks_for(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    asked = screen()
    asked["document"] = json.dumps(
        {
            "lumilang": 1,
            "id": "hall",
            "root": {
                "type": "col",
                "children": [
                    {"type": "image", "id": "p", "src": "https://pictures.example/a.png"},
                    {"type": "label", "id": "t", "text": "{temp}"},
                ],
            },
        }
    )
    serve(cloud, lambda: asked)
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    hass.states.async_set("light.a", "on", {"friendly_name": "Table lamp"})
    assert (await send(cloud, mapping={"controls": {"lamp": "light.a.toggle"}}))["result"]["buttons_waiting"] == 1
    (waiting,) = (await ok(ws, type="lumilang/assist/list"))["waiting"]
    assert (waiting["panel"], waiting["display"]["w"], waiting["newer"]) == ("Kitchen panel", 480, False)
    assert waiting["buttons"] == [{"verb": "lamp", "name": "Table lamp", "control": "toggle"}]
    assert waiting["links"] == ["https://pictures.example/a.png"]
    assert waiting["reads"] == [hass.states.get(CANARY).name]
    assert "document" not in waiting


async def test_its_picture_has_the_shared_values_and_no_linked_picture(
    hass,
    hass_ws_client,
    ws,  # noqa: F811
    cloud,  # noqa: F811
    mqtt_mock,
    panel_entry,
):
    linked = screen()
    doc = json.loads(linked["document"])
    press = {"type": "button", "id": "b", "text": "Lamp", "on": {"tap": "lamp"}}
    picture = {"type": "image", "id": "p", "src": "https://pictures.example/a.png"}
    doc["root"] = {"type": "col", "children": [picture, doc["root"], press]}
    linked["document"] = json.dumps(doc)
    serve(cloud, lambda: linked)
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    before = len(docs(mqtt_mock))
    assert (await send(cloud, mapping={"controls": {"lamp": "light.a.toggle"}}))["ok"]
    (waiting,) = hass.data[STUDIO].waiting()
    looking = await hass_ws_client(hass)
    look = {"type": "lumilang/assist/try", "entry_id": waiting["id"], "acts": True, "session": "look"}
    await looking.send_json({"id": 1, **look})
    assert (await looking.receive_json())["success"]
    got = {}
    while "dn/lumilang/state" not in got:
        event = (await looking.receive_json())["event"]
        got |= {event["leaf"]: event["payload"]} if "leaf" in event else {}
    assert json.loads(got["dn/lumilang/state"])["temp"] == 21.5
    assert "pictures.example" not in got["dn/lumilang/doc"]
    drawn = json.loads(got["dn/lumilang/doc"])["root"]["children"][-1]
    assert drawn == press  # drawn as it looks once it is allowed, not dimmed: the person is to judge it
    assert len(docs(mqtt_mock)) == before  # looking at it shows nothing on the panel
    toggled = async_mock_service(hass, "light", "toggle")
    tap = json.dumps({"v": "lamp", "doc": "hall"})
    await looking.send_json(
        {"id": 2, "type": "lumilang/designs/try_emit", "session": "look", "leaf": "up/lumilang/emit", "payload": tap}
    )
    while (reply := await looking.receive_json())["type"] != "result":
        pass
    await hass.async_block_till_done()
    assert reply["success"] and not toggled  # a tap in the picture runs nothing, whatever the page said about acting
    for number, act in enumerate(({"type": "try_act", "on": True}, {"type": "try_confirm", "token": "x"}), 3):
        await looking.send_json({"id": number, "session": "look", **act, "type": f"lumilang/assist/{act['type']}"})
        while (reply := await looking.receive_json())["type"] != "result":
            pass
        assert reply["error"]["code"] == "not_found"  # nor can it be told to


async def test_what_waits_outlasts_a_restart_and_runs_out(ws, hass, cloud, mqtt_mock, studio_on, freezer):  # noqa: F811
    await send(cloud)
    freezer.tick(SAVE_DELAY + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    again = Studio(hass, None)
    await again.async_load()
    assert [e["version"] for e in again.queue] == [1]
    notices = hass.data["persistent_notification"]
    assert [i for i in notices if i.startswith("lumilang_show")] == ["lumilang_show_disp-b2"]
    freezer.tick(WAITS + timedelta(seconds=1))
    assert waits(hass) == []  # no yes counts any more
    async_fire_time_changed(hass)
    await until(lambda: hass.data[STUDIO].queue == [])
    assert not [i for i in notices if i.startswith("lumilang_show")]


async def test_a_yes_checks_what_is_shared_now(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    await send(cloud)
    before = len(docs(mqtt_mock))
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["light"]})
    (waiting,) = hass.data[STUDIO].waiting()
    refused = await call(ws, type="lumilang/studio/answer", entry_id=waiting["id"], show=True)
    assert refused["error"]["code"] == "value_not_shared" and len(docs(mqtt_mock)) == before


async def test_a_sender_in_a_loop_is_refused_and_leaves_the_design_that_waits(ws, hass, cloud, studio_on, monkeypatch):  # noqa: F811
    lines, told = async_capture_events(hass, "logbook_entry"), []
    hass.data[HISTORY].async_listen(lambda: told.append(1))
    await send(cloud)
    (first,) = hass.data[STUDIO].waiting()
    for _ in range(10):  # the same design again asks nothing new
        assert (await send(cloud))["result"]["waiting"]
    assert hass.data[STUDIO].waiting() == [first] and len(studio_on) == 1
    assert (len(lines), len(told)) == (1, 1)
    codes = [(await send(cloud, version=v)).get("error", {}).get("code") for v in range(2, 12)]
    assert codes == [None] * (BURST - 1) + ["relay-limit"] * (11 - BURST)
    assert waits(hass) == [BURST] and (len(lines), len(told)) == (BURST, BURST)
    assert len(studio_on) == BURST  # nor is a refused one fetched
    monkeypatch.setattr("custom_components.lumilang.studio.REFILL", 0.01)
    await asyncio.sleep(0.05)
    assert (await send(cloud, version=20))["ok"]


async def test_turning_following_off_holds_even_when_the_question_is_refused(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    studio = hass.data[STUDIO]
    await send(cloud, follow=True)
    before = studio.queue[0]["id"]
    studio._budget["disp-b2"] = (0.0, time.monotonic())
    assert (await send(cloud, follow=False))["result"]["waiting"]  # the same design: only following ends
    assert (await send(cloud, version=2, follow=False))["error"]["code"] == "relay-limit"
    assert [(e["id"], e["version"], e["follow"]) for e in studio.queue] == [(before, 1, False)]
    await yes(ws, hass, mqtt_mock)
    assert studio._panels()[0].screen["studio_follow"] is False

    studio._budget.clear()
    await send(cloud, follow=True)
    await saved(cloud, 2)
    await until(lambda: waits(hass) == [2])
    studio._budget["disp-b2"] = (0.0, time.monotonic())
    assert (await send(cloud, version=3, follow=False))["error"]["code"] == "relay-limit"
    assert studio.queue == [] and "lumilang_show_disp-b2" not in hass.data["persistent_notification"]


async def test_a_queue_from_before_a_crash_is_never_asked_under_another_account(ws, hass, cloud, studio_on):  # noqa: F811
    studio = hass.data[STUDIO]
    await send(cloud)
    old = list(studio.queue)
    with patch.object(studio._waits, "async_save", wraps=studio._waits.async_save) as written:
        await studio.async_allow(False, None)
    written.assert_awaited_once_with([])  # at once, not within the delay
    await studio.async_allow(True, {"domains": ["sensor"]})
    studio.queue = [{**old[0], "account": "another"}]
    assert studio.waiting() == [] and studio.asked(old[0]["id"]) is None
    studio.queue = old
    assert waits(hass) == [1]


async def test_versions_that_cannot_be_taken_are_fetched_no_more_often(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    await show(ws, cloud, hass, mqtt_mock, follow=True)
    cloud.hook = lambda op, args: ("screen_not_followed", "no") if op == proto.SCREEN_GET else None
    fetches = lambda: sum(ask["op"] == proto.SCREEN_GET for ask in cloud.seen)  # noqa: E731
    before = fetches()
    for version in range(2, 20):
        hass.data[STUDIO].on_saved({"screen": SCREEN, "version": version})
        await asyncio.sleep(0.02)
    assert 0 < fetches() - before < BURST


async def test_many_saves_ask_once_about_the_newest(ws, hass, cloud, mqtt_mock, studio_on):  # noqa: F811
    await show(ws, cloud, hass, mqtt_mock, follow=True)
    fetched, tasks = len(studio_on), []
    make = hass.async_create_background_task
    with patch.object(
        hass, "async_create_background_task", side_effect=lambda *a, **k: tasks.append(a[1]) or make(*a, **k)
    ):
        for version in range(2, 60):
            hass.data[STUDIO].on_saved({"screen": SCREEN, "version": version})
    assert len(tasks) == 1
    await until(lambda: waits(hass) == [59])
    assert len(studio_on) - fetched <= 2


async def test_what_ended_or_changed_while_a_design_was_fetched_counts(ws, hass, cloud, studio_on, monkeypatch):  # noqa: F811
    studio, fetched = hass.data[STUDIO], Studio._fetched
    meanwhile = []

    async def slow(self, *args, **kwargs):
        entry = await fetched(self, *args, **kwargs)
        if meanwhile:
            await meanwhile.pop()()
        return entry

    monkeypatch.setattr(Studio, "_fetched", slow)
    ask = lambda version: studio.handle(proto.PANEL_SHOW, {"panel": "disp-b2", "screen": SCREEN, "version": version})  # noqa: E731
    clear = lambda: studio.handle(proto.PANEL_CLEAR, {"panel": "disp-b2"})  # noqa: E731
    for during, code, left in (
        (lambda: ask(2), "superseded", [2]),  # the later request stands, though it was fetched first
        (clear, "superseded", []),
        (lambda: studio.async_allow(False, None), "consent_missing", []),
    ):
        meanwhile.append(during)
        with pytest.raises(RelayError) as refused:
            await ask(1)
        assert refused.value.code == code
        assert [e["version"] for e in studio.queue] == left


@pytest.mark.parametrize(
    ("change", "mapping", "code"),
    [
        ({"version": "1"}, None, "bad_answer"),
        ({"version": 2}, None, "bad_answer"),  # not the one that was asked for
        ({"state": {"a": "\ud800"}}, None, "bad_document"),  # half a character: no store and no page can write it
        ({"state": {"a": "x" * MAX_MESSAGE}}, None, "too_large"),  # more than a panel's link carries
        ({}, {"controls": {"lamp": "The front door stays shut"}}, "bad_args"),
        ({}, {"controls": {"lamp": "light.a"}}, "bad_args"),
        ({}, {"controls": {f"v{i}": "light.a.toggle" for i in range(MOST + 1)}}, "too_large"),
    ],
)
async def test_a_question_nobody_could_read_or_keep_is_refused(ws, hass, cloud, panel_entry, change, mapping, code):  # noqa: F811
    serve(cloud, lambda: {**screen(), **change})
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    assert (await send(cloud, **({"mapping": mapping} if mapping else {})))["error"]["code"] == code
    assert hass.data[STUDIO].queue == []


async def test_the_addresses_it_names_are_limited(ws, hass, cloud, panel_entry):  # noqa: F811
    images = [{"type": "image", "id": f"p{i}", "src": f"https://pictures.example/{i}.png"} for i in range(MOST + 1)]
    document = json.dumps({"lumilang": 1, "id": "hall", "root": {"type": "col", "children": images}})
    serve(cloud, lambda: {**screen(), "document": document, "values": {}})
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    assert (await send(cloud))["error"]["code"] == "too_large"


async def test_only_an_admin_answers(ws, hass, cloud, studio_on, hass_ws_client, hass_read_only_access_token):  # noqa: F811
    await send(cloud)
    (waiting,) = hass.data[STUDIO].waiting()
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "lumilang/studio/answer", "entry_id": waiting["id"], "show": True})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
    for op in ("studio/answer", "studio.answer", "panel.answer"):  # and no call of the cloud does
        assert not (await cloud.ask(op, entry_id=waiting["id"], show=True))["ok"]
    assert waits(hass) == [1]


async def test_a_value_outside_the_allowance_shows_nothing(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, lambda: screen(values={"temp": "lock.front"}))
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    before = len(docs(mqtt_mock))
    answer = await cloud.ask(proto.PANEL_SHOW, panel="disp-b2", screen=SCREEN)
    assert answer["error"]["code"] == "value_not_shared"
    unknown = await cloud.ask(proto.PANEL_SHOW, panel="disp-none", screen=SCREEN)
    assert unknown["error"]["code"] == "unknown_panel"
    assert len(docs(mqtt_mock)) == before


async def test_withdrawing_refuses_at_once_and_no_panel_follows_any_more(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, lambda: screen())
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    await show(ws, cloud, hass, mqtt_mock)
    await send(cloud, version=2)
    status = await ok(ws, type="lumilang/studio/allow", allowed=False)
    assert (status["allowed"], status["consent"], status["state"]) == (False, None, "online")  # the socket, no rights
    assert hass.data[STUDIO].data["account"] is None  # a later allow is the admin's again
    assert hass.data[STUDIO].queue == []  # nor does anything wait any more
    answer = await cloud.ask(proto.PANEL_SHOW, panel="disp-b2", screen=SCREEN)
    assert answer["error"]["code"] == "consent_missing"
    panel = hass.config_entries.async_get_entry(panel_entry.entry_id).runtime_data
    assert "studio" not in (panel.screen or {})
    before = len(docs(mqtt_mock))
    await cloud.ws.send_str(json.dumps({"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN}}))
    await asyncio.sleep(0.2)
    assert len(docs(mqtt_mock)) == before  # a save no longer reaches the panel


async def test_an_admin_allows_and_withdraws_it_in_the_settings(panel_ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    for allowed in (True, False):
        assert (await panel_ws("settings/set", studio={"allowed": allowed, "domains": ["sensor"]}))["success"]
        assert hass.data[STUDIO].data["allowed"] is allowed
    assert hass.data[STUDIO].data["consent"] is None


async def test_an_allowance_belongs_to_the_account_it_was_given_to(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, screen)
    await ok(ws, type="lumilang/studio/allow", allowed=True)  # no consent given: no entity is shared
    assert hass.data[STUDIO].data["consent"]["domains"] == []
    await cloud.connected.wait()
    hass.data[ACCOUNT] = FakeAccount(hass.data[ACCOUNT].base, "another-account")
    answer = await cloud.ask(proto.PANELS_LIST)
    assert answer["error"]["code"] == "consent_missing"  # another account linked later is not allowed by it


async def test_a_screen_sent_once_does_not_follow_a_later_save(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    asked = serve(cloud, screen)
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    await show(ws, cloud, hass, mqtt_mock)  # sent once, follow off (the default)
    before, fetched = len(docs(mqtt_mock)), len(asked)
    saved = {"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN, "version": 2}}
    await cloud.ws.send_str(json.dumps(saved))
    await asyncio.sleep(0.2)
    assert (len(docs(mqtt_mock)), len(asked)) == (before, fetched)  # not even fetched
    assert (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]["following"] is False


async def test_only_an_admin_allows_the_studio(hass, hass_ws_client, hass_read_only_access_token, panel_entry):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    asked = {"type": "lumilang/studio/allow", "allowed": True, "consent": {"domains": ["sensor"]}}
    await client.send_json({"id": 1, **asked})
    answer = await client.receive_json()
    assert (answer["success"], answer["error"]["code"]) == (False, "unauthorized")
    assert hass.data[STUDIO].data["allowed"] is False

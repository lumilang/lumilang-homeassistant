"""HA-176: how long an assistant may read this home is chosen with Connect, holds here whatever the hub does, is told to
the person when somebody takes the connection, and is extended by the person alone. And nothing an assistant does over
its connection reaches a panel."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import time

from homeassistant.components import persistent_notification
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import link as links, relay_protocol as proto
from custom_components.lumilang.designs import DESIGNS

from .conftest import published
from .test_assistant_grants import listed, reads, reconnect, settled, status
from .test_controls import calls, home  # noqa: F401
from .test_relay import SHOT, T, call, cloud, ok, ws  # noqa: F401 - the fixtures

HOUR, DAY = 3600, 86400


async def chosen(ws, lifetime: int | None = DAY) -> str:
    shown = await ok(ws, type=f"{T}/preview", consent={"all": True})
    how = {"lifetime_s": lifetime} if lifetime else {}
    made = await ok(ws, type=f"{T}/create", kind="account", accepted=shown["sha"], consent=shown["consent"], **how)
    return made["link_id"]


async def taken(ws, hass, cloud, lifetime: int | None = DAY, client: str = "https://a.example/client") -> str:
    link = await chosen(ws, lifetime)
    await cloud.arrive(client)
    await settled(lambda: hass.data[links.ASSISTANTS].grants[link].name)
    return link


async def later(hass, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_the_chosen_time_begins_when_an_assistant_takes_it_and_ends_it(ws, hass, cloud, freezer):
    """Planted: `handle` without the look at the clock. Watched: the assistant read the home after its time was up."""
    start = time.time()
    link = await chosen(ws, 7 * DAY)
    row = listed(await status(ws))[link]
    assert row["expires_at"] == pytest.approx(start + DAY, abs=2) and row["lifetime_s"] == 7 * DAY
    await later(hass, freezer, DAY - HOUR)  # far past ten minutes, and it still waits
    await cloud.arrive()
    await settled(lambda: hass.data[links.ASSISTANTS].grants[link].name)
    row = listed(await status(ws))[link]
    assert row["expires_at"] == pytest.approx(time.time() + 7 * DAY, abs=2) and row["ended"] is False
    assert await reads(cloud, link)
    hass.data[links.ASSISTANTS].grants[link].until = time.time()  # the moment itself, before any timer ran
    assert not await reads(cloud, link)


async def test_one_that_waits_in_another_home_is_shown_and_ended_or_replaced_only_when_the_person_says_so(
    ws, hass, cloud
):
    away = {"home": 2, "created": time.time(), "lifetime": DAY}
    cloud.grants["a" * 32] = dict.fromkeys(("claimed", "used", "client", "name", "wanted")) | away
    shown = await ok(ws, type=f"{T}/preview", consent={"all": True})
    ask = {"type": f"{T}/create", "kind": "account", "accepted": shown["sha"], "consent": shown["consent"]}
    assert (await call(ws, **ask, lifetime_s=DAY))["error"]["code"] == "grant_waiting"
    assert (await status(ws))["unknown"] == [{"id": "a" * 32, "kind": "account", "name": None, "waits": True}]
    first = (await ok(ws, **ask, lifetime_s=DAY, replace=True))["link_id"]
    assert set(cloud.grants) == {first} and (await status(ws))["unknown"] == []
    await cloud.ws.send_str(json.dumps({"t": "evt", "name": proto.EVENT_GRANT_ENDED, "args": {"grant_id": first}}))
    await settled(lambda: first not in hass.data[links.ASSISTANTS].grants)


async def test_ending_one_an_assistant_of_the_other_home_just_took_says_so(ws, hass, cloud):
    """Planted: `_end` treats the refusal as an outage. Watched: it stood in the list as being ended for good."""
    away = {"home": 2, "created": time.time(), "lifetime": DAY}
    cloud.grants["a" * 32] = dict.fromkeys(("claimed", "used", "client", "name", "wanted")) | away
    shown = await ok(ws, type=f"{T}/preview", consent={"all": True})
    ask = {"type": f"{T}/create", "kind": "account", "accepted": shown["sha"], "consent": shown["consent"]}
    assert (await call(ws, **ask, lifetime_s=DAY))["error"]["code"] == "grant_waiting"
    cloud.resolve("https://b.example/client", "B")
    assert (await call(ws, type=f"{T}/revoke", link_id="a" * 32))["error"]["code"] == "grant_taken"
    assert "a" * 32 in cloud.grants and hass.data[links.ASSISTANTS].ending == {}


async def test_an_assistant_just_ended_is_let_in_again_only_by_the_person(ws, hass, cloud):
    link = await taken(ws, hass, cloud)
    await ok(ws, type=f"{T}/revoke", link_id=link)
    again = await chosen(ws)
    await cloud.arrive()
    await settled(lambda: hass.data[links.ASSISTANTS].grants[again].elsewhere)
    row = listed(await status(ws))[again]
    assert row["elsewhere"] == {"name": "Assistant A", "host": "a.example", "revoked": True} and not row["first_seen"]
    await ok(ws, type=f"{T}/move", link_id=again)
    row = listed(await status(ws))[again]
    assert row["expires_at"] == pytest.approx(time.time() + DAY, abs=2) and row["host"] == "a.example"


async def test_the_time_runs_from_the_first_call_when_nobody_said_who_took_it(ws, hass, cloud, freezer):
    """Planted: `handle` leaves the end empty. Watched: the assistant read on for good, as the hub never said a word."""
    link = await chosen(ws)
    cloud.hook = lambda op, args: {"grants": []} if op == proto.GRANT_LIST else None
    hass.data[links.ASSISTANTS].grants[link].told = True  # no news, and nothing asks for it
    assert await reads(cloud, link)
    assert listed(await status(ws))[link]["expires_at"] == pytest.approx(time.time() + DAY, abs=2)
    freezer.tick(timedelta(seconds=DAY + 1))  # the clock alone, before any timer ran
    assert not await reads(cloud, link)


async def test_the_service_cannot_lengthen_what_the_person_chose(ws, hass, cloud):
    """Planted: the hub's end taken as it is. Watched: a day became a year, at the claim, later and with Extend."""
    far = datetime.fromtimestamp(time.time() + 365 * DAY, UTC).isoformat()

    async def says(link: str, **row) -> float:
        args = {"grant_id": link, "claimed_at": datetime.fromtimestamp(time.time(), UTC).isoformat(), **row}
        await cloud.ws.send_str(json.dumps({"t": "evt", "name": proto.EVENT_GRANT_CLAIMED, "args": args}))
        await settled(lambda: hass.data[links.ASSISTANTS].grants[link].name)
        await hass.async_block_till_done()
        return listed(await status(ws))[link]["expires_at"]

    link, day = await chosen(ws), pytest.approx(time.time() + DAY, abs=3)
    assert await says(link, name="A", until=far, claimed_at=far) == day
    assert await says(link, name="A", until=far) == day
    cloud.hook = lambda op, args: {"grant_id": link, "until": far} if op == proto.GRANT_EXTEND else None
    got = await ok(ws, type=f"{T}/extend", link_id=link, lifetime_s=3 * DAY)
    assert got["expires_at"] == pytest.approx(time.time() + 3 * DAY, abs=3)
    assert await says(link, until=far) == pytest.approx(time.time() + 3 * DAY, abs=3)


async def test_an_ended_connection_stays_in_the_list_and_is_extended_for_the_same_assistant(ws, hass, cloud, freezer):
    link = await taken(ws, hass, cloud)
    await later(hass, freezer, DAY + 1)
    row = listed(await status(ws))[link]
    assert row["ended"] is True and row["name"] == "Assistant A"
    await reconnect(hass, cloud)
    assert listed(await status(ws))[link]["ended"] is True and not await reads(cloud, link)
    got = await ok(ws, type=f"{T}/extend", link_id=link, lifetime_s=3 * DAY)
    assert got["expires_at"] == pytest.approx(time.time() + 3 * DAY, abs=2)
    row = listed(await status(ws))[link]
    assert row["ended"] is False and row["id"] == link and await reads(cloud, link)
    await later(hass, freezer, 3 * DAY + 1)
    assert listed(await status(ws))[link]["ended"] is True, "the new end holds too"
    await later(hass, freezer, proto.ENDED_KEPT + 1)
    assert link not in listed(await status(ws))


async def test_an_ended_connection_survives_a_restart_and_takes_no_ones_place(ws, hass, cloud, freezer):
    """Planted: `over` ones counted. Watched: four that had ended kept a person from connecting any assistant."""
    ended = [await taken(ws, hass, cloud, client=f"https://{n}.example/client") for n in range(links.MAX_ASSISTANTS)]
    await later(hass, freezer, DAY + 1)
    await hass.data[links.ASSISTANTS]._store.async_save(hass.data[links.ASSISTANTS]._kept())
    restarted = links.Assistants(hass)
    await restarted.async_load()
    assert set(restarted.grants) == set(ended) and all(grant.over() for grant in restarted.grants.values())
    assert not restarted._needed(), "nothing to serve: no socket for them"
    await restarted.async_stop()
    fresh = await chosen(ws)
    assert not listed(await status(ws))[fresh]["ended"]


@pytest.mark.parametrize("lifetime", [0, HOUR - 1, 14 * DAY + 1, "week", 3600.5])
async def test_no_other_time_is_taken(ws, hass, cloud, lifetime):
    link = await taken(ws, hass, cloud)
    shown = await ok(ws, type=f"{T}/preview")
    bad = await call(ws, type=f"{T}/create", kind="account", accepted=shown["sha"], lifetime_s=lifetime)
    assert bad["error"]["code"] == "invalid_format"
    bad = await call(ws, type=f"{T}/extend", link_id=link, lifetime_s=lifetime)
    assert bad["error"]["code"] == "invalid_format"


async def test_one_from_before_the_choice_stays_until_it_is_revoked(ws, hass, cloud, freezer):
    link = await taken(ws, hass, cloud, None)
    await later(hass, freezer, 400 * DAY)
    assert listed(await status(ws))[link]["expires_at"] is None and await reads(cloud, link)
    assert (await call(ws, type=f"{T}/extend", link_id=link, lifetime_s=DAY))["error"]["code"] == "unknown_link"


async def test_a_hub_that_knows_no_time_is_asked_the_old_way_and_the_end_still_holds(ws, hass, cloud, freezer):
    """Planted: the second ask without the end kept here. Watched: the person chose a day and it lasted for good."""
    cloud.timed = False
    cloud.unknown_ops.add(proto.GRANT_EXTEND)
    link = await taken(ws, hass, cloud)
    assert await reads(cloud, link)
    await later(hass, freezer, DAY + 1)
    assert listed(await status(ws))[link]["ended"] is True and not await reads(cloud, link)
    assert (await call(ws, type=f"{T}/extend", link_id=link, lifetime_s=DAY))["error"]["code"] == "op_unknown"


async def test_only_an_administrator_extends_and_only_while_signed_in(
    ws, hass, cloud, hass_ws_client, hass_read_only_access_token
):
    link = await taken(ws, hass, cloud)
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(guest, type=f"{T}/extend", link_id=link, lifetime_s=DAY))["error"]["code"] == "unauthorized"
    assert (await call(ws, type=f"{T}/extend", link_id="gone", lifetime_s=DAY))["error"]["code"] == "unknown_link"


async def test_the_person_is_told_who_took_the_connection_once(ws, hass, cloud):
    """Planted: told only by the event. Watched: a claim whose news was lost was never said."""
    notes = persistent_notification._async_get_or_create_notifications(hass)
    link = await chosen(ws)
    cloud.resolve("https://a.example/client", "[Claude](http://x.example) ![p](x)")  # taken, and the event never came
    assert await reads(cloud, link)
    await settled(lambda: f"lumilang_taken_{link}" in notes)
    said = notes[f"lumilang_taken_{link}"]["message"]
    assert "Claude" in said and "(`a.example`)" in said and "](http" not in said and "![" not in said
    persistent_notification.async_dismiss(hass, f"lumilang_taken_{link}")
    await reconnect(hass, cloud)
    await hass.async_block_till_done()
    assert f"lumilang_taken_{link}" not in notes, "said once"


async def test_the_note_goes_with_the_connection(ws, hass, cloud):
    notes = persistent_notification._async_get_or_create_notifications(hass)
    link = await taken(ws, hass, cloud)
    await settled(lambda: f"lumilang_taken_{link}" in notes)
    await ok(ws, type=f"{T}/revoke", link_id=link)
    assert f"lumilang_taken_{link}" not in notes


async def test_nothing_an_assistant_does_reaches_a_panel_or_a_device(
    ws, hass, cloud, home, calls, panel_entry, mqtt_mock
):
    """@req HA-176 Everything the hub can carry for a connection, asked with it: no panel is sent a screen, no design
    changes and no service runs. Planted: `handle` passes the studio's `panel.show` for a connection too. Watched: the
    studio was asked for it."""
    spec = {"pages": [{"tiles": [{"entity": "light.sofa"}]}]}
    design = await hass.data[DESIGNS].async_create({"name": "Abcd", "board": "dlc35010r", "spec": spec})
    link = await taken(ws, hass, cloud)
    before = list(published(mqtt_mock, "dn/lumilang/doc")), hass.data[DESIGNS].get(design["id"])["rev"]
    document = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "x"}}
    panel = panel_entry.unique_id or panel_entry.entry_id
    assert (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["ok"]
    assert (await cloud.ask(proto.SCREENS_READ, link_id=link, name="Abcd"))["ok"]
    sent = {"link_id": link, "document": document, "renderings": SHOT, "screen": "Abcd", "panel_id": panel}
    assert (await cloud.ask(proto.HISTORY_ADD, **sent, save={"name": "Abcd"}))["ok"]
    for op in (*proto.STUDIO_OPS, "panel.anything"):
        refused = await cloud.ask(op, **sent)
        assert refused["error"]["code"] == "unsupported", op
    await hass.async_block_till_done()
    assert (list(published(mqtt_mock, "dn/lumilang/doc")), hass.data[DESIGNS].get(design["id"])["rev"]) == before
    assert calls == []

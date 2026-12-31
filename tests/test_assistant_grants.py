"""One connected assistant, two ways in, one list (HA-80, HA-105), against the fake cloud of test_relay.

A grant that lasts until the person revokes it is a standing credential, so these tests are the ones that make the list
worth trusting: only a confirmed sign-in opens one, nothing is left by a connect that stops short, nothing the hub says
can add one, and a revoke holds until the hub has confirmed it. Each was watched failing with the fault it guards
planted; each docstring names that plant.
"""

# The fixtures of test_relay are used by name, which shadows the import of each: that is how pytest takes them.
# ruff: noqa: F811

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
import time

from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.lumilang import link as links, relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT, SIGNED_OUT, UNREACHABLE, Account
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.const import CONF_CLOUD, DEFAULT_CLOUD_URL, DOMAIN
from custom_components.lumilang.designs import DESIGNS

from .test_relay import FakeAccount, call, cloud, elsewhere, make, ok, until, ws  # noqa: F401  (fixtures)

T = f"{DOMAIN}/link"
STORE = f"{DOMAIN}.links"
ACCOUNT_KIND = proto.KIND_ACCOUNT

WANTED = {"name": "Assistant A", "host": "a.example", "revoked": False}


def listed(status: dict) -> dict[str, dict]:
    return {a["id"]: a for a in status["assistants"]}


async def status(ws) -> dict:
    return await ok(ws, type=f"{T}/status")


async def refused(ws, **ask) -> str:
    """Why a connect is refused after a look at what it would share."""
    shown = await ok(ws, type=f"{T}/preview")
    return (await call(ws, type=f"{T}/create", accepted=shown["sha"], **ask))["error"]["code"]


async def reads(cloud, link_id: str) -> bool:
    """Whether an assistant on that connection is told anything about the home."""
    answer = await cloud.ask(proto.BINDINGS_LIST, link_id=link_id)
    assert answer["ok"] or answer["error"]["code"] == "unknown_link"
    return answer["ok"] and bool(answer["result"]["entities"])


async def reconnect(hass, cloud) -> None:
    """Drop the socket and let it come up again, which is when Home Assistant asks the hub how things stand."""
    assistants = hass.data[links.ASSISTANTS]
    await assistants.relay.async_close()
    assert await assistants._resync(dial=True)


async def settled(done) -> None:
    """Wait with the clock frozen, where a sleep never ends: only yield to the loop."""
    for _ in range(100_000):
        if done():
            return
        await asyncio.sleep(0)
    raise AssertionError("never settled")


def deaf(cloud, *ops: str) -> None:
    """A hub that does what it is asked and whose answer never comes: Home Assistant can't know that it did."""

    def hook(op, args):
        if op in ops:
            cloud.reply(op, args)
            return ("timeout", "no answer")
        return None

    cloud.hook = hook


async def test_a_sign_in_that_is_cancelled_or_abandoned_leaves_no_grant_behind(ws, hass, cloud, hass_storage):
    """@req HA-105 Planted: the `no_account` refusal in `create` removed. Watched: the hub was asked for a grant with
    nobody signed in, and refused it (`account_needed`)."""
    del hass.data[ACCOUNT]
    assert await refused(ws) == "no_account"
    # Abandoning the look (the person reads what it shares and closes the page) opens nothing either, and neither does
    # coming back with a hash of what was shown before something changed.
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    stale = await call(ws, type=f"{T}/create", accepted="0" * 64)
    assert stale["error"]["code"] == "consent_stale"
    assert cloud.seen == [] and cloud.grants == {} and cloud.alive == []
    assert (await status(ws))["assistants"] == [] and STORE not in hass_storage


@pytest.mark.parametrize(
    ("before", "found", "code"),
    [
        (SIGNED_OUT, None, "no_account"),
        ("signed_in", SIGNED_OUT, "no_account"),  # signed out elsewhere since the page was opened
        ("signed_in", UNREACHABLE, "account_unreachable"),
        ("something_new", None, "account_unreachable"),
    ],
)
async def test_only_a_sign_in_the_service_confirms_now_opens_a_grant(ws, hass, cloud, before, found, code):
    """@req HA-105 Planted: `_verified` tests that an account object exists. Watched: all four went
    past it; what refused the signed-out ones was the relay, one layer later and with another code."""
    account = hass.data[ACCOUNT]
    account.state, account.found = before, found
    assert await refused(ws) == code
    assert cloud.grants == {} and not [f for f in cloud.seen if f["op"] == proto.GRANT_CREATE]
    shown = await status(ws)  # the page goes by the same state
    assert shown["signed_in"] is None and shown["account_state"] == account.state


async def test_an_account_is_not_signed_in_before_the_service_has_said_so(hass):
    """@req HA-105 Planted: `Account` starts as signed in. Watched: a page opened before the first answer said so."""
    entry = type("Entry", (), {"data": {"url": "https://lumilang.example"}, "entry_id": "e"})()
    assert Account(hass, entry).state == UNREACHABLE


async def test_a_waiting_connection_is_taken_by_one_assistant_and_named_by_what_it_says(ws, hass, cloud):
    """@req HA-105 Planted: the hub's `grant.claimed` is not read. Watched: the row went on waiting."""
    made = await make(ws, kind=ACCOUNT_KIND)
    row = listed(await status(ws))[made["link_id"]]
    assert row["first_seen"] is None and row["name"] is None
    assert row["expires_at"] == pytest.approx(time.time() + 600, abs=5)
    assert await cloud.arrive(name="Assis\u202etant\nA " + "x" * 200) == made["link_id"]
    await until(lambda: hass.data[links.ASSISTANTS].grants[made["link_id"]].first_seen)
    row = listed(await status(ws))[made["link_id"]]
    assert row["name"].startswith("Assis tant A xxx") and len(row["name"]) == links.MAX_NAME
    assert row["expires_at"] is None and row["last_used"]
    assert await cloud.arrive("https://b.example/client", "Assistant B") == "relay-grant-taken"


async def test_every_grant_stands_in_the_list_and_nothing_the_hub_says_can_add_one(ws, hass, cloud):
    """@req HA-105 Planted: a row of the hub's list becomes a grant, as `_adopt` once did. Watched: 60 invented rows
    stood as connected assistants, and the person's own was refused for the limit."""
    mine = await make(ws, kind=ACCOUNT_KIND)
    await cloud.arrive()
    for n in range(60):
        cloud.grants[f"{n:032x}"] = {
            "home": 1,
            "wanted": None,
            "created": 1.0,
            "claimed": 1.0,
            "used": 1.0,
            "client": str(n),
            "name": f"No {n}",
        }
    await reconnect(hass, cloud)
    shown = await status(ws)
    assert set(listed(shown)) == {mine["link_id"]}
    assert len(shown["unknown"]) == links.MAX_UNKNOWN and shown["unknown_count"] == 60  # what is left out is counted
    stranger = shown["unknown"][0]["id"]
    assert not await reads(cloud, stranger) and await reads(cloud, mine["link_id"])
    # It is ended from the list, with no storage editing, and connecting another one is not in its way.
    assert await ok(ws, type=f"{T}/revoke", link_id=stranger) == {"confirmed": True}
    assert stranger not in cloud.grants and (await status(ws))["unknown_count"] == 59
    cloud.grants = {mine["link_id"]: cloud.grants[mine["link_id"]]}
    assert (await make(ws, kind=ACCOUNT_KIND))["link_id"] in cloud.grants


async def test_a_connect_whose_answer_never_came_is_ended_and_not_left_behind(ws, hass, cloud):
    """@req HA-105 Planted: the id is not written down before the hub is asked. Watched: the hub kept a grant that no
    list in Home Assistant showed, open to the next assistant that signed in."""
    deaf(cloud, proto.GRANT_CREATE)
    assert await refused(ws) == "timeout"
    (orphan,) = cloud.grants
    shown = await status(ws)
    assert shown["assistants"] == [] and [row["id"] for row in shown["ending"]] == [orphan]
    assert not await reads(cloud, orphan)
    cloud.hook = lambda op, args: None
    await reconnect(hass, cloud)
    assert cloud.grants == {} and (await status(ws))["ending"] == []


async def test_a_refused_connect_leaves_nothing_to_end(ws, hass, cloud):
    """@req HA-105 One waits at a time: the hub's refusal is said, and nothing is kept for it."""
    await make(ws, kind=ACCOUNT_KIND)
    assert await refused(ws) == "grant_waiting"
    assert (await status(ws))["ending"] == [] and len(cloud.grants) == 1


async def test_a_design_is_handed_over_by_a_trial_link_alone(ws, hass, cloud):
    """@req HA-105 An account's grant has no pad to put it in: it is refused before anything is asked of the hub."""
    design = await hass.data[DESIGNS].async_create(
        {"name": "Hall", "board": "dlc35010r", "spec": {"pages": [{"tiles": []}]}}
    )
    assert await refused(ws, design_id=design["id"]) == "design_by_link"
    assert cloud.seen == []


async def test_a_hub_without_account_grants_says_so_and_a_trial_link_still_works(ws, hass, cloud):
    """@req HA-105 An older hub: the refusal is a plain sentence, and the grants it knows nothing of are not dropped."""
    kept = await make(ws, kind=ACCOUNT_KIND)
    await cloud.arrive()
    cloud.unknown_ops = {proto.GRANT_CREATE, proto.GRANT_LIST, proto.GRANT_REVOKE}
    shown = await ok(ws, type=f"{T}/preview")
    error = (await call(ws, type=f"{T}/create", accepted=shown["sha"]))["error"]
    assert error["code"] == "op_unknown" and "does not support" in error["message"]
    await reconnect(hass, cloud)
    trial = await make(ws)
    assert set(listed(await status(ws))) == {kept["link_id"], trial["link_id"]}


@pytest.mark.parametrize("kind", [ACCOUNT_KIND, proto.KIND_TRIAL])
async def test_revoking_ends_what_that_assistant_can_read(ws, hass, cloud, kind):
    """@req HA-105 Planted: `revoke` tells the hub and skips `_forget`. Watched: `bindings.list` still answered with
    the home's entities after the person had revoked it."""
    made = await make(ws, kind=kind)
    assert await reads(cloud, made["link_id"])
    other = await make(ws)  # keeps the socket, so the assistant can go on asking
    assert await ok(ws, type=f"{T}/revoke", link_id=made["link_id"]) == {"confirmed": True}
    assert not await reads(cloud, made["link_id"])
    assert set(listed(await status(ws))) == {other["link_id"]}


@pytest.mark.parametrize("kind", [ACCOUNT_KIND, proto.KIND_TRIAL])
async def test_a_revoke_the_hub_did_not_confirm_holds_over_a_restart_and_is_asked_again(
    ws, hass, cloud, hass_storage, kind
):
    """@req HA-105 Planted: `revoke` forgets and keeps no mark. Watched: after the restart the hub still held it, and
    nothing in Home Assistant said so or asked again."""
    made, other = await make(ws, kind=kind), await make(ws)
    cloud.hook = lambda op, args: ("timeout", "no") if op in (proto.GRANT_REVOKE, proto.LINK_REVOKE) else None
    assert await ok(ws, type=f"{T}/revoke", link_id=made["link_id"]) == {"confirmed": False}
    shown = await status(ws)
    assert [row["id"] for row in shown["ending"]] == [made["link_id"]] and set(listed(shown)) == {other["link_id"]}
    assert not await reads(cloud, made["link_id"])
    await reconnect(hass, cloud)  # the hub lists it still: it stays revoked, and is no unknown one either
    shown = await status(ws)
    assert len(shown["ending"]) == 1 and shown["unknown"] == [] and set(listed(shown)) == {other["link_id"]}
    restarted = links.Assistants(hass)  # what the next start loads
    await restarted.async_load()
    assert [row["id"] for row in restarted.status()["ending"]] == [made["link_id"]]
    cloud.hook = lambda op, args: None
    assert await restarted._resync(dial=True)
    assert restarted.ending == {} and made["link_id"] not in {**cloud.grants, **dict.fromkeys(cloud.alive)}
    await restarted.async_stop()


async def test_an_unconfirmed_revoke_is_asked_again_with_nothing_else_going_on(ws, hass, cloud, freezer):
    """@req HA-105 Planted: `_end_later` arms nothing. Watched: the hub was never asked again until a restart."""
    made = await make(ws, kind=ACCOUNT_KIND)
    cloud.hook = lambda op, args: ("timeout", "no") if op == proto.GRANT_REVOKE else None
    await ok(ws, type=f"{T}/revoke", link_id=made["link_id"])
    cloud.hook = lambda op, args: None
    freezer.tick(timedelta(seconds=links.END_RETRY + 1))
    async_fire_time_changed(hass)
    await settled(lambda: cloud.grants == {} and not hass.data[links.ASSISTANTS].ending)


async def test_an_assistant_of_a_replaced_home_moves_here_with_one_press(ws, hass, cloud):
    """@req HA-105 Planted: `move` does not take the answer in; `elsewhere` is not read. Watched: the row went on
    waiting; the page never named the assistant."""
    old = elsewhere(cloud)
    made = await make(ws, kind=ACCOUNT_KIND)
    assert listed(await status(ws))[made["link_id"]]["elsewhere"] is None
    assert await cloud.arrive() == old  # it keeps the home it has: Connect alone moves nothing
    await until(lambda: hass.data[links.ASSISTANTS].grants[made["link_id"]].elsewhere)
    row = listed(await status(ws))[made["link_id"]]
    assert row["elsewhere"] == WANTED and row["first_seen"] is None
    assert old in cloud.grants
    assert await hass.data[links.ASSISTANTS]._resync()  # a list read later says the same
    assert listed(await status(ws))[made["link_id"]]["elsewhere"] == WANTED
    assert await ok(ws, type=f"{T}/move", link_id=made["link_id"]) == {"moved": True}
    row = listed(await status(ws))[made["link_id"]]
    assert row["name"] == "Assistant A" and row["first_seen"] and row["expires_at"] is None and not row["elsewhere"]
    assert old not in cloud.grants and await cloud.arrive() == made["link_id"]
    assert await reads(cloud, made["link_id"])


async def test_a_move_nobody_waits_for_is_refused_and_one_away_from_here_is_said(ws, hass, cloud):
    """@req HA-105 Planted: `grant.moved` is not read. Watched: the assistant stood in the list and read nothing."""
    said = async_capture_events(hass, "logbook_entry")
    made = await make(ws, kind=ACCOUNT_KIND)
    reply = await call(ws, type=f"{T}/move", link_id=made["link_id"])
    assert reply["error"]["code"] == "grant_not_wanted"
    assert (await call(ws, type=f"{T}/move", link_id="f" * 32))["error"]["code"] == "unknown_link"
    await cloud.arrive()
    await until(lambda: hass.data[links.ASSISTANTS].grants[made["link_id"]].first_seen)
    event = {"t": "evt", "name": proto.EVENT_GRANT_MOVED, "args": {"grant_id": made["link_id"]}}
    await cloud.ws.send_str(json.dumps(event))
    await until(lambda: not hass.data[links.ASSISTANTS].grants)
    assert any("moved to another Home Assistant" in e.data["message"] for e in said)


@pytest.mark.parametrize("when", ["before the revoke", "after the revoke"])
async def test_a_revoke_is_not_called_confirmed_by_a_cloud_that_knows_another_account(ws, hass, cloud, when):
    """@req HA-105 Planted: `_strange` always says no. Watched: "the cloud confirmed that it is ended" in the logbook
    while the hub still held it under the account it was made with."""
    said = async_capture_events(hass, "logbook_entry")
    made = await make(ws, kind=ACCOUNT_KIND)

    async def switch() -> None:
        hass.data[ACCOUNT] = FakeAccount(hass.data[ACCOUNT].base, "another-entry")
        cloud.grants.clear()  # the hub shows and ends an account's own only
        await reconnect(hass, cloud)

    if when == "before the revoke":
        await switch()
        assert made["link_id"] not in listed(await status(ws))
    else:
        cloud.hook = lambda op, args: ("timeout", "no") if op == proto.GRANT_REVOKE else None
        assert await ok(ws, type=f"{T}/revoke", link_id=made["link_id"]) == {"confirmed": False}
        cloud.hook = lambda op, args: None
        await switch()
    lines = [e.data["message"] for e in said]
    assert not any("confirmed" in line or line.endswith(" ended") for line in lines), lines
    assert sum("another sign-in" in line for line in lines) == 1, lines
    shown = await status(ws)
    assert shown["ending"] == [] and made["link_id"] not in listed(shown)


async def test_a_trial_link_lapses_and_a_taken_grant_does_not(ws, hass, cloud, freezer):
    """@req HA-105 Planted: `_arm` given a timer for a grant with no end. Watched: the assistant that should last until
    it is revoked left the list on the next tick."""
    forever, trial = await make(ws, kind=ACCOUNT_KIND), await make(ws)
    await cloud.arrive()
    await settled(lambda: hass.data[links.ASSISTANTS].grants[forever["link_id"]].first_seen)
    for seconds in (700, 400 * 24 * 3600):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert set(listed(await status(ws))) == {forever["link_id"]}
    await reconnect(hass, cloud)
    assert await reads(cloud, forever["link_id"]) and not await reads(cloud, trial["link_id"])


async def test_a_grant_nobody_took_is_gone_after_ten_minutes(ws, hass, cloud, freezer):
    """@req HA-105 Planted: `unused` does nothing for an account's grant. Watched: it stood in the list for good."""
    waiting = await make(ws, kind=ACCOUNT_KIND)
    freezer.tick(timedelta(seconds=600 + links.GRACE + 1))
    async_fire_time_changed(hass)
    await settled(lambda: hass.data[links.ASSISTANTS].grants == {})
    assert cloud.grants == {} and not (await status(ws))["ending"], waiting


async def test_a_grant_taken_while_the_news_was_lost_is_not_dropped_at_the_end_of_the_wait(ws, hass, cloud, freezer):
    """@req HA-105 Planted: `unused` forgets without asking the hub. Watched: a connected assistant left the list."""
    made = await make(ws, kind=ACCOUNT_KIND)
    cloud.resolve("https://a.example/client", "Assistant A")  # taken, and the event never came
    freezer.tick(timedelta(seconds=600 + links.GRACE + 1))
    async_fire_time_changed(hass)
    await settled(lambda: hass.data[links.ASSISTANTS].grants[made["link_id"]].first_seen)
    assert listed(await status(ws))[made["link_id"]]["name"] == "Assistant A"


async def test_nothing_dials_the_cloud_again_once_home_assistant_stops(ws, hass, cloud):
    """@req HA-105 Planted: the relay closed, not stopped. Watched: a catch-up under way opened a new socket."""
    await make(ws, kind=ACCOUNT_KIND)
    assistants, dialled = hass.data[links.ASSISTANTS], len(cloud.auth)
    catching_up = hass.async_create_task(assistants._resync(dial=True))
    await assistants.async_stop()
    assert await catching_up is False and not await assistants._resync(dial=True)
    assert len(cloud.auth) == dialled and assistants.relay.state != "online"


async def test_a_grant_survives_a_restart_and_storage_an_older_release_can_read(ws, hass, cloud, hass_storage):
    """@req HA-105 Planted: account grants stored among `links`. Watched: a row without an end there, which 0.3.0
    compares with the clock and fails to start on."""
    made, trial = await make(ws, kind=ACCOUNT_KIND), await make(ws)
    await cloud.arrive()
    await until(lambda: hass.data[links.ASSISTANTS].grants[made["link_id"]].first_seen)
    await hass.data[links.ASSISTANTS]._store.async_save(hass.data[links.ASSISTANTS]._kept())
    kept = hass_storage[STORE]["data"]
    assert [row["id"] for row in kept["links"]] == [trial["link_id"]] and all(row["until"] for row in kept["links"])
    restarted = links.Assistants(hass)
    await restarted.async_load()
    assert set(restarted.grants) == {made["link_id"], trial["link_id"]}
    assert restarted.grants[made["link_id"]].name == "Assistant A"
    await restarted.async_stop()


def an_old_row(until: float) -> dict:
    """A link in storage as a release before the fixed address wrote it: no `kind`, no `last_used`, no `shares`."""
    return {
        "id": "old1",
        "until": until,
        "unused_until": until,
        "consent": {"domains": ["light"], "names": False, "areas": False, "safety": [], "exclude": []},
        "origin": None,
        "first_seen": None,
        "others": 0,
        "mode": None,
    }


async def test_a_trial_link_from_before_the_fixed_address_keeps_working_and_says_so(ws, hass, hass_storage, cloud):
    """@req HA-80 Planted: `Grant(**kept)` with `kind` as a required field, as the dataclass first had it. Watched:
    loading raised and every live link of the release before this one was silently gone from the list."""
    ends = time.time() + 3600
    hass_storage[STORE] = {"version": 1, "minor_version": 1, "key": STORE, "data": {"links": [an_old_row(ends)]}}
    cloud.alive.append("old1")  # the hub still holds it, so the address the person pasted still works
    carried = links.Assistants(hass)  # what the next start loads, as test_relay reads a restart
    await carried.async_load()
    shown = {a["id"]: a for a in carried.status()["assistants"]}
    assert set(shown) == {"old1"}
    assert shown["old1"]["kind"] == proto.KIND_TRIAL and shown["old1"]["carried"] is True
    assert shown["old1"]["expires_at"] == pytest.approx(ends, abs=1)
    assert shown["old1"]["shares"] is None  # it was made before this was recorded; the page says so rather than "0"
    await carried.revoke("old1")  # revoked from the one list, like any other
    assert "old1" not in cloud.alive and carried.grants == {}
    await carried.async_stop()


async def test_the_mcp_server_address_is_one_constant_with_nothing_configured(hass, cloud):
    """@req HA-80 Planted: `hub_address` back to reading only the cloud option. Watched: with nothing configured the
    address was empty, which is the errand the page used to open with."""
    assert await async_setup_component(hass, DOMAIN, {})
    assert links.mcp_address(hass) == f"{DEFAULT_CLOUD_URL}/mcp"
    hass.data[ACCOUNT] = FakeAccount("https://self.hosted.example")
    assert links.mcp_address(hass) == "https://self.hosted.example/mcp"  # the service it signed in with
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: cloud.url})
    assert links.mcp_address(hass) == f"{cloud.url}/mcp"  # a typed address wins, for a self-hosted hub
    await hass.data[links.ASSISTANTS].relay.async_close()


async def test_an_account_assistant_is_given_the_shared_address_and_a_trial_link_its_own_secret(ws, hass, cloud):
    """@req HA-80 Both kinds stand in the one list, and no secret ever reaches the status."""
    signed = await make(ws, kind=ACCOUNT_KIND)
    assert signed["url"] == f"{cloud.url}/mcp" and signed["kind"] == ACCOUNT_KIND
    trial = await make(ws, kind=proto.KIND_TRIAL)
    assert trial["url"].startswith(f"{cloud.url}/mcp/l/") and trial["kind"] == proto.KIND_TRIAL
    shown = await status(ws)
    assert {a["kind"] for a in shown["assistants"]} == {proto.KIND_ACCOUNT, proto.KIND_TRIAL}
    assert shown["address"] == f"{cloud.url}/mcp"
    assert proto.TRIAL_PATH not in json.dumps(shown) and trial["url"].rsplit("/", 1)[1] not in json.dumps(shown)


async def test_a_trial_link_is_made_with_nobody_signed_in(ws, hass, cloud):
    """@req HA-80 The whole reason the trial stayed: it must need no account and nothing configured."""
    del hass.data[ACCOUNT]
    made = await make(ws, kind=proto.KIND_TRIAL)
    assert made["url"].startswith(f"{cloud.url}/mcp/l/")
    assert cloud.auth and cloud.auth[-1].startswith("Installation ")  # signed in as this installation, not an account
    assert listed(await status(ws))[made["link_id"]]["kind"] == proto.KIND_TRIAL


def test_a_grant_with_no_end_is_never_treated_as_expired():
    """@req HA-105 The one line the lifetimes turn on."""
    now = time.time()
    assert links._unexpired(None, now) and links._unexpired(now + 1, now) and not links._unexpired(now - 1, now)


def test_the_hub_names_an_end_in_iso_time():
    assert links._epoch(datetime.fromtimestamp(1_000_000, UTC).isoformat()) == 1_000_000
    assert links._epoch(None) is None

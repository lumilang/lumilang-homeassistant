"""One connected assistant, two ways in, one list (HA-80, HA-105), against the fake cloud of test_relay.

A grant that may last until the person revokes it is a standing credential, so these five tests are the ones that make
the list worth trusting: nothing is minted by a flow that stops short, everything the hub holds stands in the list,
revoking ends reading, the two lifetimes behave differently, and a trial link made before the fixed address keeps
working and says so. Each was watched failing with the fault it guards planted; each docstring names that plant.
"""

from __future__ import annotations

# The fixtures of test_relay are used by name, which shadows the import of each: that is how pytest takes them.
# ruff: noqa: F811

import asyncio
from datetime import UTC, datetime, timedelta
import json
import time

from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import pytest

from custom_components.lumilang import link as links, relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.const import CONF_CLOUD, DEFAULT_CLOUD_URL, DOMAIN

from .test_relay import FakeAccount, call, cloud, make, ok, until, ws  # noqa: F401  (fixtures)

T = f"{DOMAIN}/link"
STORE = f"{DOMAIN}.links"


def listed(status: dict) -> dict[str, dict]:
    return {a["id"]: a for a in status["assistants"]}


async def reconnect(hass, cloud) -> None:
    """Drop the socket and let it come up again, which is when Home Assistant reconciles with the hub."""
    assistants = hass.data[links.ASSISTANTS]
    cloud.connected.clear()
    await assistants.relay.async_close()
    await assistants.relay.request(proto.LINK_LIST, {})  # dials again; the resync rides the state change
    await until(lambda: assistants.relay.state == "online")
    await asyncio.sleep(0.05)


async def test_a_sign_in_that_is_cancelled_or_abandoned_leaves_no_grant_behind(ws, hass, cloud):
    """@req HA-105 Planted: the `no_account` refusal in `create` removed, so an account grant is minted with nobody
    signed in. Watched: the hub saw `link.create` and the list held a grant that no sign-in stands behind."""
    del hass.data[ACCOUNT]
    shown = await ok(ws, type=f"{T}/preview")
    refused = await call(ws, type=f"{T}/create", accepted=shown["sha"])
    assert refused["error"]["code"] == "no_account"
    # Abandoning the look (the person reads what it shares and closes the page) mints nothing either, and neither does
    # coming back with a hash of what was shown before something changed.
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    stale = await call(ws, type=f"{T}/create", accepted="0" * 64)
    assert stale["error"]["code"] == "consent_stale"
    assert cloud.seen == [] and cloud.alive == []
    assert (await ok(ws, type=f"{T}/status"))["assistants"] == []


async def test_every_grant_the_hub_holds_stands_in_the_list_even_one_home_assistant_never_recorded(ws, hass, cloud):
    """@req HA-105 Planted: `_adopt` not called from `_resync`, which is what the code did before. Watched: the hub
    holds a grant, the list shows nothing, and the only way to end it would be editing storage by hand."""
    mine = await make(ws)
    # A create whose answer never arrived: the hub minted it, Home Assistant has no record of it.
    cloud.alive.append("orphan")
    cloud.held["orphan"] = {"kind": proto.KIND_TRIAL, "until": cloud.soon(7200), "unused_until": cloud.soon(600)}
    await reconnect(hass, cloud)
    shown = listed(await ok(ws, type=f"{T}/status"))
    assert set(shown) == {mine["link_id"], "orphan"}
    assert shown["orphan"]["recovered"] is True and shown["orphan"]["shares"] == 0
    # It stands in the list and reads nothing: the consent it was adopted with shares not one entity.
    answer = await cloud.ask(proto.BINDINGS_LIST, link_id="orphan")
    assert answer["ok"] and answer["result"]["entities"] == []
    # And it is revoked from the list like any other, with no storage editing.
    assert (await call(ws, type=f"{T}/revoke", link_id="orphan"))["success"]
    assert "orphan" not in cloud.alive
    assert set(listed(await ok(ws, type=f"{T}/status"))) == {mine["link_id"]}


@pytest.mark.parametrize("kind", [proto.KIND_ACCOUNT, proto.KIND_TRIAL])
async def test_revoking_ends_what_that_assistant_can_read(ws, hass, cloud, kind):
    """@req HA-105 Planted: `revoke` tells the hub and skips `_forget`. Watched: `bindings.list` still answered with
    the home's entities after the person had revoked it."""
    made = await make(ws, kind=kind)
    before = await cloud.ask(proto.BINDINGS_LIST, link_id=made["link_id"])
    assert before["ok"] and before["result"]["entities"]
    assert (await call(ws, type=f"{T}/revoke", link_id=made["link_id"]))["success"]
    after = await cloud.ask(proto.BINDINGS_LIST, link_id=made["link_id"])
    assert not after["ok"] and after["error"]["code"] == "unknown_link"
    assert (await ok(ws, type=f"{T}/status"))["assistants"] == []


async def test_an_expiring_grant_lapses_and_one_that_lasts_until_revoked_does_not(ws, hass, cloud, freezer):
    """@req HA-105 Planted: `_arm` given a timer for a grant with no end (`max(0.0, None or 0 - now)`). Watched: the
    assistant the person said should last until they revoke it left the list on the next tick."""
    forever = await make(ws, kind=proto.KIND_ACCOUNT, lifetime=proto.UNTIL_REVOKED)
    expiring = await make(ws, kind=proto.KIND_TRIAL)
    assert forever["expires_at"] is None and expiring["expires_at"] > time.time()
    grants = hass.data[links.ASSISTANTS].grants
    assert grants[forever["link_id"]].timers == []  # nothing is armed to end it; only a revoke can
    assert grants[expiring["link_id"]].timers != []
    freezer.tick(timedelta(seconds=700))  # past the trial's unused_until, long before any end of the other
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert set(listed(await ok(ws, type=f"{T}/status"))) == {forever["link_id"]}
    assert (await call(ws, type=f"{T}/revoke", link_id=forever["link_id"]))["success"]
    # The hub reaches the same end a moment later; until it does, its copy would rightly come back into the list.
    cloud.alive.clear()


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
    signed = await make(ws, kind=proto.KIND_ACCOUNT)
    assert signed["url"] == f"{cloud.url}/mcp" and signed["kind"] == proto.KIND_ACCOUNT
    trial = await make(ws, kind=proto.KIND_TRIAL)
    assert trial["url"].startswith(f"{cloud.url}/mcp/l/") and trial["kind"] == proto.KIND_TRIAL
    status = await ok(ws, type=f"{T}/status")
    assert {a["kind"] for a in status["assistants"]} == {proto.KIND_ACCOUNT, proto.KIND_TRIAL}
    assert status["address"] == f"{cloud.url}/mcp"
    assert proto.TRIAL_PATH not in json.dumps(status) and trial["url"].rsplit("/", 1)[1] not in json.dumps(status)


async def test_a_trial_link_is_made_with_nobody_signed_in(ws, hass, cloud):
    """@req HA-80 The whole reason the trial stayed: it must need no account and nothing configured."""
    del hass.data[ACCOUNT]
    made = await make(ws, kind=proto.KIND_TRIAL)
    assert made["url"].startswith(f"{cloud.url}/mcp/l/")
    assert cloud.auth and cloud.auth[-1].startswith("Installation ")  # signed in as this installation, not an account
    assert listed(await ok(ws, type=f"{T}/status"))[made["link_id"]]["kind"] == proto.KIND_TRIAL


def test_a_grant_with_no_end_is_never_treated_as_expired():
    """@req HA-105 The one line the lifetimes turn on."""
    now = time.time()
    assert links._unexpired(None, now) and links._unexpired(now + 1, now) and not links._unexpired(now - 1, now)


def test_the_hub_names_an_end_in_iso_time():
    assert links._epoch(datetime.fromtimestamp(1_000_000, UTC).isoformat()) == 1_000_000
    assert links._epoch(None) is None

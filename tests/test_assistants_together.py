"""HA-176: several assistants at once. Each has a connection and an end of its own, each version says who made it, and a
version says when another assistant changed the same design meanwhile."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

from custom_components.lumilang import link as links, relay_protocol as proto
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS

from .test_assistant_grants import listed, reads, status
from .test_assistant_time import chosen, settled
from .test_controls import home  # noqa: F401
from .test_relay import SHOT, T, call, cloud, ok, ws  # noqa: F401 - the fixtures

A, B = "https://a.example/client", "https://b.example/client"
BY_A, BY_B = {"name": "Alpha", "host": "a.example"}, {"name": "Beta", "host": "b.example"}


async def joined(ws, hass, cloud, client: str, name: str) -> str:
    link = await chosen(ws)
    await cloud.arrive(client, name)
    await settled(lambda: hass.data[links.ASSISTANTS].grants[link].name)
    return link


async def two(ws, hass, cloud) -> tuple[str, str]:
    spec = {"pages": [{"tiles": [{"entity": "light.sofa"}]}]}
    await hass.data[DESIGNS].async_create({"name": "Abcd", "board": "dlc35010r", "spec": spec})
    return await joined(ws, hass, cloud, A, "Alpha"), await joined(ws, hass, cloud, B, "Beta")


async def read(cloud, link: str) -> dict:
    return (await cloud.ask(proto.SCREENS_READ, link_id=link, name="Abcd"))["result"]["documents"][0]


async def send(cloud, link: str, document: dict, mark: str) -> str:
    sent = {**document, "state": {**document.get("state", {}), "mark": mark}}
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=sent, renderings=SHOT, screen="Abcd")
    return got["result"]["entry_id"]


async def rows(ws) -> dict[str, dict]:
    return {e["id"]: e for e in (await ok(ws, type=f"{DOMAIN}/assist/list"))["entries"]}


async def test_each_of_two_assistants_has_its_own_place_and_end(ws, hass, cloud, home):
    a, b = await two(ws, hass, cloud)
    assert {i: (x["name"], x["host"]) for i, x in listed(await status(ws)).items()} == {
        a: ("Alpha", "a.example"),
        b: ("Beta", "b.example"),
    }
    await ok(ws, type=f"{T}/revoke", link_id=a)
    assert await reads(cloud, b) and list(listed(await status(ws))) == [b]


async def test_a_second_sign_in_of_the_same_app_shares_the_first_ones_place(ws, hass, cloud, home):
    """One app has one client id on every device and in each of its accounts: it takes no second connection."""
    a = await joined(ws, hass, cloud, A, "Alpha")
    spare = await chosen(ws)
    await cloud.arrive(A, "Alpha")
    await hass.async_block_till_done()
    seen = listed(await status(ws))
    assert seen[a]["first_seen"] and seen[spare]["first_seen"] is None


async def test_a_version_says_who_made_it_also_after_the_connection_is_gone(ws, hass, cloud, home):
    """Planted: only the connection's id is kept. Watched: every version was nobody's once it was ended."""
    a, b = await two(ws, hass, cloud)
    first, second = await send(cloud, a, await read(cloud, a), "1"), await send(cloud, b, await read(cloud, b), "2")
    await ok(ws, type=f"{T}/revoke", link_id=a)
    got = await rows(ws)
    assert (got[first]["by"], got[second]["by"]) == (BY_A, BY_B)
    for entry in hass.data[HISTORY].entries:  # as an earlier release kept them
        entry.pop("by")
    got = await rows(ws)
    assert (got[first]["by"], got[second]["by"]) == ({}, BY_B)


async def test_a_version_says_that_the_other_assistant_changed_the_same_design_meanwhile(ws, hass, cloud, home):
    """Planted: only the design's own revision is looked at. Watched: two versions side by side, and no word that the
    second lacks what the first changed."""
    a, b = await two(ws, hass, cloud)
    from_a, from_b = await read(cloud, a), await read(cloud, b)
    first = await send(cloud, a, from_a, "1")
    second = await send(cloud, b, from_b, "2")
    third = await send(cloud, b, await read(cloud, b), "3")  # it read again: the version of A was there already
    got = await rows(ws)
    assert "beside" not in got[first] and got[second]["beside"] == BY_A and "beside" not in got[third]
    fourth = await send(cloud, a, from_a, "4")
    assert (await rows(ws))[fourth]["beside"] == BY_B


async def test_a_fifth_assistant_is_refused_until_one_is_ended(ws, hass, cloud, home):
    held = [await joined(ws, hass, cloud, f"https://{n}.example/client", n) for n in "abcd"]
    shown = await ok(ws, type=f"{T}/preview", consent={"all": True})
    ask = {"kind": "account", "accepted": shown["sha"], "consent": shown["consent"], "lifetime_s": 3600}
    assert (await call(ws, type=f"{T}/create", **ask))["error"]["code"] == "too_many_links"
    await ok(ws, type=f"{T}/revoke", link_id=held[0])
    await ok(ws, type=f"{T}/create", **ask)

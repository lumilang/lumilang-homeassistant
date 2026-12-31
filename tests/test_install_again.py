"""A board flashed again with a later install link (HA-63, #33): it gets in where the first was never completed, and
a repair says why where it cannot."""

from __future__ import annotations

import asyncio
import json

from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import wslink
from custom_components.lumilang.const import CONF_LOGIN, DOMAIN
from custom_components.lumilang.install import ADOPT_S, INSTALLS
from custom_components.lumilang.repairs import async_create_fix_flow
from custom_components.lumilang.wslink_broker import BAD_LOGINS

from .conftest import ANNOUNCE, wired
from .test_install import addon, link, token, ws  # noqa: F401
from .wslink_wire import CONNACK_OK, CONNACK_REFUSED, connect, ws as dial

BOARD = "0123456789abcdef0123456789abcdef"


@pytest.fixture
async def state(hass, ws, hass_client_no_auth):  # noqa: F811
    return await wired(hass, hass_client_no_auth)


async def signs_in(state, made: dict, board: str = BOARD) -> bytes:
    """The answer to a board that brings this link's login under its own id."""
    sock = await dial(state)
    await sock.send_bytes(connect(board, made["id"], made["mqtt"]["pass"]))
    return (await sock.receive()).data


async def claims(hass, state, made: dict, claim: str) -> bool:
    heard = {**ANNOUNCE, "id": BOARD, "ident": BOARD, "account": made["id"], "claim": claim}
    done = await hass.data[INSTALLS].async_claim(BOARD, json.dumps(heard))
    await hass.async_block_till_done()
    return done


def repairs(hass) -> dict[str, str]:
    """The key and the panel named in each repair about a refused board."""
    issues = ir.async_get(hass).issues.values()
    found = [i for i in issues if i.domain == DOMAIN and i.issue_id.startswith("board_refused")]
    return {i.translation_key: i.translation_placeholders["panel"] for i in found}


async def test_a_later_link_installs_the_board_whose_first_never_finished(hass, ws, state):  # noqa: F811
    """@req HA-63"""
    first = token((await link(ws, name="First try"))["url"])
    second = token((await link(ws, name="Second try"))["url"])
    assert await signs_in(state, first) == CONNACK_OK
    assert not await claims(hass, state, first, "x" * 22)
    assert await signs_in(state, second) == CONNACK_OK
    assert await signs_in(state, first) == CONNACK_REFUSED, "the first link does not take it back"
    assert await claims(hass, state, second, second["claim"])
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, BOARD)
    assert entry.title == "Second try" and entry.data[CONF_LOGIN] == second["id"]


async def added(hass, ws, state) -> tuple[dict, dict]:  # noqa: F811
    """The board, added with one link, and a second link."""
    first = token((await link(ws, name="Hall panel"))["url"])
    assert await signs_in(state, first) == CONNACK_OK and await claims(hass, state, first, first["claim"])
    return first, token((await link(ws, name="Another name"))["url"])


async def gone(state) -> None:
    """The board is flashed again: its connection ends."""
    await state.link.async_close(BOARD)


async def confirms(hass) -> dict:
    """What a person gets who opens the repair and confirms."""
    (issue,) = [i for i in ir.async_get(hass).issues.values() if i.issue_id == f"board_refused.{BOARD}"]
    assert issue.is_fixable
    flow = await async_create_fix_flow(hass, issue.issue_id, issue.data)
    flow.hass = hass
    form = await flow.async_step_init()
    assert form["step_id"] == "confirm" and form["description_placeholders"] == {"panel": "Hall panel"}
    done = await flow.async_step_confirm({})
    await hass.async_block_till_done()
    return done


async def test_an_added_panel_installed_again_is_let_in_by_a_person(hass, ws, state):  # noqa: F811
    """Nothing happens by itself; confirmed, the panel keeps its entry and takes the new login.  @req HA-63"""
    first, second = await added(hass, ws, state)
    before = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, BOARD)
    await gone(state)
    for _ in range(BAD_LOGINS):
        assert await signs_in(state, second) == CONNACK_REFUSED
    assert repairs(hass) == {"board_refused_added": "Hall panel"} and state.link.shut
    assert before.data[CONF_LOGIN] == first["id"], "asking changes nothing"
    assert (await confirms(hass))["type"] == "create_entry"
    assert not state.link.shut and not state.link.bad, "the board is not kept waiting"
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, BOARD)
    assert entry.entry_id == before.entry_id and entry.title == "Hall panel" and entry.data[CONF_LOGIN] == second["id"]
    assert await signs_in(state, second) == CONNACK_OK and repairs(hass) == {}
    assert await claims(hass, state, second, second["claim"]), "its claim is answered, which ends the link's password"
    assert not await claims(hass, state, second, "x" * 22)
    assert not state.secrets.verify(first["id"], first["mqtt"]["pass"]), "the old login is over"
    titles = [one.title for one in hass.config_entries.async_entries(DOMAIN)]
    assert titles.count("Hall panel") == 1 and "Another name" not in titles
    assert not hass.data[INSTALLS].reserved


async def test_a_board_that_names_a_panel_that_is_online_is_not_offered(hass, ws, state):  # noqa: F811
    """@req HA-63"""
    first, second = await added(hass, ws, state)
    assert await signs_in(state, second) == CONNACK_REFUSED and repairs(hass) == {}
    await gone(state)
    assert await signs_in(state, second) == CONNACK_REFUSED and repairs(hass) == {"board_refused_added": "Hall panel"}
    assert not await hass.data[INSTALLS].async_readmit("dfp_unknown", BOARD)
    state.link.live[BOARD] = object()  # the panel itself came back before the person confirmed
    assert (await confirms(hass))["reason"] == "link_over"
    del state.link.live[BOARD]
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, BOARD)
    assert entry.data[CONF_LOGIN] == first["id"]


async def test_a_link_that_ran_out_lets_nobody_in(hass, ws, state):  # noqa: F811
    """@req HA-63"""
    first, second = await added(hass, ws, state)
    await gone(state)
    assert await signs_in(state, second) == CONNACK_REFUSED
    hass.data[INSTALLS].reserved[second["id"]].made -= ADOPT_S + 1
    assert (await confirms(hass))["reason"] == "link_over"
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, BOARD).data[CONF_LOGIN] == first["id"]


async def test_a_later_link_waits_while_the_first_ones_claim_is_answered(hass, ws, state):  # noqa: F811
    """@req HA-63"""
    first, second = [token((await link(ws))["url"]) for _ in range(2)]
    assert await signs_in(state, first) == CONNACK_OK
    lock = hass.data[INSTALLS]._claim_locks.setdefault(first["id"], asyncio.Lock())
    async with lock:
        assert await signs_in(state, second) == CONNACK_REFUSED
    assert hass.data[wslink.WSLINK].secrets.bound(first["id"]) == BOARD


async def test_one_link_on_two_boards_says_so(hass, ws, state):  # noqa: F811
    """@req HA-63"""
    made = token((await link(ws))["url"])
    other = BOARD[::-1]
    assert await signs_in(state, made) == CONNACK_OK
    assert await signs_in(state, made, other) == CONNACK_REFUSED
    assert repairs(hass) == {"board_refused": other}
    again = token((await link(ws))["url"])
    assert await signs_in(state, again, other) == CONNACK_OK and repairs(hass) == {}

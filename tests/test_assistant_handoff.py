"""HA-176: the status of connected assistants is pushed, so the card that hands a design to a person's own AI shows
what the assistant does without asking again; and two designs with one name can be told apart by their id.

The fake hub of test_relay stands in for the assistant's side: it asks Home Assistant what the real hub asks.
"""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

from custom_components.lumilang import relay_protocol as proto
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.files import FILES

from .test_claim import C
from .test_controls import home  # noqa: F401
from .test_relay import SHOT, T, call, cloud, ok, ws  # noqa: F401 - the fixtures
from .test_screen_read import connect, read

SPEC = {"pages": [{"tiles": [{"entity": "light.sofa"}]}]}


async def subscribe(ws) -> None:
    await ws.send_json_auto_id({"type": f"{T}/subscribe"})
    assert (await ws.receive_json())["success"]


async def pushed(ws) -> dict:
    return (await ws.receive_json())["event"]


async def until_pushed(ws, done) -> dict:
    for _ in range(20):
        status = await pushed(ws)
        if done(status):
            return status
    raise AssertionError("never pushed")


def only(status: dict) -> dict:
    (grant,) = status["assistants"]
    return grant


async def test_the_status_is_pushed_now_and_after_each_call_with_the_design_it_named(ws, hass, cloud, home):
    """@req HA-176 Planted: `_read_screen` does not notify. Watched: the call was pushed with ops 1 and no `editing`,
    and the card stayed on "looking at your home" while the assistant edited."""
    design = await hass.data[DESIGNS].async_create({"name": "Abcd", "board": "dlc35010r", "spec": SPEC})
    link = await connect(ws)
    await subscribe(ws)
    first = only(await pushed(ws))
    assert first["id"] == link and first["ops"] == 0 and first["editing"] is None and first["all"] is True
    # a call that names no design: pushed, with nothing being edited
    await cloud.ask(proto.BINDINGS_LIST, link_id=link)
    seen = only(await until_pushed(ws, lambda s: s["assistants"] and s["assistants"][0]["ops"] == 1))
    assert seen["editing"] is None and seen["last_used"] is not None
    # the call that reads one design names it, and says at which call
    await cloud.ask(proto.SCREENS_READ, link_id=link, name="abcd")
    seen = only(await until_pushed(ws, lambda s: s["assistants"] and s["assistants"][0]["editing"] is not None))
    assert seen["editing"]["id"] == design["id"] and seen["editing"]["kind"] == "design"
    assert seen["editing_op"] == seen["ops"] == 2
    # a later call that names nothing leaves it where it was: the card compares `editing_op` with its own baseline
    await cloud.ask(proto.BINDINGS_LIST, link_id=link)
    seen = only(await until_pushed(ws, lambda s: s["assistants"][0]["ops"] == 3))
    assert seen["editing_op"] == 2


async def test_a_connection_made_with_a_picked_list_says_it_cannot_open_designs(ws, hass, cloud, home):
    """@req HA-176 Planted: `all` left out of the view. Watched: the card showed the prompt for a connection whose
    `screens.read` is refused with `reconnect_needed`, and the assistant failed silently."""
    link = await connect(ws, consent={"domains": ["light"]})
    await subscribe(ws)
    assert only(await pushed(ws))["all"] is False
    got = await cloud.ask(proto.SCREENS_READ, link_id=link, name="x")
    assert not got["ok"] and got["error"]["code"] == "reconnect_needed"


async def test_only_an_administrator_may_subscribe(ws, hass, hass_ws_client, hass_read_only_access_token):
    """@req HA-176 Planted: `require_admin` removed. Watched: a read-only user was told which designs an assistant
    opened and when."""
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(guest, type=f"{T}/subscribe"))["error"]["code"] == "unauthorized"


async def test_keeping_a_version_writes_a_screen_file_and_leaves_the_design_as_it_is(ws, hass, cloud, home):
    """@req HA-176 Planted: Keep writes the edited document back into the design. Watched: the design's rev and spec
    changed under a card that says "Your design stays as it is"."""
    design = await hass.data[DESIGNS].async_create({"name": "Abcd", "board": "dlc35010r", "spec": SPEC})
    link = await connect(ws)
    document = (await read(cloud, link, name="Abcd"))["documents"][0]
    made = (await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, screen="Abcd"))[
        "result"
    ]
    before = {k: v for k, v in hass.data[DESIGNS].get(design["id"]).items()}
    review = await ok(ws, type=f"{C}/review", entry_id=made["entry_id"])
    kept = await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name="Abcd by my AI")
    assert kept["files"] and kept["files"][0]["file"] in hass.data[FILES].screens
    assert hass.data[DESIGNS].get(design["id"]) == before  # file, rev and spec: nothing of the design was written

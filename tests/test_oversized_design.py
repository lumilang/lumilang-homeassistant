"""HA-190: a design over what a panel's queue can hold is refused with a repair, and the panel stays connected."""

from __future__ import annotations

from unittest.mock import MagicMock

from homeassistant.helpers import issue_registry as ir

from custom_components.lumilang import wslink_broker
from custom_components.lumilang.const import DN_DOC, DOMAIN, MAX_MESSAGE

BIG = "x" * (MAX_MESSAGE + 1)


class Wire(wslink_broker.Connection):
    """A connection that records an abort."""

    def __init__(self) -> None:
        super().__init__("1.2.3.4", self._ended)
        self.aborted = False

    def _ended(self) -> None:
        self.aborted = True


def test_one_message_too_large_is_dropped_and_the_connection_stays():
    wire = Wire()
    wire.send(b"x" * 300_000)
    assert not wire.aborted and wire.queued == 0


def test_a_backlog_still_ends_a_connection():
    wire = Wire()
    for _ in range(10):
        wire.send(b"x" * (MAX_MESSAGE // 2))
    assert wire.aborted


async def test_a_design_over_the_limit_is_refused_with_a_repair(hass, panel_entry):
    panel = panel_entry.runtime_data
    panel.transport = MagicMock(async_publish=MagicMock(side_effect=AssertionError("published")))
    await panel.async_send(DN_DOC, BIG, retain=True)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"screen_refused.{panel_entry.entry_id}")
    assert issue is not None and issue.translation_key == "screen_refused_limit"
    assert DN_DOC not in panel.sent


async def test_the_link_keeps_nothing_it_cannot_send(hass, mqtt_mock):
    link = wslink_broker.Link(hass, MagicMock())
    await link.async_publish("disp/p/dn/lumilang/doc", b"x" * (MAX_MESSAGE + 1), True, 1)
    assert link.retained == {}


def test_a_design_at_the_limit_leaves_room_for_what_a_reconnect_sends_behind_it():
    wire = Wire()
    wire.send(b"x" * MAX_MESSAGE)
    for size in (20_000, 8_000, 2_000):  # state, theme, an ack: the retained replay is one burst
        wire.send(b"x" * size)
    assert not wire.aborted and wire.queued == MAX_MESSAGE + 30_000


def test_the_backlog_limit_keeps_the_headroom_above_the_largest_message():
    assert wslink_broker.MAX_QUEUED >= MAX_MESSAGE + 64 * 1024

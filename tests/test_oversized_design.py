"""HA-190: a design over what the local broker's queue holds is not sent and says so in a repair; the panel stays
connected, other brokers are not limited, and the repair outlives a reconnect until a design that fits goes out."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from homeassistant.helpers import issue_registry as ir

from custom_components.lumilang import wslink_broker
from custom_components.lumilang.const import DN_DOC, DOMAIN, MAX_MESSAGE
from custom_components.lumilang.transport import WsTransport

from .conftest import fire

BIG = "x" * (MAX_MESSAGE + 1)


class Wire(wslink_broker.Connection):
    """A connection that records an abort."""

    def __init__(self) -> None:
        super().__init__("1.2.3.4", self._ended)
        self.aborted = False

    def _ended(self) -> None:
        self.aborted = True


def _issue(hass, entry):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"design_too_large.{entry.entry_id}")


def test_one_message_too_large_is_dropped_and_the_connection_stays():
    wire = Wire()
    wire.send(b"x" * (MAX_MESSAGE + 1))
    assert not wire.aborted and wire.queued == 0


def test_a_backlog_still_ends_a_connection():
    wire = Wire()
    for _ in range(10):
        wire.send(b"x" * (MAX_MESSAGE // 2))
    assert wire.aborted


async def test_a_design_over_the_limit_is_not_sent_and_the_repair_names_size_and_limit(hass, panel_entry):
    panel = panel_entry.runtime_data
    panel.transport = MagicMock(spec=WsTransport, max_message=MAX_MESSAGE)
    await panel.async_send(DN_DOC, BIG, retain=True)
    panel.transport.async_publish.assert_not_called()
    issue = _issue(hass, panel_entry)
    assert issue is not None and issue.translation_key == "design_too_large"
    assert issue.translation_placeholders["limit"] == str(MAX_MESSAGE // 1024)
    assert int(issue.translation_placeholders["size"]) == -(-len(BIG) // 1024)
    assert DN_DOC not in panel.sent


async def test_a_transport_without_a_limit_carries_what_it_is_given(hass, panel_entry):
    """The limit is the local broker's queue: HA's own MQTT and a fleet broker are not held to it."""
    panel = panel_entry.runtime_data
    sent = AsyncMock()
    panel.transport = MagicMock(async_publish=sent, spec=["async_publish"])
    await panel.async_send(DN_DOC, BIG, retain=True)
    sent.assert_called_once()
    assert _issue(hass, panel_entry) is None


async def test_an_editor_preview_over_the_limit_says_so_too(hass, panel_entry):
    from types import SimpleNamespace

    from custom_components.lumilang.preview import PreviewSession

    panel = panel_entry.runtime_data
    panel.transport = MagicMock(spec=WsTransport, max_message=MAX_MESSAGE)
    session = SimpleNamespace(closed=False, panel=panel, hass=hass)
    PreviewSession._publish(session, DN_DOC, BIG)  # what the editor's preview sends straight to the transport
    await hass.async_block_till_done()
    panel.transport.async_publish.assert_not_called()
    assert _issue(hass, panel_entry) is not None


async def test_the_repair_stays_through_a_reconnect_until_a_design_that_fits_goes_out(hass, mqtt_mock, panel_entry):
    """The panel reconnects and reports its old screen built: that is not the saved design, so the repair stays."""
    panel = panel_entry.runtime_data
    real = panel.transport
    panel.transport = MagicMock(spec=WsTransport, max_message=MAX_MESSAGE)
    await panel.async_send(DN_DOC, BIG, retain=True)
    assert _issue(hass, panel_entry) is not None
    fire(hass, "up/status", "online")
    fire(hass, "up/lumilang/report", {"t": "built", "id": "old"})
    await hass.async_block_till_done()
    assert _issue(hass, panel_entry) is not None  # still unsent
    panel.transport = real
    await panel.async_send(DN_DOC, '{"lumilang":1}', retain=True)
    assert _issue(hass, panel_entry) is None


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


def test_every_way_a_design_comes_in_is_under_the_limit():
    """Connect box (compact) and store take 256 KiB: the send limit is not the cap a person can meet."""
    from custom_components.lumilang import store

    assert store.MAX_DOC < MAX_MESSAGE

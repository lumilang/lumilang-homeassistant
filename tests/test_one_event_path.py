"""HA-105: the integration reads a panel's message in one place, whichever broker carried it.

`Link.inbound` is that place. Nothing outside the three broker files may ask which route a message took, because a
rule that holds on one route and not the other is exactly the bug this forbids.
"""

from __future__ import annotations

import ast
from pathlib import Path

from custom_components.lumilang import transport, wslink
from custom_components.lumilang.transport import WsTransport

from .wslink_wire import PID, login, publish, until

BROKER_FILES = {"wslink.py", "wslink_broker.py", "wslink_relay.py"}


def integration() -> Path:
    return Path(wslink.__file__).parent


def route_reads(source: str) -> list[str]:
    """What a module says about the route, read from its code and not its comments."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in {"broker_relay", "_relaying"}:
            found.append(node.attr)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("wslink_relay"):
            found.append(node.module)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            found += [name.name for name in node.names if name.name == "wslink_relay"]
    return found


def test_only_the_broker_files_know_which_route_carries_a_message():
    said = {
        path.name: route_reads(path.read_text(encoding="utf-8"))
        for path in sorted(integration().glob("*.py"))
        if path.name not in BROKER_FILES
    }
    assert {name: reads for name, reads in said.items() if reads} == {}


def test_this_check_sees_a_module_that_asks_which_route_carried_a_message():
    assert route_reads("state = hass.data[WSLINK]\nif state.broker_relay.on:\n    pass\n") == ["broker_relay"]


def test_no_transport_of_its_own_dials_home_assistants_mqtt():
    """One transport reads and writes panel topics; the broker behind it is the relay's business."""
    transports = {name for name in dir(transport) if name.endswith("Transport") and name != "Transport"}
    assert transports == {"WsTransport", "FleetTransport"}


async def test_a_panels_message_reaches_a_listener_with_the_same_arguments_on_both_routes(
    hass, mock_hass_config, mqtt_mock_entry, link
):
    sock, _ack = await login(link)
    topic = f"disp/{PID}/up/status"
    link.heard.clear()
    await sock.send_bytes(publish(topic, b"online", qos=1))
    await until(lambda: link.heard)
    served_here = list(link.heard)

    await mqtt_mock_entry()
    await hass.async_block_till_done()
    assert link.broker_relay.on
    link.heard.clear()
    await sock.send_bytes(publish(topic, b"online", qos=1))
    await until(lambda: link.heard)
    assert list(link.heard) == served_here
    await sock.close()


async def test_every_panel_but_a_fleet_or_virtual_one_reads_the_broker_in_home_assistant(hass, mqtt_mock, panel_entry):
    """A stored `ha_mqtt` entry is not a second route: it is this one."""
    assert isinstance(panel_entry.runtime_data.transport, WsTransport)
    assert panel_entry.runtime_data.transport.link is hass.data[wslink.WSLINK].link


def test_nothing_can_turn_a_listening_port_on_again():
    """The old port opens for the panels an update found on it and for nothing else: no setting, no verb, no page."""
    source = "".join((integration() / name).read_text(encoding="utf-8") for name in sorted(BROKER_FILES))
    for forbidden in ("async_enable_tcp", "async_disable_tcp", "create_server", "socket("):
        assert forbidden not in source, forbidden
    for gone in ("async_enable_tcp", "async_disable_tcp"):
        assert not hasattr(wslink, gone), gone
    rest = {
        path.name: path.read_text(encoding="utf-8")
        for path in integration().glob("*.py")
        if path.name not in BROKER_FILES
    }
    for name, text in rest.items():  # only the broker's own files know the old port at all
        assert "async_start_tcp" not in text and "tcp_port" not in text, name

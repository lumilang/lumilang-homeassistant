"""Fixtures: a panel entry on HA's (mocked) MQTT."""

from __future__ import annotations

import json

from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

# Plugin order follows site-packages' directory order; pytest-aiohttp's fixture would win and freeze the router.
from pytest_homeassistant_custom_component.plugins import aiohttp_client  # noqa: F401

from custom_components.lumilang import asking, at_home, endpoints, is_hub
from custom_components.lumilang.const import CONF_ANNOUNCE, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, TRANSPORT_HA
from custom_components.lumilang.wslink import WSLINK

from .fake_store import store_env  # noqa: F401  (the Store tests' fixture)
from .local_broker_fixtures import broker, lan, serve_for_real, serving  # noqa: F401  (the broker's fixtures)
from .wslink_wire import PID

ANNOUNCE = {
    "v": 1,
    "id": "disp-b2",
    "name": "Kitchen panel",
    "model": "dlc35010r",
    "fw": "0.9.1",
    "lumilang": 1,
    "remote": True,
    "display": {"w": 480, "h": 320, "dpi": 165, "shape": "rect"},
    "caps": ["mdi", "tint_state", "while"],  # what every panel released since 2026-12-28 says
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    return


@pytest.fixture(autouse=True)
def names_lead_nowhere(monkeypatch):
    """No test asks a name server: only a numeric address, or this machine, leads home."""
    real = endpoints._at_home

    async def numeric(hass, host: str, port: int) -> bool:
        return (host == "localhost" or endpoints._is_address(host)) and await real(hass, host, port)

    monkeypatch.setattr(endpoints, "_at_home", numeric)

    async def addresses(_hass, host: str) -> list[str]:
        if host in ("localhost", "mock-broker"):  # mqtt_mock's: a broker in the home, as most are
            return ["127.0.0.1"]
        return [host] if endpoints._is_address(host) else []

    monkeypatch.setattr(at_home, "_addresses", addresses)


@pytest.fixture(autouse=True)
def no_document_wait(monkeypatch):
    """A restart waits for a retained document the mocked broker never sends (test_foreign_document restores it)."""
    monkeypatch.setattr("custom_components.lumilang.panel.DOC_SETTLE_S", 0.0)


@pytest.fixture(autouse=True)
def no_library_fetch(monkeypatch):
    """Setup loads no library, as when it cannot be read (a test passes one in)."""

    async def offline(*_a, **_k) -> None:
        return None

    monkeypatch.setattr("custom_components.lumilang.library.async_start", offline)


@pytest.fixture(autouse=True)
def base_components_without_assist(monkeypatch):
    """Each panel's notify entity loads `notify`, whose actions' descriptions name a supported feature; HA checks
    those against every base component, `ai_task` among them, which needs `hassil` (a conversation requirement the
    test install lacks). Without it, the check goes without the components that need it."""
    import importlib

    from homeassistant.helpers import service

    try:
        service._base_components()
    except ImportError:
        found = {}
        for name in ("light", "lock", "notify", "todo"):
            found[name] = importlib.import_module(f"homeassistant.components.{name}")
        monkeypatch.setattr(service, "_base_components", lambda: found)


@pytest.fixture(autouse=True)
def own_config_dir(hass, tmp_path):
    """The plugin's config folder is one per install, so xdist workers would see each other's screen files."""
    hass.config.config_dir = str(tmp_path)


@pytest.fixture(autouse=True)
def zeroconf_records(monkeypatch) -> list:
    """The LAN announcement (discovery_lan) goes to a fake zeroconf: one (action, service info) per call."""
    records: list = []

    class Announcer:
        async def async_register_service(self, info, allow_name_change: bool = False) -> None:
            records.append(("register", info))

        async def async_unregister_service(self, info) -> None:
            records.append(("unregister", info))

        async def async_update_service(self, info) -> None:
            records.append(("update", info))

    async def instance(_hass) -> Announcer:
        return Announcer()

    monkeypatch.setattr("homeassistant.components.zeroconf.async_get_async_instance", instance)
    return records


@pytest.fixture
def expected_lingering_timers() -> bool:
    # HA 2026.9's MQTT client leaves its own periodic timer behind the mqtt_mock fixture.
    return True


@pytest.fixture
def announce() -> dict:
    return dict(ANNOUNCE)


@pytest.fixture
def entry(announce) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=announce["id"],
        title=announce["name"],
        data={CONF_PANEL_ID: announce["id"], CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: announce},
    )


@pytest.fixture
async def panel_entry(hass, mqtt_mock, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def confirmed(monkeypatch):
    """Someone at the panel says yes to every question (HA-103): for tests about what an action does. What asks, and
    who may answer, is test_asking.py's."""

    async def yes(_self, words) -> bool:
        return bool(words.yes)

    monkeypatch.setattr(asking.Asks, "_async_put", yes)
    monkeypatch.setattr(asking, "SETTLE", 0.0)


def added(hass) -> list:
    """The entries a person added, without the hub entry the integration keeps for itself (HA-107)."""
    return [entry for entry in hass.config_entries.async_entries(DOMAIN) if not is_hub(entry)]


def fire(hass, leaf: str, payload, retain: bool = False, panel: str = "disp-b2") -> None:
    if not isinstance(payload, (str, bytes)):
        payload = json.dumps(payload)
    async_fire_mqtt_message(hass, f"disp/{panel}/{leaf}", payload, retain=retain)


def published(mqtt_mock, leaf: str, panel: str = "disp-b2") -> list:
    """Every payload published to a panel topic, in order, with its retain flag; as text, the broker sends bytes."""
    topic = f"disp/{panel}/{leaf}"
    return [
        (c.args[1].decode("utf8", "replace") if isinstance(c.args[1], bytes) else c.args[1], c.args[3])
        for c in mqtt_mock.async_publish.call_args_list
        if c.args[0] == topic
    ]


@pytest.fixture
async def link(hass, hass_client_no_auth):
    """The integration set up, a client on HA's http app, and a panel's secret."""
    assert await async_setup_component(hass, DOMAIN, {})
    state = hass.data[WSLINK]
    assert state.on, state.reason
    return await wired(hass, hass_client_no_auth)


async def wired(hass, hass_client_no_auth):
    """A client on HA's http app, a panel's secret, and every message the integration heard (an already set up
    integration, for a test that has to set it up itself)."""
    state = hass.data[WSLINK]
    state.client = await hass_client_no_auth()
    state.secret = await state.secrets.async_mint(PID)
    state.heard = []
    state.link.listeners.append(lambda topic, data, retain: state.heard.append((topic, data, retain)))
    return state


@pytest.fixture
def panel_ws(hass, hass_ws_client):
    """One `lumilang/…` websocket command as an admin, and its reply."""

    async def call(type_: str, **kw):
        assert await async_setup_component(hass, DOMAIN, {})
        client = await hass_ws_client(hass)
        await client.send_json_auto_id({"type": f"{DOMAIN}/{type_}", **kw})
        return await client.receive_json()

    return call


@pytest.fixture
def instant_setpoints(monkeypatch):
    """A setpoint's call goes on the next tick, not after the quiet that gathers a run of taps."""
    monkeypatch.setattr("custom_components.lumilang.setpoints.SETPOINT_QUIET", 0.0)


def said(state: dict, tid: str = "t0") -> str:
    """A tile's text as a person reads it: a number stands apart from its unit, a heating's mode from its reading."""
    if f"{tid}.now" in state and f"{tid}.mode" in state:
        words = (state[f"{tid}.mode"].removeprefix("· "), state[f"{tid}.now"])
        return " · ".join(word for word in words if word)
    parts = [state.get(f"{tid}.{key}") for key in ("num", "unit")]
    return state.get(f"{tid}.txt") or " ".join(part for part in parts if part)

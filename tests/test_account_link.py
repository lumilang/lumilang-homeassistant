"""HA-42: linking an account is optional; the device grant against a mock account service, rotation, revoke, outage."""

from __future__ import annotations

import asyncio
import time

import aiohttp
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.lumilang import account, ai, diagnostics
from custom_components.lumilang.const import DOMAIN

from .conftest import added

BASE = "http://lumilang-fleet-api.test"  # what HA dials, as in a cluster
ISSUER = "https://fleet.example"  # what discovery names: never dialled
USER = "6f1c0a52-1111-4222-8333-444455556666"


class FakeAS:
    """The account service's OAuth endpoints (lumilang-fleet-api contract/oauth.md), in memory."""

    def __init__(self) -> None:
        self.polls: list[str | None] = []  # answers to the next device-code polls; tokens when it runs out
        self.n = 0
        self.live: str | None = None  # the one refresh token not yet spent
        self.spent: set[str] = set()
        self.revoked: list[str] = []
        self.down = False
        self.endpoints = ISSUER  # where discovery says the endpoints are
        self.user, self.name = USER, "Alex"
        self.more: dict[str, str] = {}  # what a newer service adds to /v1/me
        self.complete = f"{ISSUER}/device?user_code=WDJB-MJHT"  # the sign-in address with the code in it

    def _tokens(self) -> dict:
        self.n += 1
        self.live = f"r{self.n}"
        return {"access_token": f"a{self.n}", "token_type": "Bearer", "expires_in": 900, "refresh_token": self.live}

    def _reply(self, method, url, status=200, **body):
        if self.down:
            raise aiohttp.ClientConnectionError("down")
        return AiohttpClientMockResponse(method, url, status, json=body)

    async def discovery(self, method, url, data):
        return self._reply(
            method,
            url,
            issuer=ISSUER,
            device_authorization_endpoint=f"{self.endpoints}/oauth/device_authorization",
            token_endpoint=f"{self.endpoints}/oauth/token",
            revocation_endpoint=f"{self.endpoints}/oauth/revoke",
        )

    async def device(self, method, url, data):
        assert data["client_id"] == "df-ha"
        return self._reply(
            method,
            url,
            device_code="dc1",
            user_code="WDJB-MJHT",
            verification_uri=f"{ISSUER}/device",
            verification_uri_complete=self.complete,
            expires_in=600,
            interval=5,
        )

    async def token(self, method, url, data):
        assert data["client_id"] == "df-ha"
        if data["grant_type"] == account.DEVICE_GRANT:
            if self.polls and (error := self.polls.pop(0)):
                return self._reply(method, url, 400, error=error)
            return self._reply(method, url, **self._tokens())
        presented = data["refresh_token"]
        if presented != self.live:
            if presented in self.spent:  # reuse revokes the whole grant
                self.live = None
            return self._reply(method, url, 400, error="invalid_grant")
        self.spent.add(presented)
        return self._reply(method, url, **self._tokens())

    async def revoke(self, method, url, data):
        self.revoked.append(data["token"])
        self.live = None
        return self._reply(method, url)

    async def me(self, method, url, data):
        return self._reply(method, url, id=self.user, name=self.name, **self.more)


@pytest.fixture
def fake(aioclient_mock) -> FakeAS:
    server = FakeAS()
    aioclient_mock.get(f"{BASE}/.well-known/openid-configuration", side_effect=server.discovery)
    aioclient_mock.post(f"{BASE}/oauth/device_authorization", side_effect=server.device)
    aioclient_mock.post(f"{BASE}/oauth/token", side_effect=server.token)
    aioclient_mock.post(f"{BASE}/oauth/revoke", side_effect=server.revoke)
    aioclient_mock.get(f"{BASE}/v1/me", side_effect=server.me)
    return server


@pytest.fixture
def waits(monkeypatch) -> list[float]:
    """The poll intervals, without waiting them."""
    seen: list[float] = []

    async def wait(seconds: float) -> None:
        seen.append(seconds)
        await asyncio.sleep(0)  # a real poll suspends: the flow shows its progress first

    monkeypatch.setattr(account, "wait", wait)
    return seen


@pytest.fixture
async def ws(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})  # its views first: HA 2026.2 freezes the router after
    client = await hass_ws_client(hass)

    async def call(type_: str) -> dict:
        await client.send_json_auto_id({"type": f"{DOMAIN}/{type_}"})
        return await client.receive_json()

    return call


async def _link(hass, url: str = BASE) -> dict:
    """Menu, the account service's address, then the code: the result once polling has finished."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU and "link" in result["menu_options"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "link"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "link"
    (field,) = result["data_schema"].schema
    assert field.description == {"suggested_value": "https://lumilang.ai"}  # a suggestion: any address may replace it
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {account.CONF_URL: url})
    if result["type"] is not FlowResultType.SHOW_PROGRESS:
        return result
    assert result["description_placeholders"]["code"] == "WDJB-MJHT"
    assert result["description_placeholders"]["url"] == f"{ISSUER}/device"
    await hass.async_block_till_done()
    return await hass.config_entries.flow.async_configure(result["flow_id"])


def _entry(hass, fake: FakeAS, expires_at: float = 0.0) -> MockConfigEntry:
    tokens = fake._tokens()
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=USER,
        title="Alex",
        data={
            account.CONF_KIND: account.KIND_ACCOUNT,
            account.CONF_URL: BASE,
            account.CONF_NAME: "Alex",
            account.ACCESS: tokens["access_token"],
            account.REFRESH: tokens["refresh_token"],
            account.EXPIRES: expires_at,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_without_a_link_nothing_calls_out(hass, panel_entry, aioclient_mock, ws):
    """A panel works with no account: no request anywhere, and the page has no account to show."""  # @req HA-42
    assert panel_entry.state is ConfigEntryState.LOADED
    assert aioclient_mock.call_count == 0
    assert (await ws("account"))["result"] is None


async def test_link_polls_at_the_servers_pace_and_stores_the_tokens(hass, fake, waits, aioclient_mock):  # @req HA-42
    fake.polls = ["authorization_pending", "slow_down", "authorization_pending"]
    hass.config.location_name = "Ferienhaus"
    result = await _link(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["title"] == "Alex"
    assert waits == [5, 5, 10, 10]  # slow_down adds 5 s to every later poll
    data = result["data"]
    assert data[account.REFRESH] == "r1" and data[account.ACCESS] == "a1" and data[account.EXPIRES] > time.time()
    assert result["result"].unique_id == USER
    assert all(str(url).startswith(BASE) for _m, url, _d, _h in aioclient_mock.mock_calls)  # never the issuer's host
    sent = next(d for _m, url, d, _h in aioclient_mock.mock_calls if str(url).endswith("/device_authorization"))
    assert sent == {"client_id": "df-ha", "label": "Ferienhaus"}
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    again = await hass.config_entries.flow.async_configure(again["flow_id"], {"next_step_id": "link"})
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_linked"


@pytest.mark.parametrize(("error", "reason"), [("access_denied", "link_denied"), ("expired_token", "link_expired")])
async def test_a_denied_or_expired_code_links_nothing(hass, fake, waits, error, reason):  # @req HA-42
    fake.polls = ["authorization_pending", error]
    result = await _link(hass)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == reason
    assert not added(hass)


async def test_refresh_rotates_and_rewrites_the_entry(hass, fake, aioclient_mock):  # @req HA-42
    entry = _entry(hass, fake)  # its access token has lapsed
    fake.name = "Alex N."
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data[account.REFRESH] == "r2" and entry.data[account.ACCESS] == "a2"
    assert entry.title == "Alex N." and entry.data[account.CONF_NAME] == "Alex N."
    _m, _url, _d, headers = aioclient_mock.mock_calls[-1]
    assert headers["Authorization"] == "Bearer a2"  # the new token, after the entry holds the new refresh token

    hass.config_entries.async_update_entry(entry, data={**entry.data, account.EXPIRES: 0})
    await hass.data[account.ACCOUNT].async_update()
    assert entry.data[account.REFRESH] == "r3" and fake.spent == {"r1", "r2"}


async def test_reuse_signs_out_and_relinking_works(hass, fake, waits, ws):  # @req HA-42
    entry = _entry(hass, fake)
    fake.spent.add("r1")  # the service rotated it but the answer never arrived: r1 is spent
    fake.live = "r9"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED  # never an exception
    assert (await ws("account"))["result"]["state"] == account.SIGNED_OUT
    flows = entry.async_get_active_flows(hass, {config_entries.SOURCE_REAUTH})
    flow = next(iter(flows))
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(flow["flow_id"])
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[account.REFRESH] == fake.live and entry.state is ConfigEntryState.LOADED
    assert (await ws("account"))["result"] == {
        "entry_id": entry.entry_id,
        "name": "Alex",
        "email": None,
        "state": "signed_in",
        "base": entry.data["url"],
    }


async def test_relinking_another_account_is_refused_and_revoked(hass, fake, waits):  # @req HA-42
    entry = _entry(hass, fake)
    result = await entry.start_reauth_flow(hass)
    fake.user, fake.name = "0b1d2c3e-0000-4000-8000-000000000000", "Someone else"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "wrong_account"
    assert fake.revoked == ["r2"]  # the grant the flow made is not left behind
    assert entry.data[account.REFRESH] == "r1"


async def test_unlink_revokes_and_diagnostics_redact(hass, fake, ws):  # @req HA-42
    entry = _entry(hass, fake, expires_at=time.time() + 900)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    diag = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"][account.ACCESS] == diag["entry"][account.REFRESH] == "**REDACTED**"
    assert "a1" not in str(diag) and "r1" not in str(diag)
    assert (await ws("account/unlink"))["success"]
    await hass.async_block_till_done()
    assert fake.revoked == ["r1"] and not added(hass)
    assert (await ws("account"))["result"] is None
    assert (await ws("account/unlink"))["error"]["code"] == "not_linked"


async def test_the_email_is_told_to_an_administrator_and_kept_nowhere(hass, fake, ws, caplog):  # @req HA-176
    fake.more = {"email": "ada@example.com"}
    entry = _entry(hass, fake, expires_at=time.time() + 900)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (await ws("account"))["result"]["email"] == "ada@example.com"
    diag = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    for kept in (diag, dict(entry.data), dict(entry.options), entry.title, caplog.text):
        assert "ada@example.com" not in str(kept)


async def test_an_older_service_sends_no_email(hass, fake, ws):  # @req HA-176
    entry = _entry(hass, fake, expires_at=time.time() + 900)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (await ws("account"))["result"]["email"] is None


async def test_a_service_that_is_down_breaks_nothing(hass, fake, panel_entry, waits, ws):  # @req HA-42
    fake.down = True
    result = await _link(hass)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "cannot_connect"}

    entry = _entry(hass, fake)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED and panel_entry.state is ConfigEntryState.LOADED
    assert (await ws("account"))["result"]["state"] == account.UNREACHABLE
    assert list(ai._panels(hass)) == ["disp-b2"]  # an account entry is no panel
    assert (await ws("panels/list"))["success"]

    assert (await ws("account/unlink"))["success"]  # unlinking still works; the grant lapses on its own
    await hass.async_block_till_done()
    assert added(hass) == [panel_entry]


async def test_endpoints_off_the_issuer_are_never_dialled(hass, fake, aioclient_mock):  # @req HA-42
    fake.endpoints = "https://elsewhere.example"
    result = await _link(hass)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "cannot_connect"}
    assert all(str(url).startswith(BASE) for _m, url, _d, _h in aioclient_mock.mock_calls)


async def test_an_account_service_on_the_internet_over_plain_http_is_refused(hass, fake):  # #247
    result = await _link(hass, "http://accounts.example.com")
    assert result["type"] is FlowResultType.FORM and result["errors"] == {account.CONF_URL: "cloud_insecure"}
    assert fake.revoked == [] and not added(hass)


def test_same_origin_is_scheme_host_and_port():
    assert account.same_origin("https://hub.example", "https://HUB.example:443/v1/relay")
    assert account.same_origin("http://hub.local:8080/", "http://hub.local:8080/claim/x")
    assert not account.same_origin("https://hub.example", "http://hub.example")
    assert not account.same_origin("https://hub.example", "https://hub.example:8443")
    assert not account.same_origin("https://hub.example", "https://hub.example.evil")
    assert not account.same_origin("https://hub.example", None)
    assert not account.same_origin("", "")


# --- one press on the Displays page (HA-42) ---------------------------------------------------------------------------


async def _press(client, **more) -> dict:
    await client.send_json_auto_id({"type": f"{DOMAIN}/account/sign_in", **more})
    return await client.receive_json()


async def test_one_press_goes_straight_to_the_code_and_back_signed_in(hass, fake, waits, hass_ws_client):
    """The page's button: no menu, no address form, no picker of waiting panels; the hub's address is the one dialled,
    and asking again with the flow id finishes the link."""  # @req HA-42
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.data[ai.SETTINGS].async_set(cloud_url=BASE)
    client = await hass_ws_client(hass)
    first = (await _press(client))["result"]
    assert first["state"] == "waiting" and first["code"] == "WDJB-MJHT"
    assert first["url"] == f"{ISSUER}/device?user_code=WDJB-MJHT"  # the sign-in with the code filled in
    second = (await _press(client))["result"]  # a press again replaces the first, never two waiting at once
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["flow_id"] for f in flows if f["context"].get(account.SIGN_IN)] == [second["flow_id"]]
    await hass.async_block_till_done()
    assert (await _press(client, flow_id=second["flow_id"]))["result"] == {"state": "done"}
    await hass.async_block_till_done()
    (linked,) = [e for e in hass.config_entries.async_entries(DOMAIN) if account.is_account(e)]
    assert linked.unique_id == USER and hass.data[account.ACCOUNT].state == account.SIGNED_IN
    assert (await _press(client))["result"] == {"state": "failed", "reason": "already_linked"}


async def test_one_press_signs_a_lapsed_account_in_again(hass, fake, waits, hass_ws_client):  # @req HA-42
    entry = _entry(hass, fake)
    fake.spent.add("r1")
    fake.live = "r9"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.data[account.ACCOUNT].state == account.SIGNED_OUT
    client = await hass_ws_client(hass)
    pressed = (await _press(client))["result"]
    assert pressed["state"] == "waiting"  # no confirmation form first: the press was it
    await hass.async_block_till_done()
    assert (await _press(client, flow_id=pressed["flow_id"]))["result"] == {"state": "done"}
    await hass.async_block_till_done()
    assert entry.data[account.REFRESH] == fake.live and hass.data[account.ACCOUNT].state == account.SIGNED_IN
    reauths = hass.config_entries.flow.async_progress_by_handler(DOMAIN, match_context={"source": "reauth"})
    assert not reauths  # Home Assistant's own re-authenticate card went with the sign-in


async def test_one_press_that_fails_leaves_a_lapsed_account_its_reauth_card(hass, fake, waits, hass_ws_client):
    """A declined sign-in again: the account is still signed out, and Home Assistant still offers to re-authenticate."""
    entry = _entry(hass, fake)
    fake.spent.add("r1")
    fake.live = "r9"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    fake.polls = ["expired_token"]
    pressed = (await _press(client))["result"]
    await hass.async_block_till_done()
    assert (await _press(client, flow_id=pressed["flow_id"]))["result"] == {"state": "failed", "reason": "link_expired"}
    await hass.async_block_till_done()
    assert hass.data[account.ACCOUNT].state == account.SIGNED_OUT
    reauths = hass.config_entries.flow.async_progress_by_handler(DOMAIN, match_context={"source": "reauth"})
    assert [f["context"]["entry_id"] for f in reauths] == [entry.entry_id]  # @req HA-42


async def test_one_press_cancelled_after_approval_revokes_the_grant(hass, fake, waits, hass_ws_client):  # @req HA-42
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.data[ai.SETTINGS].async_set(cloud_url=BASE)
    client = await hass_ws_client(hass)
    pressed = (await _press(client))["result"]
    await hass.async_block_till_done()  # the person approved: the flow holds the tokens
    cancelled = await _press(client, flow_id=pressed["flow_id"], cancel=True)
    assert cancelled["result"] == {"state": "failed", "reason": "cancelled"}
    await hass.async_block_till_done()
    assert fake.revoked == ["r1"] and fake.live is None
    assert not [e for e in hass.config_entries.async_entries(DOMAIN) if account.is_account(e)]
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_one_press_hands_the_page_only_a_web_address(hass, fake, waits, hass_ws_client):  # @req HA-42
    """A service that answers a `javascript:` sign-in address gets it put nowhere: the page would run it as HA."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.data[ai.SETTINGS].async_set(cloud_url=BASE)
    fake.complete = "javascript:alert(document.cookie)"
    client = await hass_ws_client(hass)
    pressed = (await _press(client))["result"]
    assert pressed["state"] == "waiting" and pressed["url"] is None


async def test_one_press_reports_a_denial_and_moves_no_other_flow(hass, fake, waits, hass_ws_client):  # @req HA-42
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.data[ai.SETTINGS].async_set(cloud_url=BASE)
    client = await hass_ws_client(hass)
    fake.polls = ["access_denied"]
    pressed = (await _press(client))["result"]
    await hass.async_block_till_done()
    assert (await _press(client, flow_id=pressed["flow_id"]))["result"] == {"state": "failed", "reason": "link_denied"}
    other = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert (await _press(client, flow_id=other["flow_id"]))["result"] == {"state": "failed", "reason": "gone"}
    assert hass.config_entries.flow.async_get(other["flow_id"])["step_id"] == "user"  # untouched


async def test_only_an_admin_may_press_it(hass, fake, hass_ws_client, hass_read_only_access_token):  # @req HA-42
    assert await async_setup_component(hass, DOMAIN, {})
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _press(guest))["error"]["code"] == "unauthorized"
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

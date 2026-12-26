"""HA-100: the studio's way to a panel, against a fake hub on a real socket and a panel on the MQTT mock."""

from __future__ import annotations

import asyncio
import json

from custom_components.lumilang import relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT
from custom_components.lumilang.studio import STUDIO

from .conftest import fire, published
from .test_relay import CANARY, FakeAccount, cloud, ok, until, ws  # noqa: F401 - fixtures

SCREEN = "0b7c6f1e-4d2a-4c55-9a51-3e2f8d1c0a11"
DOCUMENT = {"lumilang": 1, "id": "hall", "root": {"type": "label", "id": "t", "text": "{temp}"}}


def screen(version: int = 1, values: dict | None = None, text: str = "{temp}") -> dict:
    doc = {**DOCUMENT, "root": {**DOCUMENT["root"], "text": text}}
    return {
        "id": SCREEN,
        "version": version,
        "document": json.dumps(doc),
        "state": {"temp": 0},
        "values": {"temp": CANARY} if values is None else values,
        "board": {"size": "480x480", "dpi": 170},
        "theme": None,
    }


def serve(cloud, answer) -> list[dict]:  # noqa: F811
    """The hub's screen.get: `answer` is the screen it holds; returns the list of asks."""
    asked: list[dict] = []

    def hook(op, args):
        if op == proto.SCREEN_GET:
            asked.append(args)
            return answer()
        return None

    cloud.hook = hook
    return asked


async def show(cloud, hass, mqtt_mock, follow: bool = False) -> dict:  # noqa: F811
    """panel.show, with the panel's render report for the document it was sent."""
    before = len(docs(mqtt_mock))
    asked = {"panel": "disp-b2", "screen": SCREEN, "version": 1, "follow": follow}
    asking = asyncio.create_task(cloud.ask(proto.PANEL_SHOW, **asked))
    await until(lambda: len(docs(mqtt_mock)) > before)
    fire(hass, "up/lumilang/report", {"t": "built", "id": "hall", "nodes": 1})
    return await asking


def docs(mqtt_mock) -> list[dict]:
    return [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/doc") if p]


def states(mqtt_mock) -> list[dict]:
    return [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/state") if p]


async def test_a_linked_account_holds_the_socket_but_nothing_is_answered_until_an_admin_allows_it(
    ws,  # noqa: F811
    hass,
    cloud,  # noqa: F811
    mqtt_mock,
    panel_entry,
):
    hass.data[STUDIO].assistants.relay.keep()
    await cloud.connected.wait()  # no link: the account alone keeps it, so the studio can say "not allowed yet"
    for op, args in ((proto.PANELS_LIST, {}), (proto.PANEL_SHOW, {"panel": "disp-b2", "screen": SCREEN})):
        answer = await cloud.ask(op, **args)
        assert (answer["ok"], answer["error"]["code"]) == (False, "consent_missing")


async def test_lists_and_shows_a_screen_with_its_values_then_follows_a_save(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    current = {"screen": screen()}
    asked = serve(cloud, lambda: current["screen"])
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()  # allowed with an account linked: the socket opens without a link
    listed = (await cloud.ask(proto.PANELS_LIST))["result"]["panels"]
    assert listed == [
        {
            "id": "disp-b2",
            "name": "Kitchen panel",
            "board": {"size": "480x320", "dpi": 165, "round": False},
            "online": False,
            "screen": None,
            "following": False,
        }
    ]
    shown = await show(cloud, hass, mqtt_mock, follow=True)
    assert shown["ok"], shown
    assert (shown["result"]["version"], shown["result"]["report"]) == (1, {"t": "built"})
    assert asked == [{"screen": SCREEN, "version": 1}]  # exactly the version the studio named
    assert docs(mqtt_mock)[-1]["root"]["text"] == "{temp}"
    assert states(mqtt_mock)[-1]["temp"] == 21.5  # the canary sensor's value, not the studio's test value

    hass.states.async_set(CANARY, "23.0", {"unit_of_measurement": "°C", "device_class": "temperature"})
    await until(
        lambda: any(json.loads(p).get("temp") == 23.0 for p, _ in published(mqtt_mock, "dn/lumilang/patch") if p)
    )

    current["screen"] = screen(version=2, text="{temp} °C")
    await cloud.ws.send_str(
        json.dumps({"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN, "version": 2}})
    )
    await until(lambda: docs(mqtt_mock)[-1]["root"]["text"] == "{temp} °C")
    assert asked[-1] == {"screen": SCREEN, "version": 2, "follow": True}  # the saved version, as a follow
    listed = (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]
    assert (listed["screen"], listed["following"]) == (SCREEN, True)

    # A version an AI client wrote: the hub refuses it to a follow, and the panel keeps the person's own
    current["screen"] = ("screen_not_followed", "send it to show it")
    before = len(docs(mqtt_mock))
    saved = {"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN, "version": 3}}
    await cloud.ws.send_str(json.dumps(saved))
    await until(lambda: asked[-1].get("version") == 3)
    await asyncio.sleep(0.1)
    assert len(docs(mqtt_mock)) == before


async def test_a_value_outside_the_allowance_shows_nothing(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, lambda: screen(values={"temp": "lock.front"}))
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    before = len(docs(mqtt_mock))
    answer = await cloud.ask(proto.PANEL_SHOW, panel="disp-b2", screen=SCREEN)
    assert answer["error"]["code"] == "value_not_shared"
    unknown = await cloud.ask(proto.PANEL_SHOW, panel="disp-none", screen=SCREEN)
    assert unknown["error"]["code"] == "unknown_panel"
    assert len(docs(mqtt_mock)) == before


async def test_withdrawing_refuses_at_once_and_no_panel_follows_any_more(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, lambda: screen())
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    assert (await show(cloud, hass, mqtt_mock))["ok"]
    status = await ok(ws, type="lumilang/studio/allow", allowed=False)
    assert (status["allowed"], status["consent"], status["state"]) == (False, None, "online")  # the socket, no rights
    assert hass.data[STUDIO].data["account"] is None  # a later allow is the admin's again
    answer = await cloud.ask(proto.PANEL_SHOW, panel="disp-b2", screen=SCREEN)
    assert answer["error"]["code"] == "consent_missing"
    panel = hass.config_entries.async_get_entry(panel_entry.entry_id).runtime_data
    assert "studio" not in (panel.screen or {})
    before = len(docs(mqtt_mock))
    await cloud.ws.send_str(json.dumps({"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN}}))
    await asyncio.sleep(0.2)
    assert len(docs(mqtt_mock)) == before  # a save no longer reaches the panel


async def test_an_admin_allows_and_withdraws_it_in_the_options(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    for allowed in (True, False):
        flow = await hass.config_entries.options.async_init(panel_entry.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "studio"})
        assert flow["step_id"] == "studio"
        answer = {"studio_allowed": allowed, "studio_domains": ["sensor"]}
        await hass.config_entries.options.async_configure(flow["flow_id"], answer)
        assert hass.data[STUDIO].data["allowed"] is allowed
    assert hass.data[STUDIO].data["consent"] is None


async def test_an_allowance_belongs_to_the_account_it_was_given_to(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    serve(cloud, screen)
    await ok(ws, type="lumilang/studio/allow", allowed=True)  # no consent given: no entity is shared
    assert hass.data[STUDIO].data["consent"]["domains"] == []
    await cloud.connected.wait()
    hass.data[ACCOUNT] = FakeAccount(hass.data[ACCOUNT].base, "another-account")
    answer = await cloud.ask(proto.PANELS_LIST)
    assert answer["error"]["code"] == "consent_missing"  # another account linked later is not allowed by it


async def test_a_screen_sent_once_does_not_follow_a_later_save(ws, hass, cloud, mqtt_mock, panel_entry):  # noqa: F811
    asked = serve(cloud, screen)
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    assert (await show(cloud, hass, mqtt_mock))["ok"]  # sent once, follow off (the default)
    before, fetched = len(docs(mqtt_mock)), len(asked)
    saved = {"t": "evt", "name": proto.EVENT_SCREEN_SAVED, "args": {"screen": SCREEN, "version": 2}}
    await cloud.ws.send_str(json.dumps(saved))
    await asyncio.sleep(0.2)
    assert (len(docs(mqtt_mock)), len(asked)) == (before, fetched)  # not even fetched
    assert (await cloud.ask(proto.PANELS_LIST))["result"]["panels"][0]["following"] is False


async def test_only_an_admin_allows_the_studio(hass, hass_ws_client, hass_read_only_access_token, panel_entry):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    asked = {"type": "lumilang/studio/allow", "allowed": True, "consent": {"domains": ["sensor"]}}
    await client.send_json({"id": 1, **asked})
    answer = await client.receive_json()
    assert (answer["success"], answer["error"]["code"]) == (False, "unauthorized")
    assert hass.data[STUDIO].data["allowed"] is False

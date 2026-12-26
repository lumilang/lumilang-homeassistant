"""HA-107: Home Assistant loads LumiLang from an entry of its own, so Displays and the panels' broker survive a restart.

Before this, the add flow could end without any config entry (the broker step aborted), and the next start had
nothing to load: the page answered 404 and no panel could sign in.
"""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntryState
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import is_hub
from custom_components.lumilang.const import CONF_KIND, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, KIND_HUB, TRANSPORT_WS
from custom_components.lumilang.wslink import WSLINK


def hubs(hass) -> list:
    return [entry for entry in hass.config_entries.async_entries(DOMAIN) if is_hub(entry)]


async def test_setting_up_leaves_an_entry_home_assistant_can_load_again(hass, mqtt_mock):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    (hub,) = hubs(hass)
    assert hub.state is ConfigEntryState.LOADED and hub.unique_id == KIND_HUB
    assert hub.title == "LumiLang" and CONF_PANEL_ID not in hub.data


async def test_a_restart_before_the_first_panel_keeps_displays_and_the_broker(hass, mqtt_mock):
    """What a person meets: the integration set up, Home Assistant restarted, no panel added yet."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    (hub,) = hubs(hass)
    assert await hass.config_entries.async_unload(hub.entry_id)  # the restart: everything goes
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(hub.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.data[WSLINK].on  # the panels' broker is back, with no panel to its name
    assert len(hubs(hass)) == 1


async def test_an_installation_with_panels_gets_the_hub_and_keeps_them(hass, mqtt_mock):
    """The upgrade: panels added before this entry existed stay exactly as they are."""
    panel = MockConfigEntry(
        domain=DOMAIN,
        unique_id="disp-b2",
        title="Hall panel",
        data={CONF_PANEL_ID: "disp-b2", CONF_TRANSPORT: TRANSPORT_WS},
    )
    panel.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(hubs(hass)) == 1
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, "disp-b2") is panel


async def test_the_hub_is_added_once_however_often_setup_runs(hass, mqtt_mock):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_IMPORT})
    assert result["type"] == "abort" and result["reason"] == "already_configured"
    assert len(hubs(hass)) == 1


async def test_the_hub_offers_no_panel_settings_and_removes_nothing(hass, mqtt_mock):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    (hub,) = hubs(hass)
    assert not hub.supports_options
    assert hub.data[CONF_KIND] == KIND_HUB
    await hass.config_entries.async_remove(hub.entry_id)  # no panel login, screen or claim to revoke
    await hass.async_block_till_done()
    assert hubs(hass) == []

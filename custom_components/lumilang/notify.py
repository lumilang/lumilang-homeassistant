"""A panel's notify entity: `notify.send_message` shows the message as an alert on the panel (alerts.py)."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry, alerts
from .const import DOMAIN
from .entity import PanelEntity
from .lumilang import LumiLangError
from .spec import SpecError

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([AlertNotify(entry.runtime_data, "alert")])


class AlertNotify(PanelEntity, NotifyEntity):
    """The message as the alert's text under its title; without a title, the message is the title."""

    _attr_supported_features = NotifyEntityFeature.TITLE

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        data = {"title": title, "text": message} if title else {"title": message}
        try:
            await alerts.async_alert(self.hass, self.coordinator, data)
        except (SpecError, LumiLangError) as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_possible", translation_placeholders={"error": str(err)}
            ) from err

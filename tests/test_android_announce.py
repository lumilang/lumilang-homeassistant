"""The Android display app (display-fleet DEV-33) is listed as a panel from its retained announce, at its size."""

from __future__ import annotations

import json

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo

from custom_components.lumilang.const import DOMAIN, TRANSPORT_WS
from custom_components.lumilang.display import Display, resolve

# What mqtt-link publishes (DEV-18, DEV-25) on a 1080x2400 phone held upright; no `board`, since the app is no board.
ANDROID = {
    "v": 1,
    "id": "android-dev",
    "model": "esp32s3",
    "fw": "0.1.0+android",
    "lumilang": 1,
    "remote": True,
    "brightness": False,
    "display": {
        "w": 1080,
        "h": 2400,
        "dpi": 422,
        "shape": "rect",
        "touch": True,
        "color": "rgb565",
        "classes": "regular,portrait",
    },
}


def info(payload) -> MqttServiceInfo:
    return MqttServiceInfo(
        topic=f"disp/{payload['id']}/up/announce",
        payload=json.dumps(payload),
        qos=1,
        retain=True,
        subscribed_topic="disp/+/up/announce",
        timestamp=0,
    )


async def test_the_app_appears_as_a_panel(hass, mqtt_mock):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANDROID)
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == 'ESP32S3 6.2"'
    assert result["data"]["panel_id"] == "android-dev" and result["data"]["transport"] == TRANSPORT_WS
    assert result["data"]["announce"]["display"]["h"] == 2400


def _glass(d: Display) -> tuple[int, int, int]:
    return d.w, d.h, d.dpi


def test_the_screen_is_the_one_announced_not_the_models():
    assert _glass(resolve(ANDROID)) == (1080, 2400, 422)
    turned = {**ANDROID, "display": {**ANDROID["display"], "w": 2400, "h": 1080, "classes": "regular,landscape"}}
    assert _glass(resolve(turned)) == (2400, 1080, 422)

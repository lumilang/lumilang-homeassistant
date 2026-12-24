"""Brief F2: HA serves the integration's German strings."""

from __future__ import annotations


def test_ha_serves_german(ha):
    def get(category: str) -> dict:
        msg = {"type": "frontend/get_translations", "language": "de", "category": category}
        return ha.ws(**msg, integration=["lumilang"])["resources"]

    assert get("services")["component.lumilang.services.alert.name"] == "Hinweis anzeigen"
    assert get("entity")["component.lumilang.entity.sensor.last_restart.name"] == "Letzter Neustart"

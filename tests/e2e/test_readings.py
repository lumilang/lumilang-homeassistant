"""@req HA-96, HA-97 on a real Home Assistant: a panel sends up/env and up/power as the firmware writes them."""

from __future__ import annotations

from .fixtures import Panel, wait_for

# Every key of the table, a second thermometer and a key the table lacks, in the firmware's number forms.
ENV = (
    '{"temp_c":21.50,"temp_c_2":-3.25,"rh":48.00,"lux":268.80,"light_pct":37,"hpa":1013.25,"presence":true,'
    '"distance_cm":140,"moved":false,"orientation":"landscape","co2_ppm":612,"voc_index":104,"soil_pct":3}'
)
POWER = (
    '{"v":1,"mode":"off","interval_s":0,"seq":1,"wake":"first",'
    '"batt":{"mv":3904,"pct":71,"ma":500,"chg":true,"ext":true,"fault":false}}'
)
ENV_STATES = {
    "temperature": "21.5",
    "temperature_2": "-3.25",
    "humidity": "48.0",
    "illuminance": "268.8",
    "light_level": "37",
    "air_pressure": "1013.25",
    "presence": "on",
    "distance_to_person": "140",
    "moving": "off",
    "orientation": "landscape",
    "carbon_dioxide": "612",
    "voc_index": "104",
}
POWER_STATES = {"battery": "71", "charging": "on", "usb_power": "on", "charger_fault": "off"}


def _states(ha) -> dict[str, str]:
    return {
        row["entity_id"].split(".hall_panel_", 1)[1]: row["state"]
        for row in ha.rest("GET", "/api/states")
        if row["entity_id"].startswith(("sensor.hall_panel_", "binary_sensor.hall_panel_"))
    }


def _shows(ha, want: dict[str, str], what: str) -> None:
    wait_for(lambda: {key: _states(ha).get(key) for key in want} == want, what)


def test_each_reading_the_panel_sends_becomes_one_entity(stack, ha, tmp_path):
    panel = Panel(stack, ha, tmp_path, "e2e-readings", "Hall panel")
    try:
        panel.accept_discovery()
        panel.command('env {"lux":3.36}')
        _shows(ha, {"illuminance": "3.36"}, "the illuminance entity")
        assert not ({*ENV_STATES, *POWER_STATES} - {"illuminance"}) & set(_states(ha))  # nothing it did not send

        panel.command(f"env {ENV}")
        panel.command(f"power {POWER}")
        _shows(ha, ENV_STATES | POWER_STATES, "an entity for every reading sent")
        assert not [name for name in _states(ha) if "soil" in name or name in ("battery_voltage", "battery_current")]

        ha.rest("POST", f"/api/config/config_entries/entry/{panel.entry_id}/reload")  # it failed to unload before
        _shows(ha, ENV_STATES | POWER_STATES, "the same readings after a reload")

        panel.command('env {"temp_c":22.00,"orientation":"face_down","presence":false}')
        now = {"temperature": "22.0", "orientation": "face_down", "presence": "off"}
        _shows(
            ha, now | {"distance_to_person": "unknown", "humidity": "unavailable"}, "the readings to follow the panel"
        )
    finally:
        panel.close()
        if panel.entry_id:
            ha.rest("DELETE", f"/api/config/config_entries/entry/{panel.entry_id}")

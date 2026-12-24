"""Brief C4: the health entities follow a published up/health, and go unavailable when the last will fires."""

from __future__ import annotations

from datetime import UTC, datetime
import json

import paho.mqtt.client as paho

from .fixtures import Panel, wait_for

KEYS = ("firmware", "free_heap", "last_restart")


def test_health_entities_follow_the_panel(stack, ha, tmp_path):
    p = Panel(stack, ha, tmp_path, "e2e-health", "Health panel")
    mqtt = paho.Client(paho.CallbackAPIVersion.VERSION2)
    try:
        p.accept_discovery()
        ids = {k: f"sensor.health_panel_{k}" for k in KEYS}
        # The emulator's own health first (it publishes again only a minute later).
        wait_for(lambda: ha.state(ids["firmware"])["state"] == "emu-0.1", "the emulator's firmware")

        mqtt.connect("127.0.0.1", stack.mqtt_port)
        mqtt.loop_start()
        health = {"version": "e2e-2", "up_ms": 3_600_000, "heap": 204_800}
        mqtt.publish("disp/e2e-health/up/health", json.dumps(health), qos=1, retain=True).wait_for_publish()
        wait_for(lambda: ha.state(ids["firmware"])["state"] == "e2e-2", "the published firmware")
        assert float(ha.state(ids["free_heap"])["state"]) == 200.0  # KiB
        booted = datetime.fromisoformat(ha.state(ids["last_restart"])["state"])
        assert abs((datetime.now(UTC) - booted).total_seconds() - 3600) < 30

        p.proc.kill()  # no DISCONNECT: the broker publishes the last will
        wait_for(lambda: all(ha.state(e)["state"] == "unavailable" for e in ids.values()), "the last will")
    finally:
        mqtt.loop_stop()
        mqtt.disconnect()
        p.close()
        if p.entry_id:
            ha.rest("DELETE", f"/api/config/config_entries/entry/{p.entry_id}")

"""Constants for the LumiLang integration."""

from __future__ import annotations

import re
from typing import Final

from homeassistant.util.hass_dict import HassKey

DOMAIN: Final = "lumilang"
PAGE_BUILT: HassKey[bool] = HassKey(f"{DOMAIN}_page_built")  # False in a copy taken from git: there is no displays.js
CAMERA_PATH: Final = f"/api/{DOMAIN}/camera"  # a panel's links to a camera's picture (camera_feed.py)
RENDER_PATH: Final = f"/api/{DOMAIN}/ai_render"  # an AI's own renders (ai.py), which its chat shows
# The one free-form section of strings.json hassfest accepts: the glass's texts (`panel.*`) and the notifications'
# (`text.*`) sit under it, and HA's translation cache serves them by this category in the user's language.
TEXTS_CATEGORY: Final = "config_panel"
INSTALLS_KEY: Final = f"{DOMAIN}_installs"  # hass.data: install.Installs
# The install page lumilang.ai serves (lumilang-firmware's mksite builds it); a link adds `#t=<token>`,
# which the page hands to the page that reads it. YAML `lumilang: install_page:` names another (a local build, a test).
INSTALL_PAGE: Final = "https://lumilang.ai/install/"

# Topic layout: the fleet broker's ACL lets a panel write only disp/<id>/up/#
# and read only disp/<id>/dn/#, so every panel topic lives under those.
TOPIC_ROOT: Final = "disp"
ANNOUNCE_SUB: Final = f"{TOPIC_ROOT}/+/up/announce"

UP_ANNOUNCE: Final = "up/announce"
UP_STATUS: Final = "up/status"
UP_HEALTH: Final = "up/health"
UP_BRIGHTNESS: Final = "up/brightness"
UP_ENV: Final = "up/env"  # {"temp_c":22.41,"rh":41.20,...}: what the panel measures (readings.py)
UP_OUT: Final = "up/out"  # the relays and the RGB LED, by name (display-fleet DEV-42)
UP_EMIT: Final = "up/lumilang/emit"
UP_REPORT: Final = "up/lumilang/report"
UP_THEME: Final = "up/lumilang/theme"
UP_POWER: Final = "up/power"  # retained: mode, interval_s, seq, wake (display-fleet DEV-38); a sleeper publishes it
UP_FINGERPRINT: Final = "up/fingerprint"  # the board's fingerprint record v1, retained; only cleared on forget
DN_OUT: Final = "dn/out"  # dn/out/<name>: one output's command, never retained
DN_DOC: Final = "dn/lumilang/doc"
# Bytes of one message the local broker queues for a panel: the broker's 512 KiB backlog limit less 64 KiB for what a
# reconnect sends behind a design (state, theme, acks). That is the real reason of the limit, so only the local broker's
# transport applies it (HA-190); a design any other way in (the connect box and the store take 256 KiB) is far below it.
# tests/test_oversized_design.py holds the headroom.
MAX_MESSAGE: Final = 448 * 1024
DN_STATE: Final = "dn/lumilang/state"
DN_PATCH: Final = "dn/lumilang/patch"
DN_BRIGHTNESS: Final = "dn/brightness"
DN_REV: Final = "dn/lumilang/rev"  # retained {"r","doc","state"}: what a waking panel checks against its glass (DEV-38)
DN_THEME: Final = "dn/lumilang/theme"
DN_POWER: Final = "dn/config/power"  # retained sleep settings; HA sends only wake_off, stamped (display-fleet PWR-3)
DN_TIME: Final = "dn/config/time"  # the zone the panel's clock converts in (HA-40)
DN_CTRL: Final = "dn/ctrl"  # one control line (display-fleet panel/CONTROL.md, OTA-6 RESTART); replies on up/ctrl
UP_CTRL: Final = "up/ctrl"
UP_DEVICE: Final = "up/device"  # what the panel is made of and how it is turned, retained (display-fleet DEV-28)
UP_SETUP: Final = "up/setup"  # the verdict of a board-settings trial, on images that report one (display-fleet DEV-29)
DN_UPDATE: Final = "dn/update"  # a manifest url HA offers the panel, never retained (firmware.py, OTA-24)
UP_UPDATE: Final = "up/update"  # each step of that update as `<percent> <state>`

CONF_PANEL_ID: Final = "panel_id"
CONF_KIND: Final = "kind"  # what an entry is where it is no panel: a linked account (account.py) or the hub
KIND_HUB: Final = "hub"  # the entry Home Assistant loads the integration from, so Displays and the broker survive
CONF_TRANSPORT: Final = "transport"
CONF_BROKER: Final = "broker"
CONF_TLS: Final = "tls"
CONF_ANNOUNCE: Final = "announce"
CONF_ASK_SIZE: Final = "ask_size"  # a browser panel added and not yet asked how big its screen is (HA-154)
# The ident ids (display-fleet DEV-35) heard announcing on this entry's namespace: one is a board that can move.
CONF_IDENTS: Final = "idents"
IDENT_ID: Final = re.compile(r"[0-9a-f]{32}")
WAKE_ID: Final = re.compile(r"[a-z0-9_]{1,8}")  # a wake source id, as the setup line's wake= has it (HW-173)
IDENTS_KEPT: Final = 4
CONF_AREA: Final = "area"  # in a new entry's data only, until setup puts it on the device
CONF_DESIGN: Final = "design"  # an install link's design: in a new entry's data until it is shown
CONF_LOGIN: Final = "broker_login"  # the broker login install.py added for this panel: its username

TRANSPORT_HA: Final = "ha_mqtt"
CONF_CONNECTION: Final = "connection"  # the choice when a panel is added where both HTTPS and HTTP lead here
TRANSPORT_FLEET: Final = "fleet"
TRANSPORT_VIRTUAL: Final = "virtual"
TRANSPORT_WS: Final = "ws"  # the WebSocket link: panels dial in to Home Assistant itself (wslink.py)

# A contract every release honours: browser panels (display-fleet WEB-17) call these by name.
WS_CONNECT: Final = "lumilang/virtual/connect"
WS_PUBLISH: Final = "lumilang/virtual/publish"
WS_MIRROR: Final = "lumilang/virtual/mirror"
WS_BUNDLE: Final = "lumilang/virtual/bundle"  # this release's own frontend only; not in the contract

CONF_TEMPLATE: Final = "template"
CONF_DISPLAY: Final = "display"
CONF_THEME: Final = "theme"
CONF_SEED: Final = "seed"
CONF_LOOK: Final = "look"  # Standard, Material or Glass (styles.py), where a design names none
CONF_BOARD: Final = "board"
CONF_OPTIMISE: Final = "optimise"  # documents go through lumilangopt.py on their way out (default on)
BOARD_AUTO: Final = "auto"
BOARD_CUSTOM: Final = "custom"
CONF_LUMILANG_MCP: Final = "lumilang_mcp_url"
CONF_WAKE_SENSORS: Final = "wake_sensors"  # presence or motion sensors that keep the screen lit (wake.py, HA-131)
CONF_WAKE_DELAY: Final = "wake_off_delay"  # minutes the screen stays lit after the last of them stops
CONF_ASK: Final = "ask_every_time"  # the entities a person marked so (asking.py): registry ids, or ids without one
CONF_STORE: Final = "store_url"  # a LumiLang store the picker reads (HA-30); empty keeps the pinned list
CONF_FIRMWARE_FEED: Final = (
    "firmware_feed"  # "on" or "off": the daily look at lumilang.ai/install/firmware/ (firmware.py)
)
FIRMWARE_FEED_BY_DEFAULT: Final = (
    True  # the one place that says what a person who never chose gets (owner decision open)
)
CONF_CLOUD: Final = "cloud_url"  # the cloud an assistant link goes through (HA-80); empty: no link, no connection
# The address the account link's form starts with. Nothing is dialled at it until a person submits the form.
DEFAULT_CLOUD_URL: Final = "https://lumilang.ai"

EVENT_EMIT: Final = "lumilang_emit"
# A tap on a screen an assistant or the website drew that the person has not confirmed: their automations don't hear it.
EVENT_ASSISTANT_EMIT: Final = "lumilang_assistant_emit"
EVENT_ALERT_ENDED: Final = "lumilang_alert_ended"  # reason: ok, button2, timeout, replaced (alerts.py)
# An alert's layer id, its nodes' id prefix, and the state key that shows it (alerts.py).
ALERT_LAYER: Final = "df_alert"

SERVICE_SHOW: Final = "show"
SERVICE_CLEAR: Final = "clear"
SERVICE_SHOW_WEATHER: Final = "show_weather"
SERVICE_PAGE: Final = "page"
SERVICE_PATCH: Final = "patch"

ATTR_DEVICE_ID: Final = "device_id"
ATTR_DOCUMENT: Final = "document"
ATTR_SPEC: Final = "spec"
ATTR_PAGE: Final = "page"
ATTR_BINDINGS: Final = "bindings"
ATTR_STATE: Final = "state"
ATTR_ACTIONS: Final = "actions"
ATTR_WAIT: Final = "wait"

REPORT_TIMEOUT: Final = 10.0
SLEEPING: Final = "sleeping"  # up/status of a panel between wakes
# A sleeper is available until its last message plus SLEEP_GRACE_FACTOR intervals and SLEEP_GRACE s (HA-88).
SLEEP_GRACE_FACTOR: Final = 1.5
SLEEP_GRACE: Final = 60.0
SLEEP_INTERVAL_MAX: Final = 86400  # s: a larger reported interval cannot hide a missed wake
SLEEPER_QUIET: Final = 10.0  # s of no change before a sleeper's newest screen is published (HA-88)
DOC_SETTLE_S: Final = 2.0  # s a restart waits for the broker's retained dn/lumilang/doc
PATCH_DEBOUNCE: Final = 0.1
# A tap's wait (`<tile>.busy`): shown after BUSY_AFTER s, so an entity that answers at once never flickers; failed
# (shown for FAILED_FOR s) when the script errs or the entity has not answered within its timeout.
BUSY_AFTER: Final = 0.15
FAILED_FOR: Final = 1.5
ANSWER_TIMEOUT: Final = 2.0
ANSWER_TIMEOUTS: Final = {"lock": 3.0}
SETPOINT_QUIET: Final = (
    1.0  # s of quiet that ends a run of setpoint taps: then the newest goes (HA's own card: 1000 ms)
)
SETPOINT_MAX: Final = 4.0  # s the first of a run of taps may be held, whatever follows
LEAD_FOR: Final = 3.5  # after a tap: the longest timeout and a margin
# Without an up/status topic (no last will yet), a live health publish within
# this many seconds is what "online" means.
HEALTH_STALE: Final = 180
AWAY_AFTER: Final = 3600  # s not online before a repair says so
SEEN_SAVE_EVERY: Final = 600  # s the store waits to write a panel's last-heard time: it is kept over a restart

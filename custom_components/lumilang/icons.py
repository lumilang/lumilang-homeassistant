"""What the panel's faces carry: its icons (Phosphor, or MDI where it has them), which one an entity gets, its text."""

from __future__ import annotations

from collections.abc import Container
import re
import unicodedata

# panel/main/theme/hearth_*.c: the text face's lv_font_conv ranges, as a regex class; outside it, a box.
FACE = " -~\u00a0-\u00ff\u2013\u2014\u2018-\u201d\u2022\u2026\u20ac"
_NOT_FACE = re.compile(f"[^{FACE}]")
GAP_LEFT = " +(?=[ .,!?;:]|$)"
_GAP_LEFT = re.compile(GAP_LEFT)  # the spaces a dropped character left behind

# panel/main/theme/icons_regular_24.c: every codepoint in its lv_font_conv line, by Phosphor name.
GLYPHS: dict[str, int] = {
    "house": 0xE2C2,
    "lightbulb": 0xE2DC,
    "lamp": 0xE638,
    "sun": 0xE472,
    "moon": 0xE330,
    "thermometer": 0xE5C6,
    "snowflake": 0xE5AA,
    "flame": 0xE624,
    "fan": 0xE9F2,
    "drop": 0xE210,
    "wind": 0xE5D2,
    "plug": 0xE946,
    "power": 0xE3DA,
    "lock": 0xE2FA,
    "lock-open": 0xE306,
    "door": 0xE61C,
    "garage": 0xECD6,
    "television": 0xE754,
    "speaker-high": 0xE44A,
    "speaker-slash": 0xE45A,
    "speaker-low": 0xE44C,
    "play": 0xE3D0,
    "pause": 0xE39E,
    "skip-back": 0xE5A4,
    "skip-forward": 0xE5A6,
    "shuffle": 0xE422,
    "music-notes": 0xE340,
    "bell": 0xE0CE,
    "bell-slash": 0xE0D4,
    "calendar": 0xE108,
    "clock": 0xE19A,
    "gear": 0xE270,
    "wifi-high": 0xE4EA,
    "wifi-slash": 0xE4F2,
    "battery-medium": 0xE0C6,
    "arrow-left": 0xE058,
    "arrow-right": 0xE06C,
    "caret-up": 0xE13C,
    "caret-down": 0xE136,
    "caret-left": 0xE138,
    "caret-right": 0xE13A,
    "plus": 0xE3D4,
    "minus": 0xE32A,
    "check": 0xE182,
    "x": 0xE4F6,
    "warning": 0xE4E0,
    "info": 0xE2CE,
    "bed": 0xE0CC,
    "couch": 0xE7F6,
    "fork-knife": 0xE262,
    "bathtub": 0xE81E,
    "car": 0xE112,
    "camera": 0xE10E,
    "shield-check": 0xE40C,
    "timer": 0xE492,
    "cloud-rain": 0xE1B4,
    "cloud-sun": 0xE540,
    "leaf": 0xE2DA,
    "eye": 0xE220,
    "eye-slash": 0xE224,
    "sliders-horizontal": 0xE434,
    "dots-three": 0xE1FE,
    "list": 0xE2F0,
    "broadcast": 0xE0F2,
    "cooking-pot": 0xE764,
    "washing-machine": 0xEDE8,
    "armchair": 0xE012,
    "stairs": 0xE8EC,
    "tree": 0xE6DA,
    "desk": 0xED16,
}

# mdi: names HA users write, onto the nearest glyph above; anything else falls back to the domain's.
MDI: dict[str, str] = {
    "lightbulb": "lightbulb",
    "lightbulb-outline": "lightbulb",
    "lightbulb-group": "lightbulb",
    "ceiling-light": "lamp",
    "floor-lamp": "lamp",
    "lamp": "lamp",
    "desk-lamp": "lamp",
    "thermometer": "thermometer",
    "thermostat": "thermometer",
    "home-thermometer": "thermometer",
    "radiator": "flame",
    "fire": "flame",
    "snowflake": "snowflake",
    "air-conditioner": "snowflake",
    "fan": "fan",
    "water": "drop",
    "water-percent": "drop",
    "weather-windy": "wind",
    "power-plug": "plug",
    "power-socket-eu": "plug",
    "power": "power",
    "lock": "lock",
    "lock-open": "lock-open",
    "lock-open-variant": "lock-open",
    "door": "door",
    "door-open": "door",
    "garage": "garage",
    "garage-open": "garage",
    "television": "television",
    "tv": "television",
    "speaker": "speaker-high",
    "volume-high": "speaker-high",
    "volume-off": "speaker-slash",
    "music": "music-notes",
    "play": "play",
    "pause": "pause",
    "stop": "x",  # this font has no stop sign
    "bell": "bell",
    "doorbell": "bell",
    "calendar": "calendar",
    "clock": "clock",
    "timer": "timer",
    "cog": "gear",
    "wifi": "wifi-high",
    "battery": "battery-medium",
    "bed": "bed",
    "sofa": "couch",
    "silverware-fork-knife": "fork-knife",
    "bathtub": "bathtub",
    "car": "car",
    "cctv": "camera",
    "camera": "camera",
    "shield-check": "shield-check",
    "shield-home": "shield-check",
    "weather-sunny": "sun",
    "weather-night": "moon",
    "weather-partly-cloudy": "cloud-sun",
    "weather-rainy": "cloud-rain",
    "leaf": "leaf",
    "eye": "eye",
    "motion-sensor": "eye",
    "home": "house",
    "cast": "television",
    "account": "house",
    "palette": "sliders-horizontal",
    "washing-machine": "washing-machine",
    "stove": "cooking-pot",
    "stairs": "stairs",
    "tree": "tree",
    # Common entity icons with no glyph of their own: the nearest the face has. A blind's slats are the three bars.
    "window-shutter": "list",
    "window-shutter-open": "list",
    "blinds": "list",
    "blinds-open": "list",
    "blinds-horizontal": "list",
    "blinds-horizontal-closed": "list",
    "roller-shade": "list",
    "roller-shade-closed": "list",
    "curtains": "list",
    "curtains-closed": "list",
    "awning-outline": "list",
    "gate": "door",
    "gate-open": "door",
    "movie": "television",
    "movie-open": "television",
    "movie-roll": "television",
    "theater": "television",
    "water-boiler": "flame",
    "air-humidifier": "drop",
    "valve": "drop",
    "sprinkler": "drop",
    "sprinkler-variant": "drop",
    "bell-ring": "bell",
    "alarm-light": "bell",
    "door-closed": "door",
    "home-assistant": "house",
    "weather-sunset": "sun",
    "white-balance-sunny": "sun",
    "power-standby": "power",
    "bed-empty": "bed",
    "arrow-up": "caret-up",
    "arrow-down": "caret-down",
}

DOMAIN_ICON: dict[str, str] = {
    "light": "lightbulb",
    "switch": "power",
    "input_boolean": "power",
    "fan": "fan",
    "climate": "thermometer",
    "water_heater": "flame",
    "humidifier": "drop",
    "cover": "list",
    "lock": "lock",
    "media_player": "speaker-high",
    "scene": "sliders-horizontal",
    "script": "play",
    "button": "check",
    "input_button": "check",
    "automation": "gear",
    "sensor": "info",
    "binary_sensor": "eye",
    "person": "house",
    "device_tracker": "house",
    "weather": "cloud-sun",
    "camera": "camera",
    "alarm_control_panel": "shield-check",
    "siren": "bell",
    "vacuum": "house",
    "timer": "timer",
    "calendar": "calendar",
}

DEVICE_CLASS_ICON: dict[str, str] = {
    "temperature": "thermometer",
    "humidity": "drop",
    "moisture": "drop",
    "battery": "battery-medium",
    "power": "plug",
    "energy": "plug",
    "outlet": "plug",
    "door": "door",
    "garage_door": "garage",
    "garage": "garage",
    "gate": "door",
    "window": "door",
    "motion": "eye",
    "occupancy": "eye",
    "presence": "eye",
    "connectivity": "wifi-high",
    "lock": "lock",
    "smoke": "warning",
    "gas": "warning",
    "problem": "warning",
    "safety": "warning",
    "tv": "television",
    "speaker": "speaker-high",
    "wind_speed": "wind",
    "timestamp": "clock",
}

WEATHER_ICON: dict[str, str] = {
    "sunny": "sun",
    "clear-night": "moon",
    "partlycloudy": "cloud-sun",
    "cloudy": "cloud-sun",
    "fog": "cloud-sun",
    "rainy": "cloud-rain",
    "pouring": "cloud-rain",
    "lightning": "cloud-rain",
    "lightning-rainy": "cloud-rain",
    "hail": "cloud-rain",
    "snowy": "snowflake",
    "snowy-rainy": "snowflake",
    "windy": "wind",
    "windy-variant": "wind",
    "exceptional": "warning",
}


def glyph(name: str) -> str:
    """The character for a glyph name; unknown names are a question mark in a circle (info)."""
    return chr(GLYPHS.get(name, GLYPHS["info"]))


def pick(icon: str | None, domain: str, device_class: str | None = None) -> str:
    """The glyph for an entity: its `icon` (a glyph or mdi: name) if the face has one, else a default."""
    if icon:
        name = icon.removeprefix("mdi:").removeprefix("ph:")
        name = MDI.get(name, name)
        if name in GLYPHS:
            return glyph(name)
    if device_class and device_class in DEVICE_CLASS_ICON:
        return glyph(DEVICE_CLASS_ICON[device_class])
    return glyph(DOMAIN_ICON.get(domain, "info"))


# display-fleet panel/main/images/mdi.txt at 7569174a (#1115): the `mdi:` built-ins a panel with caps "mdi" carries.
_MDI_NAMES = """
    lightbulb lightbulb-off lightbulb-group ceiling-light floor-lamp lamp led-strip-variant toggle-switch-variant
    toggle-switch-variant-off toggle-switch-outline toggle-switch-off-outline power-plug power-plug-off power fan
    fan-off window-shutter window-shutter-open blinds blinds-open blinds-horizontal blinds-horizontal-closed
    curtains curtains-closed roller-shade roller-shade-closed awning-outline garage garage-open gate gate-open
    door-open door-closed window-open window-closed valve valve-open valve-closed arrow-up arrow-down stop lock
    lock-open lock-open-variant lock-alert lock-clock thermostat thermostat-auto fire snowflake
    sun-snowflake-variant water-percent air-conditioner radiator water-boiler air-humidifier leaf home bed sofa cast
    cast-connected speaker television play pause skip-next skip-previous volume-high volume-medium volume-low
    volume-off shuffle-variant repeat music shield shield-off shield-home shield-lock shield-moon shield-airplane
    shield-outline shield-sync security bell-ring robot-vacuum robot-mower account account-arrow-right home-account
    palette script-text gesture-tap-button robot cctv video video-off thermometer gauge flash lightning-bolt
    current-ac sine-wave battery battery-50 battery-10 battery-charging battery-alert molecule-co2 molecule-co
    air-filter blur brightness-5 clock-outline signal wifi wifi-off water cash counter speedometer meter-gas
    solar-power home-battery transmission-tower motion-sensor motion-sensor-off smoke-detector smoke-detector-alert
    water-alert water-off check-circle alert-circle check-network-outline close-network-outline vibrate
    weather-sunny weather-night weather-cloudy weather-partly-cloudy weather-rainy weather-pouring weather-snowy
    weather-snowy-rainy weather-fog weather-hail weather-lightning weather-lightning-rainy weather-windy
    weather-windy-variant alert-circle-outline cog chevron-left chevron-right chevron-up chevron-down close check
    plus minus dots-horizontal menu information-outline alert bell bell-off timer-outline calendar image
    format-list-bulleted ray-vertex map-marker-radius form-textbox eye-check calendar-clock
"""
MDI_SUBSET: frozenset[str] = frozenset(_MDI_NAMES.split())

# HA's default icon per domain and device class, where the subset has it.
DOMAIN_MDI: dict[str, str] = {
    "light": "lightbulb",
    "switch": "toggle-switch-variant",
    "input_boolean": "toggle-switch-outline",
    "fan": "fan",
    "climate": "thermostat",
    "water_heater": "water-boiler",
    "humidifier": "air-humidifier",
    "cover": "window-shutter",
    "valve": "valve",
    "lock": "lock",
    "media_player": "cast",
    "scene": "palette",
    "script": "script-text",
    "button": "gesture-tap-button",
    "input_button": "gesture-tap-button",
    "automation": "robot",
    "sensor": "gauge",
    "binary_sensor": "check-circle",
    "person": "account",
    "device_tracker": "account",
    "weather": "weather-partly-cloudy",
    "camera": "video",
    "image": "image",
    "alarm_control_panel": "shield",
    "siren": "bell-ring",
    "vacuum": "robot-vacuum",
    "lawn_mower": "robot-mower",
    "timer": "timer-outline",
    "calendar": "calendar",
    "number": "ray-vertex",
    "input_number": "ray-vertex",
    "select": "format-list-bulleted",
    "input_select": "format-list-bulleted",
    "text": "form-textbox",
    "input_text": "form-textbox",
    "zone": "map-marker-radius",
    "sun": "weather-sunny",
    "screen": "information-outline",
}

DEVICE_CLASS_MDI: dict[str, str] = {
    "temperature": "thermometer",
    "humidity": "water-percent",
    "moisture": "water",
    "battery": "battery",
    "power": "flash",
    "energy": "lightning-bolt",
    "current": "current-ac",
    "voltage": "sine-wave",
    "carbon_dioxide": "molecule-co2",
    "carbon_monoxide": "molecule-co",
    "pm25": "blur",
    "illuminance": "brightness-5",
    "signal_strength": "signal",
    "gas": "meter-gas",
    "monetary": "cash",
    "speed": "speedometer",
    "pressure": "gauge",
    "timestamp": "clock-outline",
    "door": "door-closed",
    "garage_door": "garage",
    "garage": "garage",
    "window": "window-closed",
    "motion": "motion-sensor",
    "occupancy": "home-account",
    "presence": "home",
    "connectivity": "check-network-outline",
    "smoke": "smoke-detector",
    "problem": "alert-circle",
    "safety": "check-circle",
    "vibration": "vibrate",
    "lock": "lock",
    "outlet": "power-plug",
    "tv": "television",
    "speaker": "speaker",
    "shutter": "window-shutter",
    "blind": "blinds",
    "curtain": "curtains",
    "shade": "roller-shade",
    "awning": "awning-outline",
    "gate": "gate",
}

WEATHER_MDI: dict[str, str] = {
    "sunny": "weather-sunny",
    "clear-night": "weather-night",
    "partlycloudy": "weather-partly-cloudy",
    "cloudy": "weather-cloudy",
    "fog": "weather-fog",
    "rainy": "weather-rainy",
    "pouring": "weather-pouring",
    "lightning": "weather-lightning",
    "lightning-rainy": "weather-lightning-rainy",
    "hail": "weather-hail",
    "snowy": "weather-snowy",
    "snowy-rainy": "weather-snowy-rainy",
    "windy": "weather-windy",
    "windy-variant": "weather-windy-variant",
    "exceptional": "alert-circle-outline",
}
_PH_MDI = {"clock": "clock-outline", "arrow-right": "chevron-right"}


def _nearest() -> dict[str, str]:
    """Each `mdi:` name MDI knows and the panel lacks, onto a built-in that maps to the same glyph."""
    near: dict[str, str] = {}
    for name in sorted(MDI_SUBSET):
        glyph_name = MDI.get(name)
        if glyph_name:
            near.setdefault(glyph_name, name)
    return {name: near[g] for name, g in MDI.items() if name not in MDI_SUBSET and g in near}


MDI_NEAR: dict[str, str] = _nearest()


_MDI_SETS = re.compile("^(?:mdi|hass|hassio|hademo):")  # Home Assistant draws all four from Material Design Icons


def mdi_name(icon: str | None) -> str:
    """An icon's Material Design name, bare; any other set's (`phu:`) keeps its prefix, so no name matches it."""
    return _MDI_SETS.sub("", icon or "")


def pick_mdi(icon: str | None, domain: str, device_class: str | None = None, drawn: Container[str] = ()) -> str:
    """`mdi:<name>` for an entity: its own icon where the panel has it or `drawn` (an outline goes with the document,
    vector_icons.py) holds it, or the built-in nearest it (MDI_NEAR), else its device class's or domain's."""
    name = mdi_name(icon)
    if name in drawn:
        return f"mdi:{name}"
    name = _PH_MDI.get(name.removeprefix("ph:"), name) if name.startswith("ph:") else name
    name = MDI_NEAR.get(name, name)
    if name in MDI_SUBSET:
        return f"mdi:{name}"
    if device_class and device_class in DEVICE_CLASS_MDI:
        return f"mdi:{DEVICE_CLASS_MDI[device_class]}"
    return f"mdi:{DOMAIN_MDI.get(domain, 'information-outline')}"


def mdi_capable(caps: frozenset[str]) -> bool:
    """A panel that draws `mdi:` built-ins and tints them by state (display-fleet UI-63, UI-60)."""
    return {"mdi", "tint_state"} <= caps


# The subscript and superscript digits (models write CO₂, H₂O) are the plain digits: dropped, they would read "CO".
_DIGITS = {chr(0x2080 + n): str(n) for n in range(10)} | {
    chr(c): str(n) for c, n in ((0x2070, 0), *((0x2074 + k, 4 + k) for k in range(6)))
}
_FOLDED = str.maketrans(
    {"\u0141": "L", "\u0142": "l", "\u0110": "D", "\u0111": "d", "\u0131": "i", "\u03bc": "\u00b5"}
    | {ord(k): v for k, v in _DIGITS.items()}
)


def _folded(match: re.Match[str]) -> str:
    """The letter the face has in place of one it lacks: the same without its mark (č is c; canonical decomposition, so
    "™" and "㎏" stay compatibility characters and are dropped), the Polish L-stroke as L, Greek mu (the one Home
    Assistant writes in µg/m³) as the micro sign; else nothing."""
    char = match[0].translate(_FOLDED)
    if not _NOT_FACE.fullmatch(char):
        return char
    base, *marks = unicodedata.normalize("NFD", char)
    if _NOT_FACE.fullmatch(base) or not all(unicodedata.combining(m) for m in marks):
        return ""
    return base


def face(text: str) -> str:  # @req HA-202
    """`text` as the text face can draw it: a letter it lacks as its plain form where there is one (ł as l), else
    without it (HA's `♥♥` would draw boxes)."""
    return _GAP_LEFT.sub("", _NOT_FACE.sub(_folded, text)).strip()

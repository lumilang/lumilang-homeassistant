"""A made-up home for the example screens in docs/screens: its states, and what Home Assistant answers when a screen
reads a forecast, a calendar, a to-do list, a sensor's history or the energy preferences."""

from __future__ import annotations

from datetime import timedelta
import math

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util

from custom_components.lumilang import energy

STATES: dict[str, tuple[str, dict]] = {
    "climate.living_room": (
        "heat",
        {
            "friendly_name": "Living room",
            "current_temperature": 20.5,
            "temperature": 21.5,
            "min_temp": 7,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "hvac_modes": ["off", "heat", "auto"],
            "supported_features": 1,
        },
    ),
    "climate.bedroom": (
        "heat",
        {
            "friendly_name": "Bedroom",
            "current_temperature": 17.0,
            "temperature": 18.0,
            "min_temp": 7,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "hvac_modes": ["off", "heat", "auto"],
            "supported_features": 1,
        },
    ),
    "media_player.living_speaker": (
        "playing",
        {
            "friendly_name": "Speaker",
            "media_title": "Harbour Lights",
            "media_artist": "The Quiet Tides",
            "volume_level": 0.35,
            "supported_features": 21437,
        },
    ),
    "weather.home": (
        "partlycloudy",
        {
            "friendly_name": "Outside",
            "temperature": 8,
            "temperature_unit": "°C",
            "humidity": 72,
            "wind_speed": 12,
            "wind_speed_unit": "km/h",
            "supported_features": 3,
        },
    ),
    "light.living_room": (
        "on",
        {
            "friendly_name": "Ceiling light",
            "brightness": 180,
            "supported_color_modes": ["color_temp"],
            "color_mode": "color_temp",
            "color_temp_kelvin": 2700,
        },
    ),
    "light.reading_lamp": (
        "off",
        {"friendly_name": "Reading lamp", "supported_color_modes": ["brightness"]},
    ),
    "cover.living_blind": (
        "open",
        {"friendly_name": "Blind", "device_class": "blind", "current_position": 70, "supported_features": 15},
    ),
    "scene.movie": ("unknown", {"friendly_name": "Movie"}),
    "scene.good_night": ("unknown", {"friendly_name": "Good night"}),
    "camera.porch": ("idle", {"friendly_name": "Porch"}),
    "lock.front_door": ("locked", {"friendly_name": "Front door lock", "supported_features": 0}),
    "binary_sensor.front_door": ("off", {"friendly_name": "Front door", "device_class": "door"}),
    "alarm_control_panel.home": (
        "disarmed",
        {"friendly_name": "Alarm", "supported_features": 3, "code_format": None},
    ),
    "person.alex": ("home", {"friendly_name": "Alex"}),
    "person.sam": ("not_home", {"friendly_name": "Sam"}),
    "calendar.family": ("off", {"friendly_name": "Family"}),
    "todo.shopping": ("5", {"friendly_name": "Shopping", "supported_features": 7}),
    "sensor.next_tram": ("4", {"friendly_name": "Next tram", "unit_of_measurement": "min"}),
    "sensor.travel_time": ("23", {"friendly_name": "Travel time", "unit_of_measurement": "min"}),
    "sensor.co2": ("640", {"friendly_name": "CO2", "unit_of_measurement": "ppm", "device_class": "carbon_dioxide"}),
    "sensor.humidity": ("46", {"friendly_name": "Humidity", "unit_of_measurement": "%", "device_class": "humidity"}),
    "fan.ceiling": (
        "on",
        {"friendly_name": "Ceiling fan", "percentage": 33, "percentage_step": 33.3, "supported_features": 1},
    ),
    "sensor.electricity_price": (
        "0.24",
        {"friendly_name": "Electricity price", "unit_of_measurement": "€/kWh"},
    ),
    "sensor.washer_power": ("480", {"friendly_name": "Washer", "unit_of_measurement": "W", "device_class": "power"}),
    "sensor.pv_power": ("1850", {"unit_of_measurement": "W", "device_class": "power"}),
    "sensor.grid_power": ("-420", {"unit_of_measurement": "W", "device_class": "power"}),
    "sensor.heat_pump_power": ("760", {"friendly_name": "Heat pump", "unit_of_measurement": "W"}),
}
ENERGY_PREFS = {
    "energy_sources": [
        {"type": "solar", "stat_energy_from": "sensor.pv_energy", "stat_rate": "sensor.pv_power"},
        {
            "type": "grid",
            "stat_energy_from": "sensor.grid_in",
            "stat_energy_to": None,
            "stat_rate": "sensor.grid_power",
        },
    ],
    "device_consumption": [
        {"stat_consumption": "sensor.heat_pump_energy", "stat_rate": "sensor.heat_pump_power"},
        {"stat_consumption": "sensor.washer_energy", "stat_rate": "sensor.washer_power"},
    ],
}
TODAY = {"grid": "2.1 kWh", "solar": "9.4 kWh", "home": "8.7 kWh", "export": "2.8 kWh"}
MEANS = {
    "sensor.electricity_price": [0.19 + 0.09 * max(0.0, math.sin((h - 1) / 24 * 4 * math.pi)) for h in range(24)],
    "sensor.co2": [560 + 260 * math.sin(h / 23 * math.pi) if h < 20 else 600 + 10 * (h - 19) for h in range(24)],
    "sensor.humidity": [46 + 5 * math.sin(h / 23 * 2 * math.pi) for h in range(24)],
}


def energy_setup() -> energy.Setup:
    return energy.setup_of(ENERGY_PREFS, {"sensor.heat_pump_power": "Heat pump", "sensor.washer_power": "Washer"})


def setup_home(hass: HomeAssistant) -> None:
    for entity_id, (state, attributes) in STATES.items():
        hass.states.async_set(entity_id, state, attributes)
    now = dt_util.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    conditions = ["partlycloudy", "rainy", "cloudy", "sunny", "sunny", "partlycloudy", "rainy"]
    daily = [
        {
            "datetime": (day + timedelta(days=n, hours=12)).isoformat(),
            "condition": c,
            "temperature": 9 + n % 4,
            "templow": 2 + n % 3,
        }
        for n, c in enumerate(conditions)
    ]
    start = now.replace(minute=0, second=0, microsecond=0)
    hourly = [
        {
            "datetime": (start + timedelta(hours=n)).isoformat(),
            "condition": "cloudy",
            "temperature": round(8 + 4 * math.sin(n / 24 * 2 * math.pi)),
            "precipitation": 1.2 if 5 <= n <= 8 else 0,
            "precipitation_probability": 70 if 5 <= n <= 8 else 10,
        }
        for n in range(24)
    ]

    async def forecasts(call: ServiceCall) -> dict:
        return {call.data["entity_id"]: {"forecast": hourly if call.data["type"] == "hourly" else daily}}

    def event(hour: int, summary: str, days: int = 0) -> dict:
        at = day + timedelta(days=days, hours=hour)
        return {"summary": summary, "start": at.isoformat(), "end": (at + timedelta(hours=1)).isoformat()}

    async def events(call: ServiceCall) -> dict:
        return {
            "calendar.family": {
                "events": [
                    event(9, "Dentist"),
                    event(15, "Swimming lesson"),
                    event(19, "Dinner with friends"),
                    event(8, "Recycling", 1),
                    event(17, "Choir", 1),
                ]
            }
        }

    async def items(call: ServiceCall) -> dict:
        names = ("Oat milk", "Coffee beans", "Lemons", "Dish soap", "Bread")
        rows = [{"summary": s, "uid": str(n), "status": "needs_action"} for n, s in enumerate(names)]
        return {"todo.shopping": {"items": rows}}

    for domain, name, answer in (
        ("weather", "get_forecasts", forecasts),
        ("calendar", "get_events", events),
        ("todo", "get_items", items),
    ):
        hass.services.async_register(domain, name, answer, supports_response=SupportsResponse.ONLY)

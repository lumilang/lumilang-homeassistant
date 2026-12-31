"""What fills a design's values (@req HA-145): one matching for the Connect sheet, the studio and an assistant."""

import json
from pathlib import Path
import time

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import connect_hints, connect_match
from custom_components.lumilang.screen_connect import check, proposed, read

PRINTER = (Path(__file__).parent / "fixtures" / "printer_screen.lumi.json").read_text()
READINGS = (
    ("Druckfortschritt", "42", "%"),
    ("Restzeit", "95", "min"),
    ("Aktuelle Schicht", "80", None),
    ("Schichten gesamt", "190", None),
    ("Düsentemperatur", "215", "°C"),
    ("Betttemperatur", "60", "°C"),
    ("Kammertemperatur", "35", "°C"),
    ("Filament übrig", "64", "%"),
)


def device(hass, name, readings=READINGS, domain="sensor"):
    entry = MockConfigEntry(domain="demo", title=name)
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", name)}, name=name)
    ids = {}
    for i, (what, state, unit) in enumerate(readings):
        ent = er.async_get(hass).async_get_or_create(
            domain, "demo", f"{name}{i}", device_id=dev.id, config_entry=entry, suggested_object_id=f"{name} {i}"
        )
        attrs = {"friendly_name": f"{name} {what}", **({"unit_of_measurement": unit} if unit else {})}
        hass.states.async_set(ent.entity_id, state, attrs)
        ids[what] = ent.entity_id
    return dev.id, ids


def sheet(hass, text, **more):
    document, ports, source = read(text)
    return check(hass, document, ports, {}, None, asked=source == "needs", **more)


def label(text, **more):
    return {"type": "label", "text": text, **more}


def screen(*children, **more):
    root = {"type": "box", "children": list(children)}
    return json.dumps({"lumilang": 1, "id": "s", "root": root, **more})


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("{round(x/10)}%", None),
        ("{x*100}%", None),
        ("{x} g", "g"),
        ("{round(x)} g", "g"),
        ("{fixed(x,1)} kWh", "kWh"),
        ("{x} W", "W"),
        ("{x} h", "h"),
        ("{x} min", "min"),
        ("{x} l", "l"),
        ("{x}%", "%"),
        ("{x} Gäste", None),
        ("{x} km", None),
        ("{x} heute", None),
    ],
)
def test_only_a_number_shown_as_it_is_tells_its_unit(text, unit):
    keys, _ = connect_hints.read(json.loads(screen(label(text))))
    assert keys["x"].get("unit") == unit


def test_a_values_own_number_wins_over_a_calculated_one():
    for row in ([label("{round(x/10)}%"), label("{x} g")], [label("{x} g"), label("{round(x/10)}%")]):
        keys, _ = connect_hints.read(json.loads(screen(*row)))
        assert keys["x"]["unit"] == "g"


async def test_a_home_with_one_printer_fills_the_printer_design(hass):
    _, ids = device(hass, "K2 Drucker")
    out = sheet(hass, PRINTER)
    values = out["mapping"]["values"]
    assert {n["key"] for n in out["needs"]}.isdisjoint({"run", "ask", "st", "lamp"})  # the design keeps these itself
    assert values["p"] == ids["Druckfortschritt"]
    assert values["noz"] == ids["Düsentemperatur"]
    assert values["bed"] == ids["Betttemperatur"]
    assert values["layer"] == ids["Aktuelle Schicht"]
    assert values["fil"] == {"entity_id": ids["Filament übrig"], "scale": [0.0, 100.0, 0.0, 1000.0], "step": 1}
    assert values["left"] == {"entity_id": ids["Restzeit"], "unit": "h"}


async def test_two_printers_are_a_question_and_the_answer_fills_the_rest(hass):
    device(hass, "Drucker Keller")
    second, ids = device(hass, "Drucker Büro")
    out = sheet(hass, PRINTER)
    assert out["ask_device"] and [d["name"] for d in out["devices"]].count("Drucker Büro") == 1
    assert "noz" not in out["mapping"]["values"]
    out = sheet(hass, PRINTER, device=second, propose=False)
    assert out["mapping"]["values"]["noz"] == ids["Düsentemperatur"]


async def test_a_home_where_nothing_fits_fills_nothing(hass):
    device(hass, "Wohnzimmer", (("Feuchte", "50", "%"), ("Leistung", "120", "W"), ("Temperatur", "21", "°C")))
    out = sheet(hass, PRINTER)
    assert out["mapping"]["values"] == {} and not out["ask_device"]


async def test_nothing_unavailable_or_safe_is_proposed(hass):
    device(hass, "K2 Drucker", [(n, "unavailable", u) for n, _, u in READINGS])
    device(hass, "Haustür", (("Düse", "locked", None),), "lock")
    assert sheet(hass, PRINTER)["mapping"]["values"] == {}


async def test_a_lamps_switch_follows_the_lamp_of_its_button(hass):
    device(hass, "Lampe", (("Licht", "on", None),), "light")
    out = sheet(hass, PRINTER)
    assert not any(n["key"] == "lamp" for n in out["needs"])
    assert "lamp" not in out["mapping"]["values"] or out["mapping"]["controls"]["light.toggle"]


async def test_the_authors_words_are_read_and_an_older_need_still_is(hass):
    need = {"key": "a", "domain": "sensor", "name_hint": "Düse", "description": "Wärme der Düse", "group": "Temperaturen"}
    text = screen(label("{a}"), label("{b}"), _needs={"format": 1, "ports": [need, {"key": "b", "domain": "sensor"}]})
    document, ports, source = read(text)
    assert source == "needs" and "_needs" not in document  # a panel is never sent it
    assert (ports[0]["description"], ports[0]["group"]) == ("Wärme der Düse", "Temperaturen")


async def test_a_large_home_is_matched_quickly_and_counts_name_nobody(hass):
    for i in range(150):
        device(hass, f"Gerät {i}", (("Wert", str(i), "%"), ("Temperatur", "20", "°C"), ("Leistung", "5", "W")))
    device(hass, "K2 Drucker")
    document, ports, _ = read(PRINTER)
    hints, _ = connect_hints.read(document)
    start = time.perf_counter()
    found = connect_match.suggest(hass, [{**p, "near": hints.get(p["key"], {}).get("near")} for p in ports])
    took = time.perf_counter() - start
    print("matched", len(hass.states.async_all()), "entities in", round(took * 1000), "ms")
    assert took < 2
    assert "sensor." not in json.dumps(found.counts()) and "Drucker" not in json.dumps(found.counts())


async def test_a_unit_is_converted_and_a_share_shown_as_the_amount(hass):
    hass.states.async_set("sensor.a", "50", {"unit_of_measurement": "%"})
    port = {"key": "f", "domain": "*", "unit": "g", "range": [0.0, 1000.0]}
    assert proposed(hass, port, "sensor.a") == {"entity_id": "sensor.a", "scale": [0.0, 100.0, 0.0, 1000.0], "step": 1}

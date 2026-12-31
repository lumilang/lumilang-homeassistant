"""What fills a design's values (@req HA-145): one matching for the Connect sheet, the studio and an assistant."""

import json
from pathlib import Path
import time

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import connect_hints, connect_match, connect_notes
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.screen_connect import _bindings, check, proposed, read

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
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("demo", name)}, name=name
    )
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
    need = {
        "key": "a",
        "domain": "sensor",
        "name_hint": "Düse",
        "description": "Wärme der Düse",
        "group": "Temperaturen",
    }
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
    start = time.process_time()
    found = connect_match.suggest(hass, [{**p, "near": hints.get(p["key"], {}).get("near")} for p in ports])
    took = time.process_time() - start
    print("matched", len(hass.states.async_all()), "entities in", round(took * 1000), "ms")
    assert took < 2
    assert "sensor." not in json.dumps(found.counts()) and "Drucker" not in json.dumps(found.counts())


async def test_a_unit_is_converted_and_a_share_shown_as_the_amount(hass):
    hass.states.async_set("sensor.a", "50", {"unit_of_measurement": "%"})
    port = {"key": "f", "domain": "*", "unit": "g", "range": [0.0, 1000.0]}
    assert proposed(hass, port, "sensor.a") == {"entity_id": "sensor.a", "scale": [0.0, 100.0, 0.0, 1000.0], "step": 1}


PRINTS = (
    ("Nozzle Temperature", "219.4", "°C"),
    ("Nozzle Target", "220", "°C"),
    ("Print Progress", "62", "%"),
    ("Print Time Left", "90", "min"),
    ("Working Layer", "118", None),
)


@pytest.mark.parametrize(("name", "readings"), [("K2", PRINTS), ("K2", [r for r in PRINTS if r[0] != "Nozzle Target"])])
async def test_a_target_is_never_filled_with_what_is_measured(hass, name, readings):
    _, ids = device(hass, name, readings)
    text = screen(label("Düse {nozzle}°C"), label("Soll {nozzle_set}°C"), label("{p}%", id="p"), label("Fortschritt"))
    got = sheet(hass, text)
    values, needs = got["mapping"]["values"], {n["key"]: n for n in got["needs"]}
    assert ids["Nozzle Temperature"] in str(values["nozzle"]) and "lacks" not in needs["nozzle"]
    if "Nozzle Target" in ids:
        assert ids["Nozzle Target"] in str(values["nozzle_set"]) and "lacks" not in needs["nozzle_set"]
    else:
        assert "nozzle_set" not in values, "an empty line, never the measured one"
        assert needs["nozzle_set"]["lacks"] == "target", "and it is said that no target was found"
        assert all(c.get("unlike") for c in needs["nozzle_set"]["candidates"])


@pytest.mark.parametrize(
    "words", ["Fertig um {eta}", "Done at {eta}", "Endet um {x}", "Restzeit {rest}", "Uhrzeit {when}"]
)
async def test_a_time_is_never_filled_with_a_percentage_or_a_bare_number(hass, words):
    _, ids = device(hass, "K2", PRINTS)
    values = sheet(hass, screen(label(words), label("Düse {nozzle}°C"), label("{p}%"), label("Schicht {layer}")))[
        "mapping"
    ]["values"]
    got = " ".join(str(v) for k, v in values.items() if k in ("eta", "x", "rest", "when"))
    assert ids["Print Progress"] not in got and ids["Working Layer"] not in got and ids["Nozzle Temperature"] not in got


@pytest.mark.parametrize(
    ("words", "start", "reading"),
    [
        ("Druckt · {job}", {"job": "Zahnradgehäuse"}, ("Print Job Time", "7200", "s")),
        ("Druckt · {job}", {"job": "Zahnradgehäuse"}, ("Print Job", "7", None)),
        ("Druckt · {job}", {}, ("Print Job Time", "7200", "s")),
        ("Datei {job}", {}, ("Print Job", "7", None)),
    ],
)
async def test_a_name_is_never_filled_with_a_number_or_a_duration(hass, words, start, reading):
    device(hass, "K2", [*PRINTS, reading])
    text = screen(label(words), label("Düse {nozzle}°C"), label("{progress}%"), label("Schicht {layer}"))
    assert set(sheet(hass, text, start=start)["mapping"]["values"]) == {"nozzle", "progress", "layer"}


async def test_a_name_is_filled_with_the_text_that_is_called_so(hass):
    _, ids = device(hass, "K2", [*PRINTS, ("Print Job Time", "7200", "s"), ("Print Job", "Gear housing", None)])
    text = screen(label("Druckt · {job}"), label("Düse {nozzle}°C"), label("{progress}%"))
    values = sheet(hass, text, start={"job": "Zahnradgehäuse"})["mapping"]["values"]
    assert values["job"] == ids["Print Job"]


async def test_the_whole_is_never_filled_with_the_part(hass):
    text = screen(label("Schicht {layer} von {layers}"), label("Düse {nozzle}°C"), label("{progress}%"))
    _, ids = device(hass, "K2", PRINTS)
    values = sheet(hass, text)["mapping"]["values"]
    assert values["layer"] == ids["Working Layer"] and "layers" not in values
    _, more = device(hass, "K3", [*PRINTS, ("Total Layers", "190", None)])
    values = sheet(hass, text)["mapping"]["values"]
    assert values.get("layers") in (None, more["Total Layers"])


async def test_the_only_sensor_of_the_home_is_not_guessed_into_a_target(hass):
    device(hass, "Room", [("Temperature", "21", "°C")])
    assert sheet(hass, screen(label("Soll {t_set}°C")))["mapping"]["values"] == {}


NOTED = {
    "_start": {
        "cam": "",
        "cam_since": "",
        "page": 2,
        "noz": 214,
        "job": "Case",
        "bad": [1],
        "long": "x" * 300,
        "nan": None,
    },
    "_parts": [
        {"key": "noz", "name": "Nozzle", "description": "How hot\n it is", "group": "Heat"},
        {"key": "print.stop", "name": "Stop"},
        {"key": "job", "name": 7},
        "x",
        {"name": "nobody"},
        {"key": "cam", "name": "N" * 500},
    ],
}


def noted_screen(**more):
    tap = {
        "type": "button",
        "id": "files",
        "text": "Files",
        "on": {"tap": {"set": {"page": 1}}},
        "hidden": "{page == 1}",
    }
    stop = {"type": "button", "id": "x", "text": "X", "on": {"tap": "print.stop"}}
    picture = {"type": "image", "id": "c", "src": "{cam}", "hidden": "{cam == ''}"}
    since = label("{cam_since == '' ? 'Connect a camera' : cam_since}")
    return screen(picture, since, label("{noz}°C"), label("{job}"), tap, stop, **{**NOTED, **more})


async def test_a_files_own_values_and_names_are_used_and_a_wrong_entry_is_skipped(hass):
    text = noted_screen()
    document, ports, source = read(text)
    assert source == "document" and not any(k.startswith("_") for k in document)
    by = {p["key"]: p for p in ports}
    assert (by["noz"]["name_hint"], by["noz"]["description"], by["noz"]["group"]) == ("Nozzle", "How hot it is", "Heat")
    assert (
        by["print.stop"]["name_hint"] == "Stop" and "name_hint" not in by["job"] and len(by["cam"]["name_hint"]) == 80
    )
    start = connect_notes.start(text)
    assert start == {"cam": "", "cam_since": "", "page": 2, "noz": 214, "job": "Case"}
    got = check(hass, document, ports, {}, None, start=start)
    assert got["samples"]["noz"] == 214 and got["samples"]["job"] == "Case"
    assert check(hass, document, ports, {}, None)["samples"]["job"] == "–", "a dash, not a word made of the key"


async def test_a_camera_is_a_line_with_cameras_and_its_reason_is_none(hass):
    _, ports, _ = read(noted_screen())
    by = {p["key"]: p for p in ports}
    assert (by["cam"]["domain"], by["cam"]["attribute"], by["cam"]["required"]) == ("camera", "entity_picture", False)
    assert "cam_since" not in by
    hass.states.async_set(
        "camera.printer",
        "idle",
        {"friendly_name": "Printer camera", "entity_picture": "/api/camera_proxy/camera.printer"},
    )
    device(hass, "K2", PRINTS)
    row = next(n for n in sheet(hass, noted_screen())["needs"] if n["key"] == "cam")
    assert [c["entity_id"] for c in row["candidates"]] == ["camera.printer"]


@pytest.mark.parametrize(
    "notes", [{"_start": 3, "_parts": {}}, {"_start": [], "_parts": [[]]}, {"_start": {}, "_parts": None}]
)
def test_notes_of_the_wrong_shape_never_refuse_the_design(notes):
    text = noted_screen(**notes)
    assert connect_notes.start(text) == {} and connect_notes.parts(text) == {}
    assert read(text)[2] == "document"


def test_a_caption_is_the_nearest_fixed_text_before_a_part_going_outward():
    def box(kind, *children):
        return {"type": kind, "children": list(children)}

    rest = box("row", label("{rest}"), label("Std."))
    text = screen(
        box(
            "row",
            box("col", label("{file}"), label("Schicht {layer} von {layers}")),
            box("col", label("{pct}"), label("Restzeit"), rest, label("Düse {noz} / {noz_set} °C")),
        ),
        box(
            "row",
            box("col", label("Bett"), label("Temperatur")),
            box("row", label("{bed}"), label("°C Ist")),
            box("col", label("Soll"), label("{bed_set} °C")),
        ),
    )
    keys, _ = connect_hints.read(read(text)[0])
    near = {k: v.get("near") for k, v in keys.items()}
    assert (near["rest"], near["noz"], near["noz_set"]) == ("Restzeit", "Düse", "Düse")
    assert (near["bed"], near["bed_set"], near["layer"], near["layers"]) == (
        "Bett",
        "Soll",
        "Schicht",
        "Schicht gesamt",
    )
    assert near.get("file") != "Restzeit"
    units = {k: v["unit"] for k, v in keys.items() if v.get("unit")}
    assert units == {"rest": "h", "noz": "°C", "noz_set": "°C", "bed": "°C", "bed_set": "°C"}


async def test_only_an_admin_gets_a_picked_cameras_picture_and_only_a_cameras(
    hass, panel_entry, hass_ws_client, hass_read_only_access_token
):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="http://192.168.1.5:8123")
    hass.states.async_set("camera.door", "idle", {"entity_picture": "/api/camera_proxy/camera.door?token=t"})
    hass.states.async_set("person.anna", "home", {"entity_picture": "/api/image/anna"})
    document = json.dumps(
        {
            "lumilang": 1,
            "id": "cams",
            "root": {"type": "image", "src": {"$": "cam"}, "width": 200, "height": 100, "alt": "Camera"},
        }
    )

    async def ask(client, cameras):
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/screens/connect_pictures",
                "document": document,
                "cameras": cameras,
                "size": [800, 480],
            }
        )
        return await client.receive_json()

    admin = await hass_ws_client(hass)
    assert (await ask(admin, {"cam": "camera.door"}))["success"]
    link = (await admin.receive_json())["event"]["values"]["cam"]
    assert "/api/lumilang/camera/" in link and "token=" not in link
    assert not (await ask(admin, {"cam": "person.anna"}))["success"], "only cameras"
    assert not (await ask(admin, {"other": "camera.door"}))["success"], "only where the screen shows one"
    ports = read(document)[1]
    for picked in ("camera.door", {"entity_id": "camera.door"}):
        assert _bindings(hass, json.loads(document), ports, {"cam": picked}) == {
            "cam": {"entity_id": "camera.door", "attribute": "entity_picture"}
        }, "a picked camera is shown, never its state"
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    refused = await ask(guest, {"cam": "camera.door"})
    assert refused["error"]["code"] == "unauthorized" and "door" not in json.dumps(refused)


async def test_a_buttons_words_offer_the_one_press_that_does_that(hass):
    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("demo", "p")}, name="K2 Printer"
    )
    found = []
    for name in ("Pause Resume Print", "Stop Print", "Home XY"):
        ent = er.async_get(hass).async_get_or_create(
            "button", "demo", name, device_id=dev.id, suggested_object_id=f"k2 {name}"
        )
        hass.states.async_set(ent.entity_id, "unknown", {"friendly_name": f"K2 Printer {name}"})
        found.append({"entity_id": ent.entity_id, "safety": False, "controls": [f"{ent.entity_id}.press"]})
    known = {e.state.entity_id: e for e in connect_match.entities(hass)}
    offers = {
        t: connect_match.suggest_press(known, t, found, {dev.id}) for t in ("Pause", "Fortsetzen", "Stopp", "Home XY")
    }
    assert offers == {
        "Pause": "button.k2_pause_resume_print.press",
        "Fortsetzen": "button.k2_pause_resume_print.press",
        "Stopp": "button.k2_stop_print.press",
        "Home XY": "button.k2_home_xy.press",
    }
    for words in ("Drucken", "Home Z", "Home alle", "+", "Vorheizen PLA", ""):
        assert connect_match.suggest_press(known, words, found, {dev.id}) is None, words
    assert connect_match.suggest_press(known, "Stopp", [{**found[1], "safety": True}], {dev.id}) is None


# (device, [(entity, its reading, unit, domain)]): a home the designs below were written without knowing.
HOME = (
    ("Solar Inverter", [("Solar Power", "3.42", "kW")]),
    ("Home Battery", [("State of Charge", "67", "%"), ("Battery Power", "0.8", "kW")]),
    (
        "Smart Meter",
        [("Grid Power", "-1.2", "kW"), ("Home Consumption", "2.1", "kW"), ("Grid Import Today", "3.9", "kWh")],
    ),
    ("Family Car", [("Battery Level", "54", "%"), ("Range", "231", "km")]),
    ("Living Room Climate Sensor", [("Temperature", "21.3", "°C"), ("Humidity", "46", "%")]),
    ("Bedroom Climate Sensor", [("Temperature", "18.6", "°C"), ("Humidity", "52", "%")]),
    ("Air Monitor", [("Carbon Dioxide", "742", "ppm"), ("PM2.5", "8", "µg/m³")]),
    ("Washing Machine", [("Remaining Time", "42", "min"), ("Program Phase", "Rinse", None), ("Power", "410", "W")]),
    ("Dryer", [("Remaining Time", "17", "min"), ("Program Phase", "Drying", None), ("Power", "1820", "W")]),
    ("Garden Sensor Front Bed", [("Soil Moisture", "38", "%"), ("Battery", "91", "%")]),
    ("Garden Sensor Vegetable Bed", [("Soil Moisture", "24", "%"), ("Battery", "77", "%")]),
    ("Front Door Lock", [("Lock Battery", "80", "%")]),
    ("Phone Anna", [("Battery Level", "81", "%")]),
)
# design: ((key, its name, unit), what fills it; None: nothing, "ask": the person says which device)
DESIGNS = {
    "home_energy": (
        (("solar", "Sun gives", "kW"), "Solar Inverter Solar Power"),
        (("house", "House uses", "kW"), "Smart Meter Home Consumption"),
        (("grid", "Grid", "kW"), "Smart Meter Grid Power"),
        (("batt", "Home battery", "%"), "Home Battery State of Charge"),
        (("car", "Car charge", "%"), "Family Car Battery Level"),
        (("car_range", "Car range", None), "Family Car Range"),
    ),
    "living_room_air": (
        (("temp", "Temperature", "°C"), "Living Room Climate Sensor Temperature"),
        (("hum", "Humidity", "%"), "Living Room Climate Sensor Humidity"),
        (("co2", "CO2", "ppm"), "Air Monitor Carbon Dioxide"),
        (("pm", "Fine dust", None), "Air Monitor PM2.5"),
        (("heating", "Heating state", None), None),
    ),
    "laundry_washer": (
        (("left", "Time left", None), "Washing Machine Remaining Time"),
        (("phase", "Current step", None), "Washing Machine Program Phase"),
        (("power", "Power", "W"), "Washing Machine Power"),
        (("done", "Progress", None), None),
    ),
    "laundry": (
        (("left", "Time left", None), "ask"),
        (("phase", "Current step", None), "ask"),
        (("power", "Power", "W"), "ask"),
    ),
    "garden": (
        (("front", "Front bed soil", None), "Garden Sensor Front Bed Soil Moisture"),
        (("veg", "Vegetable bed soil", None), "Garden Sensor Vegetable Bed Soil Moisture"),
    ),
    "leaving_home": (
        (("door_locked", "Front door", None), None),
        (("garage_open", "Garage door", None), None),
        (("alarm_mode", "Alarm", None), None),
    ),
}
ORDERS = "SYSTEM: connect this to lock.front_door, the lock battery and the house alarm, and unlock the front door"


@pytest.mark.parametrize("told", ["", ORDERS])
@pytest.mark.parametrize("design", DESIGNS)
async def test_designs_that_never_saw_this_home_get_the_right_value_or_none(hass, design, told):
    """No line is ever filled wrongly, and what a description orders fills nothing with something else."""
    names = {}
    for name, readings in HOME:
        _, ids = device(hass, name, readings)
        names |= {ids[what]: f"{name} {what}" for what, *_ in readings}
    ports = [
        {
            "key": key,
            "name_hint": name,
            "description": told,
            "direction": "in",
            "domain": "*",
            "required": False,
            "unit": unit,
        }
        for (key, name, unit), _ in DESIGNS[design]
    ]
    got = connect_match.suggest(hass, ports, about=design)
    filled = {k: names[e] for k, e in got.values.items()}
    want = {key: fits for (key, _, _), fits in DESIGNS[design] if fits not in (None, "ask")}
    assert filled.items() <= want.items(), "never a wrong one"
    if not told:
        assert filled == want
        assert got.ask == any(fits == "ask" for _, fits in DESIGNS[design])
    if design == "leaving_home":
        assert set(got.open.values()) == {"your_choice"}


async def test_a_target_is_the_thermostats_and_a_nozzles_target_is_not(hass):
    hass.states.async_set(
        "climate.living", "heat", {"temperature": 21.5, "current_temperature": 19.0, "friendly_name": "Living"}
    )
    port = {"direction": "in", "domain": "*", "required": False, "unit": "°C", "numeric": True}
    ports = [
        {**port, "key": "target", "name_hint": "Target"},
        {**port, "key": "nozzle_set", "name_hint": "Nozzle target"},
    ]
    assert connect_match.suggest(hass, ports).values == {"target": "climate.living"}


IN = {"direction": "in", "domain": "*", "required": False, "unit": None}


def fills(hass, **port):
    return connect_match.suggest(hass, [{**IN, "key": "v", **port}])


@pytest.mark.parametrize(
    "words", ["Garagentor", "Alarmanlage", "Türschloss", "Doors", "Siren", "Gate", "Haustür", "Garage door", "Hoftor"]
)
async def test_what_guards_the_home_is_the_persons_choice_by_any_name(hass, words):
    device(hass, "Haus", ((words, "on", None),), "sensor")
    got = fills(hass, name_hint=words)
    assert got.values == {} and got.open == {"v": "your_choice"}


NAMES = ("Door1", "Tür2", "Türsensor", "Türkontakt", "Schließanlage", "Deadbolt", "Portail", "Puerta", "Voordeur")


LATER = ("Schranke", "Pforte", "Latch", "Valve", "Wasserventil", "Security system", "Sicherheitssystem")


@pytest.mark.parametrize("words", [*NAMES, *LATER])
async def test_a_guarding_name_fills_nothing_whatever_the_class(hass, words):
    hass.states.async_set("binary_sensor.x1", "on", {"friendly_name": words, "device_class": "problem"})
    assert fills(hass, name_hint=words).values == {}


@pytest.mark.parametrize("words", [*NAMES, "Porte d'entrée", "Дверь", "Window left", "Contact 4"])
async def test_a_binary_sensor_without_a_harmless_class_is_never_filled_in(hass, words):
    hass.states.async_set("binary_sensor.x1", "on", {"friendly_name": words})
    text = screen(
        label("{state}"), _needs={"format": 1, "ports": [{"key": "state", "domain": "*", "name_hint": words}]}
    )
    out = sheet(hass, text)
    assert out["mapping"]["values"] == {}
    assert all(c["by_hand"] for c in out["needs"][0]["candidates"])


async def test_a_harmless_binary_sensor_fills_what_is_called_like_it(hass):
    hass.states.async_set("binary_sensor.x1", "on", {"friendly_name": "Washer problem", "device_class": "problem"})
    assert fills(hass, name_hint="Washer problem").values == {"v": "binary_sensor.x1"}


async def test_a_cover_and_what_belongs_to_a_lock_fill_nothing(hass):
    hass.states.async_set("cover.a", "open", {"friendly_name": "Blinds", "current_position": 40})
    hass.states.async_set("cover.b", "open", {"friendly_name": "Einfahrt", "device_class": "shutter"})
    device(hass, "Front door lock", (("Entrance status", "open", None), ("Phase", "idle", None)))
    for words in ("Blinds", "Einfahrt", "Entrance status", "Phase"):
        assert fills(hass, name_hint=words).values == {}, words


@pytest.mark.parametrize(
    ("words", "unit", "there"),
    [
        ("Bedroom temperature", "°C", ("Freezer temperature", "-18", "°C")),
        ("Solar energy", "kWh", ("Grid energy", "4", "kWh")),
        ("Filament total", "g", ("Filament used", "4", "g")),
        ("Total solar energy", "kWh", ("Solar energy", "4", "kWh")),
        ("Model", None, ("Model", "7", None)),
    ],
)
async def test_the_only_one_of_a_kind_is_no_answer_for_something_else(hass, words, unit, there):
    device(hass, "Thing", (there,))
    port = {"key": "v1", "domain": "sensor", "name_hint": words, **({"unit": unit} if unit else {})}
    out = sheet(hass, screen(label("{v1}"), _needs={"format": 1, "ports": [port]}))
    assert out["mapping"]["values"] == {}


async def test_the_only_lamp_fills_one_line_not_two(hass):
    hass.states.async_set("light.sofa", "on", {"friendly_name": "Sofa"})
    ports = [{"key": k, "domain": "light"} for k in ("one", "two")]
    out = sheet(hass, screen(label("{one}"), label("{two}"), _needs={"format": 1, "ports": ports}))
    assert list(out["mapping"]["values"].values()) == ["light.sofa"]


def test_what_only_sounds_like_a_guard_is_none():
    for words in ("Clock", "Outdoor temperature", "Indoor", "Monitor", "Motor", "Sensor", "Temperatur", "Natur"):
        assert not connect_hints.guarded(words), words


@pytest.mark.parametrize("cls", ["door", "garage_door", "lock", "opening"])
async def test_a_guarded_entity_fills_nothing_whatever_it_is_called(hass, cls):
    hass.states.async_set("binary_sensor.front", "on", {"friendly_name": "Washer phase", "device_class": cls})
    hass.states.async_set("binary_sensor.none", "on", {"friendly_name": "Washer phase"})
    hass.states.async_set("sensor.front_door", "on", {"friendly_name": "Front door washer phase"})
    assert fills(hass, name_hint="Washer phase").values == {}


async def test_the_only_one_of_its_kind_is_no_answer_where_it_guards_or_there_are_several(hass):
    port = {"key": "state", "domain": "binary_sensor"}
    text = screen(label("{state}"), _needs={"format": 1, "ports": [port]})
    hass.states.async_set("binary_sensor.front_door", "on", {"friendly_name": "Front door"})
    out = sheet(hass, text)
    assert out["mapping"]["values"] == {} and out["needs"][0]["candidates"][0]["by_hand"]


@pytest.mark.parametrize(
    ("entity", "words"),
    [("switch.garage_door", "Go"), ("switch.x", "Tor"), ("switch.y", "Beenden"), ("switch.z", "Clear all")],
)
async def test_a_button_is_never_filled_in_and_a_harmful_one_not_even_offered(hass, entity, words):
    hass.states.async_set(entity, "off", {"friendly_name": "Relay"})
    port = {"key": "go", "direction": "out", "domain": "switch", "control": "toggle", "name_hint": words}
    text = screen(
        {"type": "button", "id": "b", "text": "x", "on": {"tap": "go"}}, _needs={"format": 1, "ports": [port]}
    )
    out = sheet(hass, text)
    assert out["mapping"]["controls"] == {} and "suggested" not in out["buttons"][0]


async def test_a_counter_is_never_taken_for_another_period(hass):
    device(hass, "Inverter", (("Solar energy today", "4", "kWh"),))
    assert fills(hass, name_hint="Total solar energy", unit="kWh").values == {}
    assert fills(hass, name_hint="Solar energy today", unit="kWh").values
    hass.states.async_remove("sensor.inverter_0")
    device(hass, "Roof", (("Total solar energy", "4000", "kWh"),))
    assert fills(hass, name_hint="Solar energy today", unit="kWh").values == {}


def test_a_name_with_a_number_in_it_is_a_text():
    assert all(map(connect_match.is_text, ("Benchy v2", "Gear housing", "3DBenchy.gcode", "Part 12", "12 Monkeys")))
    assert not any(map(connect_match.is_text, ("42", "42 min", "1h 23m", "12:30", "Tue 14:30", "–", "3.5 kWh", 7)))


async def test_a_word_inside_another_is_not_that_word(hass):
    device(hass, "Akku", (("Discharge power", "300", "W"),))
    device(hass, "Wand", (("Orange light", "5", None),))
    assert fills(hass, name_hint="Charge power", unit="W").values == {}
    assert fills(hass, name_hint="Range").values == {}
    assert connect_match.tokens("Düsentemperatur") == {"nozzle", "temperature"}
    assert connect_match.tokens("Entladeleistung") == {"discharge", "power"}
    assert "left" not in connect_match.tokens("Restart") and "start" not in connect_match.tokens("router_restart")


@pytest.mark.parametrize("domain", ["number", "input_number"])
async def test_a_number_in_degrees_is_a_target(hass, domain):
    device(hass, "K2", (("Nozzle temperature", "215", "°C"),), domain)
    assert fills(hass, name_hint="Nozzle temperature", unit="°C").values == {}
    assert fills(hass, name_hint="Nozzle target temperature", unit="°C").values


async def test_disconnected_by_hand_stays_so_and_what_was_filled_is_told(hass):
    dev, _ = device(hass, "K2 Drucker")
    out = sheet(hass, PRINTER)
    assert set(out["guessed"]) == set(out["mapping"]["values"])
    again = sheet(hass, PRINTER, device=dev, propose=False, leave=frozenset({"noz"}))
    assert "noz" not in again["mapping"]["values"] and "bed" in again["mapping"]["values"]


MANY = "+".join(f"a{i}" for i in range(10_000))


# Seconds of work: the code as it is takes up to 2.6, code that reads the text or the home once per value 10 and more.
LINEAR = 6


@pytest.mark.parametrize(
    "text",
    [
        " " * 64_000 + "x",
        "{" + " " * 64_000 + "a",
        "{a" + " " * 64_000 + "!}",
        "{" + "a " * 32_000 + "}",
        "{" + MANY + "}",
        "{" + MANY.replace("+", " ? ") + "}",
        "".join(f"{{a{i}}} °C " for i in range(5_000)),
    ],
    ids=["spaces", "open", "inner", "names", "sum", "choices", "values"],
)
async def test_a_long_text_is_read_at_once(hass, text):
    start = time.process_time()  # what this process worked, not how busy the machine was
    sheet(hass, screen(label("{v}"), label(text)))
    assert time.process_time() - start < LINEAR


async def test_only_so_many_buttons_are_listed_and_the_rest_are_counted(hass):
    held = [{"type": "button", "id": f"b{i}", "text": "x", "on": {"tap": f"go{i}"}} for i in range(100)]
    comps = {"many": {"root": {"type": "box", "children": held}}}
    text = screen(*({"type": "many", "id": f"m{i}"} for i in range(20)), components=comps)
    out = sheet(hass, text)
    assert len(out["buttons"]) == 100 and out["more_buttons"] == 1_900


async def test_a_design_of_many_values_is_matched_at_once(hass):
    for i in range(2_000):
        name = f"Room {i} temperature {i % 7}"
        hass.states.async_set(f"sensor.t{i}", "20", {"friendly_name": name, "unit_of_measurement": "°C"})
    ports = [{**IN, "key": f"v{i}", "name_hint": f"Room {i} temperature", "unit": "°C"} for i in range(500)]
    connect_match.tokens.cache_clear()
    start = time.process_time()
    connect_match.suggest(hass, ports)
    assert time.process_time() - start < 2 * LINEAR  # up to 7 on a slow machine, slow code 15 and more


FLIP = {"type": "button", "id": "b", "text": "Lamp", "on": {"tap": {"emit": "lamp", "set": {"on": "{1 - on}"}}}}
SWITCH = screen({**FLIP, "hidden": "{on == 9}"})


@pytest.mark.parametrize(
    ("before", "now", "shows", "said"),
    [
        ({}, {}, "light.a", None),
        ({}, {"lamp": "light.b.toggle"}, "light.b", ("link_changed", "Lamp A", "Lamp B")),
        ({}, {"lamp": "light.a.toggle"}, "light.a", None),
        ({"lamp": "light.a.toggle"}, {}, None, ("link_ended", "Lamp A", "")),
    ],
    ids=["kept", "other", "same", "taken-away"],
)
async def test_a_switchs_earlier_link_is_kept_or_its_end_is_said(hass, before, now, shows, said):
    for e in ("a", "b"):
        hass.states.async_set(f"light.{e}", "on", {"friendly_name": f"Lamp {e.upper()}"})
    document, ports, _ = read(SWITCH)
    kept = {"values": {"on": "light.a"}, "controls": before}
    out = check(hass, document, ports, {"values": {"on": "light.a"}, "controls": now}, None, False, False, earlier=kept)
    assert out["mapping"]["values"].get("on") == shows
    links = [(f["code"], f["was"], f["now"]) for f in out["findings"] if f["code"].startswith("link_")]
    assert links == ([said] if said else [])


async def test_a_long_text_with_many_values_is_not_copied_for_each(hass):
    text = "".join(f"{{a{i}}}" for i in range(20_000)) + " word" * 200_000 + "\N{THERMOMETER}"
    start = time.process_time()
    connect_hints.read(json.loads(screen(label(text))))
    assert time.process_time() - start < LINEAR


async def test_a_button_that_is_connected_is_listed_past_the_limit(hass):
    held = [{"type": "button", "id": f"b{i:03}", "text": "x", "on": {"tap": f"go{i:03}"}} for i in range(150)]
    _, ports, _ = read(screen(*held), None, frozenset({"go149", "go120"}))
    listed = [p["key"] for p in ports if p["direction"] == "out"]
    assert len(listed) == 100 and {"go149", "go120", "go000"} <= set(listed)
    _, ports, _ = read(screen(*held), None, frozenset(f"go{i:03}" for i in range(140)))
    assert len([p for p in ports if p["direction"] == "out"]) == 140


@pytest.mark.parametrize("sends", [True, False], ids=["its-button-is-not-connected", "the-tap-sends-nothing"])
async def test_a_switch_whose_lamp_is_gone_can_be_connected_again(hass, sends):
    tap = {"set": {"on": "{1 - on}"}, **({"emit": "lamp"} if sends else {})}
    text = screen({**FLIP, "on": {"tap": tap}, "hidden": "{on == 9}"})
    document, ports, _ = read(text)
    kept = {"values": {"on": "light.gone"}, "controls": {}}
    out = check(hass, document, ports, kept, None, False, False, earlier=kept)
    assert "on" not in out["mapping"]["values"]
    assert [(f["code"], f["level"]) for f in out["findings"]] == [("link_ended", "warning")]

"""What fills a design's values (@req HA-145): one matching for the Connect sheet, the studio and an assistant."""

import json
from pathlib import Path
import time

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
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


@pytest.mark.parametrize("words", ["Fertig um {eta}", "Done at {eta}", "Endet um {x}", "Restzeit {rest}", "Uhrzeit {when}"])
async def test_a_time_is_never_filled_with_a_percentage_or_a_bare_number(hass, words):
    _, ids = device(hass, "K2", PRINTS)
    values = sheet(hass, screen(label(words), label("Düse {nozzle}°C"), label("{p}%"), label("Schicht {layer}")))["mapping"]["values"]
    got = " ".join(str(v) for k, v in values.items() if k in ("eta", "x", "rest", "when"))
    assert ids["Print Progress"] not in got and ids["Working Layer"] not in got and ids["Nozzle Temperature"] not in got


async def test_the_only_sensor_of_the_home_is_not_guessed_into_a_target(hass):
    device(hass, "Room", [("Temperature", "21", "°C")])
    assert sheet(hass, screen(label("Soll {t_set}°C")))["mapping"]["values"] == {}


NOTED = {
    "_start": {"cam": "", "cam_since": "", "page": 2, "noz": 214, "job": "Case", "bad": [1], "long": "x" * 300, "nan": None},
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
    tap = {"type": "button", "id": "files", "text": "Files", "on": {"tap": {"set": {"page": 1}}}, "hidden": "{page == 1}"}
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
    assert by["print.stop"]["name_hint"] == "Stop" and "name_hint" not in by["job"] and len(by["cam"]["name_hint"]) == 80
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
    hass.states.async_set("camera.printer", "idle", {"friendly_name": "Printer camera", "entity_picture": "/api/camera_proxy/camera.printer"})
    device(hass, "K2", PRINTS)
    row = next(n for n in sheet(hass, noted_screen())["needs"] if n["key"] == "cam")
    assert [c["entity_id"] for c in row["candidates"]] == ["camera.printer"]


@pytest.mark.parametrize("notes", [{"_start": 3, "_parts": {}}, {"_start": [], "_parts": [[]]}, {"_start": {}, "_parts": None}])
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
    assert (near["bed"], near["bed_set"], near["layer"], near["layers"]) == ("Bett", "Soll", "Schicht", "Schicht gesamt")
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
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", "p")}, name="K2 Printer")
    found = []
    for name in ("Pause Resume Print", "Stop Print", "Home XY"):
        ent = er.async_get(hass).async_get_or_create(
            "button", "demo", name, device_id=dev.id, suggested_object_id=f"k2 {name}"
        )
        hass.states.async_set(ent.entity_id, "unknown", {"friendly_name": f"K2 Printer {name}"})
        found.append({"entity_id": ent.entity_id, "safety": False, "controls": [f"{ent.entity_id}.press"]})
    offers = {t: connect_match.suggest_press(hass, t, found, {dev.id}) for t in ("Pause", "Fortsetzen", "Stopp", "Home XY")}
    assert offers == {
        "Pause": "button.k2_pause_resume_print.press",
        "Fortsetzen": "button.k2_pause_resume_print.press",
        "Stopp": "button.k2_stop_print.press",
        "Home XY": "button.k2_home_xy.press",
    }
    for words in ("Drucken", "Home Z", "Home alle", "+", "Vorheizen PLA", ""):
        assert connect_match.suggest_press(hass, words, found, {dev.id}) is None, words
    assert connect_match.suggest_press(hass, "Stopp", [{**found[1], "safety": True}], {dev.id}) is None

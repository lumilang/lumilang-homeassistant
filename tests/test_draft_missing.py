"""What a wish needs and Assist may not see: found by Home Assistant, for an administrator only.  @req HA-292"""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity, async_should_expose
from homeassistant.const import EntityCategory
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import draft, draft_missing
from custom_components.lumilang.const import DOMAIN

from .test_draft import answer, asking, home, ws  # noqa: F401


@pytest.fixture
def printer(home):  # noqa: F811
    """A printer whose state is shared with Assist, and whose camera, keys and lock are not."""
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "p")}, name="Workshop printer"
    )

    def add(domain, key, name, shared=False, device_id=device.id, **more):
        made = er.async_get(home).async_get_or_create(
            domain, "test", key, suggested_object_id=f"printer_{key}", device_id=device_id, **more
        )
        if not made.disabled_by:
            home.states.async_set(made.entity_id, "on", {"friendly_name": name})
            async_expose_entity(home, "conversation", made.entity_id, shared)
        return made.entity_id

    add("sensor", "state", "Printer state", shared=True)
    add("camera", "camera", "Printer camera")
    add("button", "up", "Printer up")
    add("button", "reset", "Printer reset", entity_category=EntityCategory.CONFIG)
    add("switch", "power", "Printer power")
    return add


def by_id(found):
    return {m["entity"]: m for m in found["matches"]}


def look(hass, kinds, wish="printer screen", used=("sensor.printer_state",)):
    return draft_missing.find(hass, wish, kinds, set(used))


async def test_the_missing_kinds_of_the_devices_the_design_uses(home, printer):  # noqa: F811
    found = by_id(look(home, ["camera", "button"], "printer screen with its camera and an up key"))
    assert set(found) == {"camera.printer_camera", "button.printer_up", "button.printer_reset"}  # no switch: not asked
    assert found["camera.printer_camera"]["tick"] and found["button.printer_up"]["tick"]
    assert not found["button.printer_reset"]["tick"]  # a device's own setting
    assert found["camera.printer_camera"]["device"] == "Workshop printer"


async def test_the_wish_names_a_device_or_an_entity(home, printer):  # noqa: F811
    assert "camera.printer_camera" in by_id(look(home, ["camera"], "show the workshop printer", used=()))
    assert not look(home, ["camera"], "a screen", used=())["matches"]
    assert by_id(look(home, [], "open the Garage door", used=()))["cover.garage"]["tick"] is False


@pytest.mark.parametrize(
    ("wish", "ticked"),
    [
        ("my printer: camera picture and a button to pause", {"camera.printer_camera", "button.printer_pause"}),
        ("Mein Drucker: Kamerabild und ein Knopf zum Pausieren", {"camera.printer_camera", "button.printer_pause"}),
        ("a printer screen with some buttons", set()),
        ("a printer screen with a button to cancel", set()),  # there to be ticked, by the person
    ],
)
async def test_only_what_the_wish_names_is_ticked(home, printer, wish, ticked):  # noqa: F811
    """A wish for "pause" shared "cancel" too, one press away from the panel and the voice assistant."""
    printer("button", "pause", "Printer pause")
    printer("button", "cancel", "Printer cancel print")
    found = by_id(look(home, ["camera", "button"], wish))
    assert {"camera.printer_camera", "button.printer_pause", "button.printer_cancel"} <= set(found)
    assert {e for e, m in found.items() if m["tick"]} == ticked


@pytest.mark.parametrize(
    "name",
    [
        "Abbrechen",
        "Druck abbrechen",
        "Stop",
        "Delete",
        "Werkseinstellungen",
        "Restart",
        "End print",
        "Terminate",
        "Purge",
        "Discard",
        "Factory",
        "Verwerfen",
        "Leeren",
    ],
)
async def test_what_stops_or_deletes_is_not_ticked_though_the_wish_names_it(home, printer, name):  # noqa: F811
    entity = printer("button", "x", f"Printer {name}")
    found = by_id(look(home, ["button"], f"a button for Printer {name}"))
    assert found[entity]["tick"] is False


async def test_only_what_was_asked_for_is_offered(home, printer):  # noqa: F811
    """A lock has nothing to do with a printer: neither a lock elsewhere, nor one that shares the used device."""
    home.states.async_set("lock.workshop", "locked", {"friendly_name": "Workshop door lock"})
    async_expose_entity(home, "conversation", "lock.workshop", False)
    wish = "the workshop printer with its camera"
    assert set(by_id(look(home, ["camera"], wish))) == {"camera.printer_camera"}
    assert look(home, ["light"], wish)["matches"] == []
    assert set(by_id(look(home, [], "the Workshop door lock"))) == {"lock.workshop"}  # it is named
    printer("lock", "door", "Printer door")
    assert look(home, ["camera"], "a printer screen") == {"matches": [], "absent": []}
    assert by_id(look(home, ["camera"], wish))["camera.printer_camera"]["tick"] is False  # its device is named


async def test_a_person_the_wish_names_is_never_offered(home, printer):  # noqa: F811
    """Exposing them would tell the assistant where they are."""
    for entity, name in {"person.anna": "Anna", "device_tracker.anna_phone": "Anna Phone"}.items():
        home.states.async_set(entity, "home", {"friendly_name": name})
        async_expose_entity(home, "conversation", entity, False)
    wish = "a screen for Anna and Anna Phone with the workshop printer and its camera"
    assert set(by_id(look(home, ["camera", "device"], wish))) == {"camera.printer_camera"}


@pytest.fixture
def phone(home):  # noqa: F811
    """Anna's phone, with none of its entities shared but its battery."""
    entry = MockConfigEntry(domain="mobile_app")
    entry.add_to_hass(home)
    made = dr.async_get(home).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mobile_app", "a")}, name="Anna Phone"
    )

    def add(domain, key, name, platform="test", shared=False, unique=None, attrs=None, **more):
        unique = unique or f"a1b2c3d4e5f6a7b8_{key}"
        got = er.async_get(home).async_get_or_create(
            domain, platform, unique, suggested_object_id=f"phone_{key}", device_id=made.id, **more
        )
        if not got.disabled_by:
            home.states.async_set(got.entity_id, "on", {"friendly_name": name, **(attrs or {})})
            async_expose_entity(home, "conversation", got.entity_id, shared)
        return got.entity_id

    add("sensor", "battery", "Anna Phone battery", shared=True)
    return add


OFF = er.RegistryEntryDisabler.USER
HIDDEN = er.RegistryEntryHider.USER


def offered(hass):
    """What a list offers for a wish that names the phone, and for a design that uses its battery."""
    both = [("a screen for Anna Phone", ()), ("a battery screen", ("sensor.phone_battery",))]
    return {e for wish, used in both for e in by_id(look(hass, ["sensor", "camera"], wish, used))}


@pytest.mark.parametrize(
    "tracker",
    [
        {"attrs": {"source_type": "gps"}},
        {"attrs": {"source_type": "gps"}, "hidden_by": HIDDEN},
        {"attrs": {"source_type": "bluetooth_le"}},
        {"attrs": {}},  # away: Home Assistant leaves its attributes out
        {"disabled_by": OFF},
        {"disabled_by": OFF, "unique": 4711},  # an integration that registers a number
    ],
    ids=["gps", "hidden", "bluetooth", "unavailable", "disabled", "number"],
)
async def test_nothing_of_a_device_that_reports_its_place_is_offered(home, phone, tracker):  # noqa: F811
    phone("sensor", "town", "Anna Phone Town")
    phone("sensor", "steps", "Anna Phone Steps", hidden_by=HIDDEN)
    assert offered(home) == {"sensor.phone_town", "sensor.phone_steps"}  # nothing says yet that it is a phone
    phone("device_tracker", "place", "Anna Phone", **tracker)
    assert offered(home) == set()
    assert not look(home, [], "Anna Phone Town", used=())["matches"]  # nor by its own name


async def test_nothing_of_the_companion_app_is_offered_without_a_tracker(home, phone):  # noqa: F811
    phone("sensor", "town", "Anna Phone Town", platform="mobile_app")
    assert offered(home) == set()


async def test_a_router_says_only_that_a_device_is_there(home, phone):  # noqa: F811
    """A printer in the router's list is no phone, unless the tracker is a person's."""
    phone("sensor", "town", "Anna Phone Town")
    tracker = phone("device_tracker", "lan", "Anna Phone", unique="aa:bb:cc:dd:ee:ff", attrs={"source_type": "router"})
    phone("device_tracker", "old", "Anna Phone", unique="aa:bb:cc:dd:ee:00", disabled_by=OFF)
    assert offered(home) == {"sensor.phone_town"}
    home.states.async_set("person.anna", "home", {"friendly_name": "Anna", "device_trackers": [tracker]})
    assert offered(home) == set()


async def test_nothing_of_a_phone_is_offered_for_its_room(home, phone):  # noqa: F811
    town = phone("sensor", "town", "Anna Phone Town")
    room = ar.async_get(home).async_create("Study")
    er.async_get(home).async_update_entity(town, area_id=room.id)
    assert set(by_id(look(home, ["sensor"], "a sensor in the Study", used=()))) == {town}
    phone("device_tracker", "place", "Anna Phone", disabled_by=OFF)
    assert look(home, ["sensor"], "a sensor in the Study", used=()) == {"matches": [], "absent": []}


@pytest.mark.parametrize("sense", ["motion", "occupancy", "presence", "moving"])
async def test_what_senses_somebody_is_not_ticked(home, printer, sense):  # noqa: F811
    entity = printer("binary_sensor", "seen", "Printer seen")
    home.states.async_set(entity, "off", {"friendly_name": "Printer seen", "device_class": sense})
    assert by_id(look(home, ["sensor"]))[entity]["tick"] is False


async def test_an_address_or_a_wifi_name_is_never_offered(home, phone):  # noqa: F811
    phone("sensor", "geocoded_location", "Anna Phone Geocoded Location")
    phone("sensor", "wi_fi_connection", "Anna Phone Wi-Fi Connection")
    phone("sensor", "bssid", "Anna Phone BSSID")
    phone("sensor", "renamed", "Anna Phone Where", attrs={"Locality": "Exampletown"})
    got = look(home, ["sensor"], "a screen for Anna Phone", used=())
    assert got == {"matches": [], "absent": []}  # and it is not said that the phone has no sensor


async def test_a_word_for_a_kind_is_no_name(home, printer):  # noqa: F811
    home.states.async_set("camera.hall", "idle", {"friendly_name": "Camera"})
    async_expose_entity(home, "conversation", "camera.hall", False)
    assert "camera.hall" not in by_id(look(home, ["camera"], "the workshop printer with Camera"))
    assert draft_missing.named("3D-Drucker", "Ein Bildschirm für den 3D-Drucker")
    assert not draft_missing.named("Garage", "ein Garagenlicht")


async def test_the_missing_kind_in_the_room_the_wish_names(home, printer):  # noqa: F811
    room = ar.async_get(home).async_create("Garage")
    for entity in (
        printer("camera", "corner", "Corner view", device_id=None),
        printer("light", "bench", "Bench lamp", device_id=None),
        printer("lock", "gate", "Gate", device_id=None),
    ):
        er.async_get(home).async_update_entity(entity, area_id=room.id)
    # Not the light, which was not missing, nor the opener that is called like the room.
    assert set(by_id(look(home, ["camera"], "a camera in the Garage", used=()))) == {"camera.printer_corner"}
    assert look(home, ["button"], "keys in the Garage", used=())["absent"][0]["device"] is None


async def test_what_is_not_shared_is_no_way_to_its_device(home, printer):  # noqa: F811
    assert look(home, ["button"], used=("camera.printer_camera",)) == {"matches": [], "absent": []}


async def test_nothing_that_guards_the_home_is_ticked(home, printer):  # noqa: F811
    printer("lock", "door", "Printer door")
    found = by_id(look(home, ["camera", "button"], "the Printer door"))
    assert found["lock.printer_door"]["guards"] and not any(m["tick"] for m in found.values())
    for entity, kind in {
        "alarm_control_panel.home": None,
        "siren.roof": None,
        "valve.main": None,
        "binary_sensor.smoke": "smoke",
    }.items():
        home.states.async_set(entity, "off", {"friendly_name": f"The {entity}", "device_class": kind})
        async_expose_entity(home, "conversation", entity, False)
        assert by_id(look(home, [], f"the {entity}", used=()))[entity]["tick"] is False


async def test_a_device_that_has_no_such_entity_is_said(home, printer):  # noqa: F811
    assert look(home, ["light"]) == {
        "matches": [],
        "absent": [{"kind": "light", "device": "Workshop printer", "disabled": False}],
    }
    printer("light", "lamp", "Printer lamp", disabled_by=er.RegistryEntryDisabler.USER)
    assert look(home, ["light"])["absent"][0]["disabled"] is True


def goes(hass, wish, used=(), everything=False):
    return {row["entity"] for row in draft_missing.along(hass, wish, used, everything)[0]}


async def test_what_the_wish_names_goes_along_without_a_value(home, printer):  # noqa: F811
    """@req HA-294"""
    room = ar.async_get(home).async_create("Workshop")
    dr.async_get(home).async_update_device(
        er.async_get(home).async_get("camera.printer_camera").device_id, area_id=room.id
    )
    home.states.async_set(
        "sensor.nozzle", "214", {"friendly_name": "Nozzle heat", "unit_of_measurement": "°C", "x": "s3cret"}
    )
    async_expose_entity(home, "conversation", "sensor.nozzle", False)
    rows, more = draft_missing.along(home, "the Workshop printer with camera and nozzle heat")
    by = {r["entity"]: r for r in rows}
    # Not the shared state, which goes as before, nor the device's own setting.
    assert set(by) == {"camera.printer_camera", "button.printer_up", "switch.printer_power", "sensor.nozzle"}
    assert by["camera.printer_camera"] == {
        "entity": "camera.printer_camera",
        "name": "Printer camera",
        "room": "Workshop",
    }
    assert by["sensor.nozzle"] == {"entity": "sensor.nozzle", "name": "Nozzle heat", "unit": "°C"} and more == 0
    assert goes(home, "a nice screen") == set()  # nothing is named


async def test_what_guards_the_home_goes_along_only_by_its_own_name(home, printer):  # noqa: F811
    """@req HA-294"""
    printer("binary_sensor", "seen", "Printer seen")
    home.states.async_set(
        "binary_sensor.printer_seen", "off", {"friendly_name": "Printer seen", "device_class": "motion"}
    )
    assert "binary_sensor.printer_seen" not in goes(home, "the Workshop printer")
    printer("lock", "door", "Printer door")
    assert goes(home, "the Workshop printer") == set()  # the device has a lock now
    assert goes(home, "the Printer door") == {"lock.printer_door"}


async def test_what_tells_where_somebody_is_goes_along_only_by_its_own_name(home, phone):  # noqa: F811
    """@req HA-294"""
    phone("sensor", "town", "Anna Phone Town")
    assert goes(home, "a screen for the Anna Phone") == {"sensor.phone_town"}  # nothing says yet that it is a phone
    phone("device_tracker", "place", "Anna Phone Place", disabled_by=OFF)
    phone("camera", "eye", "Anna Phone Eye", platform="mobile_app")
    room = ar.async_get(home).async_create("Study")
    er.async_get(home).async_update_entity("camera.phone_eye", area_id=room.id)
    assert goes(home, "a screen for the Anna Phone") == set()
    assert goes(home, "a camera in the Study") == set()
    assert goes(home, "the Anna Phone Town") == {"sensor.phone_town"}
    home.states.async_set("person.anna", "home", {"friendly_name": "Anna Example"})
    async_expose_entity(home, "conversation", "person.anna", False)
    assert goes(home, "a screen for Anna") == set()
    assert goes(home, "where is Anna Example") == {"person.anna"}


async def test_a_kind_goes_along_the_room_the_wish_names_first(home, printer):  # noqa: F811
    """@req HA-294"""
    room = ar.async_get(home).async_create("Flur")
    for entity in (
        printer("light", "bench", "Bench lamp", device_id=None),
        printer("switch", "fan", "Fan", device_id=None),
        printer("lock", "gate", "Gate", device_id=None),
    ):
        er.async_get(home).async_update_entity(entity, area_id=room.id)
    assert goes(home, "Das Licht im Flur") == {"light.printer_bench"}
    assert goes(home, "Das Licht") == {"light.printer_bench"}  # the kind alone: the home's lights
    assert goes(home, "Der Flur") == set()


async def test_the_devices_on_the_screen_go_along_with_every_wish(home, printer):  # noqa: F811
    """The camera of the printer whose sensors are on the screen.  @req HA-294"""
    used = ["sensor.printer_state"]
    assert goes(home, "a nicer look", used) == {"camera.printer_camera", "button.printer_up", "switch.printer_power"}
    rows, _more = draft_missing.along(home, "I also want a card for the camera", used)
    assert rows[0]["entity"] == "camera.printer_camera"  # the kind the wish names comes first
    assert all("state" not in row for row in rows)
    printer("lock", "door", "Printer door")
    assert goes(home, "a nicer look", used) == set()


async def test_the_page_is_told_which_device_the_wish_can_mean(home, printer):  # noqa: F811
    """@req HA-294"""
    wish, used = "I also want a card for the camera", ["sensor.printer_state"]
    printer("camera", "yard", "Yard", device_id=None)
    assert draft_missing.fits(home, wish, used) == {"camera": ["camera.printer_camera"]}  # the nearest
    assert set(draft_missing.fits(home, wish)["camera"]) >= {"camera.printer_camera", "camera.printer_yard"}
    assert draft_missing.fits(home, wish + " Yard", used) == {"camera": ["camera.printer_yard"]}  # named itself
    assert draft_missing.fits(home, "a nicer look", used) == {}
    for state in home.states.async_all("camera"):
        home.states.async_remove(state.entity_id)
    assert draft_missing.fits(home, wish, used) == {"camera": []}  # asked for, and none there


async def test_the_whole_list_only_where_the_person_turned_it_on(home, printer, ws, hass_read_only_access_token):  # noqa: F811
    """@req HA-294"""
    printer("sensor", "attic", "Attic heat", device_id=None)
    printer("lock", "gate", "Gate", device_id=None)
    asked = {"type": f"{DOMAIN}/draft/devices", "wish": "a nice screen"}
    turn = {"type": f"{DOMAIN}/settings/set", "ai_everything": True}
    reader = await ws(access_token=hass_read_only_access_token)
    await reader.send_json_auto_id(turn)
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"
    client = await ws()
    await client.send_json_auto_id(asked)
    got = (await client.receive_json())["result"]
    assert got["everything"] is False and "printer_attic" not in str(got)
    await client.send_json_auto_id(turn)
    assert (await client.receive_json())["result"]["ai_everything"] is True
    await client.send_json_auto_id(asked)
    got = (await client.receive_json())["result"]
    row = next(d for d in got["devices"] if d["entity"] == "sensor.printer_attic")
    assert got["everything"] is True and "state" not in row
    assert "lock.printer_gate" not in str(got)


async def test_a_home_of_hundreds_sends_at_most_thirty_and_says_the_rest(home, printer):  # noqa: F811
    """@req HA-294"""
    for n in range(400):
        printer("sensor", f"n{n}", f"Layer {n}")
        printer("sensor", f"o{n}", f"Other {n}", device_id=None)
    rows, more = draft_missing.along(home, "the Workshop printer and Other 399")
    assert len(rows) == draft_missing.ALONG and more == 400 + 3 + 1 - draft_missing.ALONG
    assert rows[0]["entity"] == "sensor.printer_o399"  # what is named itself comes first


async def test_only_an_administrator_is_told_and_nothing_is_exposed(home, printer, ws, hass_read_only_access_token):  # noqa: F811
    """@req HA-294"""
    asked = {"type": f"{DOMAIN}/draft/devices", "wish": "the Workshop printer"}
    client = await ws(access_token=hass_read_only_access_token)
    await client.send_json_auto_id(asked)
    got = await client.receive_json()
    assert got["error"]["code"] == "unauthorized" and "printer_camera" not in str(got)
    client = await ws()
    await client.send_json_auto_id(asked)
    devices = (await client.receive_json())["result"]["devices"]
    assert "camera.printer_camera" in {d["entity"] for d in devices}
    assert not async_should_expose(home, "conversation", "camera.printer_camera")
    await client.send_json_auto_id({"type": f"{DOMAIN}/draft/devices", "wish": "another screen"})
    assert "printer_camera" not in str(await client.receive_json())  # for that one request only


async def test_only_an_administrator_exposes(home, printer, ws, hass_read_only_access_token):  # noqa: F811
    client = await ws(access_token=hass_read_only_access_token)
    share = {
        "type": "homeassistant/expose_entity",
        "assistants": ["conversation"],
        "entity_ids": ["camera.printer_camera"],
        "should_expose": True,
    }
    await client.send_json_auto_id(share)
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert not async_should_expose(home, "conversation", "camera.printer_camera")


async def test_a_drawn_screen_says_what_it_lacks_and_the_ai_is_not_told(home, printer, asking):  # noqa: F811
    from .test_draft import Ai

    inputs = {"level": {"entity": "light.sofa", "attribute": "brightness_pct"}, "p": {"entity": "sensor.printer_state"}}
    ai = Ai(answer(inputs, missing=["camera", "nonsense"]))
    made = (await asking(ai, "the printer with its camera"))[-1]["made"]
    assert made["missing"]["kinds"] == ["camera"] and set(by_id(made["missing"])) == {"camera.printer_camera"}
    assert "Printer camera" in made["unshared"]
    assert draft_missing.RULE in ai.asked[0] and "printer_camera" not in ai.asked[0]
    kept = home.data[draft.DRAFTS]._drafts[made["screen"]]["steps"][-1]["answer"]
    assert "missing" not in kept


async def test_an_ai_that_refuses_is_not_quoted(home, asking):  # noqa: F811
    from .test_draft import Ai

    with pytest.raises(draft.Failed) as failed:
        await asking(Ai({"cannot": "Sadly no"}), "open the Garage door")
    assert failed.value.key == "ai_cannot" and "Sadly" not in str(failed.value.placeholders)
    assert set(by_id(failed.value.placeholders["missing"])) == {"cover.garage"}

"""What a wish needs and Assist may not see: found by Home Assistant, for an administrator only.  @req HA-292"""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity, async_should_expose
from homeassistant.const import EntityCategory
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import draft, draft_missing
from custom_components.lumilang.const import DOMAIN

from .test_draft import Ai, answer, asking, home, ws  # noqa: F401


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


def goes(hass, wish):
    return {row["entity"] for row in draft_missing.along(hass, wish)[0]}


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
PHONE = "a screen for the Anna Phone"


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
async def test_nothing_of_a_device_that_reports_its_place_goes_with_its_name(home, phone, tracker):  # noqa: F811
    phone("sensor", "town", "Anna Phone Town")
    assert goes(home, PHONE) == {"sensor.phone_town"}  # nothing says yet that it is a phone
    phone("device_tracker", "place", "Anna Phone Place", **tracker)
    assert goes(home, PHONE) == set()
    assert goes(home, "the Anna Phone Town") == {"sensor.phone_town"}  # named itself


async def test_nothing_of_the_companion_app_goes_without_a_tracker(home, phone):  # noqa: F811
    phone("sensor", "town", "Anna Phone Town", platform="mobile_app")
    assert goes(home, PHONE) == set()


async def test_a_router_says_only_that_a_device_is_there(home, phone):  # noqa: F811
    """A printer in the router's list is no phone, unless the tracker is a person's."""
    phone("sensor", "town", "Anna Phone Town")
    lan = {"unique": "aa:bb:cc:dd:ee:ff", "attrs": {"source_type": "router"}}
    tracker = phone("device_tracker", "lan", "Anna Phone Lan", **lan)
    phone("device_tracker", "old", "Anna Phone Old", unique="aa:bb:cc:dd:ee:00", disabled_by=OFF)
    assert goes(home, PHONE) == {"sensor.phone_town"}
    home.states.async_set("person.anna", "home", {"friendly_name": "Somebody", "device_trackers": [tracker]})
    assert goes(home, PHONE) == set()


async def test_an_address_or_a_wifi_name_goes_only_by_its_own(home, phone):  # noqa: F811
    phone("sensor", "geocoded_location", "Anna Phone Geocoded Location")
    phone("sensor", "wi_fi_connection", "Anna Phone Wi-Fi Connection")
    phone("sensor", "bssid", "Anna Phone BSSID")
    phone("sensor", "renamed", "Anna Phone Where", attrs={"Locality": "Exampletown"})
    assert goes(home, PHONE) == set()


@pytest.mark.parametrize("sense", ["motion", "occupancy", "presence", "moving"])
async def test_what_senses_somebody_goes_only_by_its_own_name(home, printer, sense):  # noqa: F811
    entity = printer("binary_sensor", "seen", "Printer seen")
    home.states.async_set(entity, "off", {"friendly_name": "Printer seen", "device_class": sense})
    assert entity not in goes(home, "the Workshop printer") and entity in goes(home, "whether Printer seen")


async def test_a_word_for_a_kind_is_no_name(home, printer):  # noqa: F811
    home.states.async_set("camera.hall", "idle", {"friendly_name": "Camera"})
    async_expose_entity(home, "conversation", "camera.hall", False)
    assert "camera.hall" not in goes(home, "the workshop printer with Camera")
    assert draft_missing.named("3D-Drucker", "Ein Bildschirm für den 3D-Drucker")
    assert not draft_missing.named("Garage", "ein Garagenlicht")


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
    assert by["sensor.nozzle"] == {"entity": "sensor.nozzle", "name": "Nozzle heat"} and more == 0
    assert goes(home, "a nice screen with a camera") == set()  # nothing is named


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


async def test_a_kind_goes_along_only_in_the_room_the_wish_names(home, printer):  # noqa: F811
    """@req HA-294"""
    room = ar.async_get(home).async_create("Flur")
    for entity in (
        printer("light", "bench", "Bench lamp", device_id=None),
        printer("switch", "fan", "Fan", device_id=None),
        printer("lock", "gate", "Gate", device_id=None),
    ):
        er.async_get(home).async_update_entity(entity, area_id=room.id)
    assert goes(home, "Das Licht im Flur") == {"light.printer_bench"}
    assert goes(home, "Das Licht") == goes(home, "Der Flur") == set()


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


async def test_a_drawing_uses_what_the_wish_names_and_the_ai_reads_no_value(home, printer, asking, ws):  # noqa: F811
    """@req HA-294"""
    entity = printer("sensor", "nozzle", "Printer nozzle")
    values = {
        "friendly_name": "Printer nozzle",
        "unit_of_measurement": "°C",
        "options": ["cold", "hot"],
        "job": "s3cret",
    }
    home.states.async_set(entity, "214.7", values)
    inputs = {"level": {"entity": "light.sofa", "attribute": "brightness_pct"}, "p": {"entity": entity}}
    ai = Ai(answer(inputs, missing=["camera", "nonsense"]))
    made = (await asking(ai, "the Workshop printer"))[-1]["made"]
    assert made["missing"] == ["camera"] and entity in {u["entity"] for u in made["uses"]}
    text = ai.asked[0]
    assert entity in text and '"hot"' in text and "°C" in text and '"job": "not told"' in text
    assert "214.7" not in text and "s3cret" not in text
    assert not async_should_expose(home, "conversation", entity)
    # The next wish does not name it: it stays in the drawing, and the AI reads another name for it.
    ai = Ai(answer(inputs | {"p": {"entity": "sensor.own_device_1"}}))
    made = (await asking(ai, "make it bigger", draft=made["screen"]))[-1]["made"]
    assert (
        entity in {u["entity"] for u in made["uses"]}
        and entity not in ai.asked[0]
        and "Printer nozzle" not in ai.asked[0]
    )


async def test_a_drawing_uses_nothing_the_wish_does_not_name(home, printer, asking):  # noqa: F811
    inputs = {
        "level": {"entity": "light.sofa", "attribute": "brightness_pct"},
        "p": {"entity": "sensor.printer_nozzle"},
    }
    printer("sensor", "nozzle", "Printer nozzle")
    with pytest.raises(draft.Failed):
        await asking(Ai(answer(inputs), answer(inputs)), "a printer screen")


async def test_a_drawing_says_what_it_can_open(home, asking):  # noqa: F811
    """@req HA-294"""
    keys = {"go": {"entity": "cover.garage", "do": "open"}, "stop": {"entity": "cover.garage", "do": "stop"}}
    assert draft.opens(home, {"controls": keys}) == [{"entity": "cover.garage", "name": "Garage door"}]
    assert draft.opens(home, {"controls": {"stop": keys["stop"]}}) == []


async def test_an_ai_that_refuses_is_not_quoted(home, asking):  # noqa: F811
    """@req HA-292"""
    with pytest.raises(draft.Failed) as failed:
        await asking(Ai({"cannot": "Sadly no"}), "open the Garage door")
    assert failed.value.key == "ai_cannot" and "Sadly" not in str(failed.value.placeholders)

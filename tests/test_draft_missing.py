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
    found = by_id(look(home, ["camera", "button"]))
    assert set(found) == {"camera.printer_camera", "button.printer_up", "button.printer_reset"}  # no switch: not asked
    assert found["camera.printer_camera"]["tick"] and found["button.printer_up"]["tick"]
    assert not found["button.printer_reset"]["tick"]  # a device's own setting
    assert found["camera.printer_camera"]["device"] == "Workshop printer"


async def test_the_wish_names_a_device_or_an_entity(home, printer):  # noqa: F811
    assert "camera.printer_camera" in by_id(look(home, ["camera"], "show the workshop printer", used=()))
    assert not look(home, ["camera"], "a screen", used=())["matches"]
    assert by_id(look(home, [], "open the Garage door", used=()))["cover.garage"]["tick"] is False


async def test_only_what_was_asked_for_is_offered(home, printer):  # noqa: F811
    """A lock has nothing to do with a printer: neither a lock elsewhere, nor one that shares the used device."""
    home.states.async_set("lock.workshop", "locked", {"friendly_name": "Workshop door lock"})
    async_expose_entity(home, "conversation", "lock.workshop", False)
    wish = "the workshop printer with its camera"
    assert set(by_id(look(home, ["camera"], wish))) == {"camera.printer_camera"}
    assert look(home, ["light"], wish)["matches"] == []
    assert set(by_id(look(home, [], "the Workshop door lock"))) == {"lock.workshop"}  # it is named
    printer("lock", "door", "Printer door")
    shared = by_id(look(home, ["camera"], "a printer screen"))  # of the used device, which a lock is part of
    assert set(shared) == {"camera.printer_camera"} and shared["camera.printer_camera"]["tick"] is False
    assert by_id(look(home, ["camera"], wish))["camera.printer_camera"]["tick"] is False  # its device is named


async def test_what_tells_where_somebody_is_is_listed_and_never_ticked(home, printer):  # noqa: F811
    for entity, name, more in (
        ("person.anna", "Anna", {}),
        ("device_tracker.anna_phone", "Anna Phone", {"source_type": "gps"}),
        ("binary_sensor.study", "Study presence", {"device_class": "occupancy"}),
    ):
        home.states.async_set(entity, "home", {"friendly_name": name, **more})
        async_expose_entity(home, "conversation", entity, False)
    wish = "Anna, Anna Phone and Study presence with the workshop printer and its camera"
    found = by_id(look(home, ["camera", "device"], wish))
    delicate = {"person.anna", "device_tracker.anna_phone", "binary_sensor.study"}
    assert set(found) == delicate | {"camera.printer_camera"}
    assert all(found[e]["where"] and not found[e]["tick"] for e in delicate)
    assert found["camera.printer_camera"]["tick"]
    printer("device_tracker", "gps", "Printer place")  # a device that knows its place reports it in its sensors too
    home.states.async_set("device_tracker.printer_gps", "home", {"source_type": "gps"})
    printer("sensor", "address", "Printer address")
    assert by_id(look(home, ["sensor"]))["sensor.printer_address"]["tick"] is False


async def test_a_search_finds_any_device_and_says_what_it_left(home, printer, monkeypatch):  # noqa: F811
    printer("lock", "door", "Printer door")
    home.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    async_expose_entity(home, "conversation", "person.anna", False)
    found = by_id(draft_missing.search(home, "WORKSHOP door"))  # by the device's name and its own
    assert set(found) == {"lock.printer_door"} and found["lock.printer_door"]["tick"] is False
    assert by_id(draft_missing.search(home, "ann"))["person.anna"]["where"] is True
    every = draft_missing.search(home, "workshop")
    assert "sensor.printer_state" not in by_id(every)  # exposed already
    assert "button.printer_reset" in by_id(every) and every["more"] == 0
    monkeypatch.setattr(draft_missing, "FOUND_MOST", 2)
    some = draft_missing.search(home, "workshop")
    assert len(some["matches"]) == 2 and some["more"] == len(every["matches"]) - 2
    assert draft_missing.search(home, "  ") == {"matches": [], "more": 0}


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


async def test_only_an_administrator_gets_the_list_or_exposes(home, printer, ws, hass_read_only_access_token):  # noqa: F811
    asked = {
        "type": f"{DOMAIN}/draft/missing",
        "wish": "printer",
        "kinds": ["camera"],
        "used": ["sensor.printer_state"],
    }
    client = await ws(access_token=hass_read_only_access_token)
    share = {
        "type": "homeassistant/expose_entity",
        "assistants": ["conversation"],
        "entity_ids": ["camera.printer_camera"],
        "should_expose": True,
    }
    looked = {"type": f"{DOMAIN}/draft/missing", "wish": "", "search": "printer"}
    for msg in (asked, looked, share):
        await client.send_json_auto_id(msg)
        got = await client.receive_json()
        assert got["error"]["code"] == "unauthorized" and "printer_camera" not in str(got)
    assert not async_should_expose(home, "conversation", "camera.printer_camera")
    client = await ws()
    await client.send_json_auto_id(asked)
    assert by_id((await client.receive_json())["result"])["camera.printer_camera"]["tick"]
    await client.send_json_auto_id(looked)
    assert "camera.printer_camera" in by_id((await client.receive_json())["result"])
    assert not async_should_expose(home, "conversation", "camera.printer_camera")  # to list is not to expose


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

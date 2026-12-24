"""HA-62: the WebSocket link is optional. Whatever is wrong with the broker's modules, the integration still loads,
registers no route, raises one repair naming the cause and says ws=off; a healthy copy says ws=on and raises nothing."""

from __future__ import annotations

from importlib.abc import SourceLoader
import importlib.util
from pathlib import Path
import sys

from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import checks, wslink
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink import PATH

BROKEN = "custom_components.lumilang.mqtt_codec"
FEATURE = ("custom_components.lumilang.mqtt_codec", "custom_components.lumilang.wslink_broker")


class _Broken(SourceLoader):
    def __init__(self, name: str, edit) -> None:
        self.name, self.edit = name, edit
        self.path = str(Path(__file__).parents[1].joinpath(*name.split(".")).with_suffix(".py"))

    def get_filename(self, _name):
        return self.path

    def get_data(self, path):
        return self.edit(Path(path).read_text()).encode()


class _Finder:
    def __init__(self, edit) -> None:
        self.edit = edit

    def find_spec(self, name, path=None, target=None):
        return importlib.util.spec_from_loader(name, _Broken(name, self.edit)) if name == BROKEN else None


@pytest.fixture
def vendored(monkeypatch):
    """Import the broker anew, as a Home Assistant start would, with an edit to one module of its closure."""

    def install(edit=None):
        for name in [m for m in sys.modules if m.startswith(FEATURE)]:
            monkeypatch.delitem(sys.modules, name)
            parent, _, child = name.rpartition(".")
            monkeypatch.delattr(sys.modules[parent], child, raising=False)  # `from . import x` reads the attribute
        if edit:
            monkeypatch.setattr(sys, "meta_path", [_Finder(edit), *sys.meta_path])

    yield install
    for name in [m for m in sys.modules if m.startswith(FEATURE)]:
        monkeypatch.delitem(sys.modules, name)  # the next test imports the healthy copy again


CASES = {
    "a dependency the copy needs is missing": (
        lambda s: "import _not_installed_anywhere\n" + s,
        "_not_installed_anywhere",
    ),
    "a syntax error, as on an older Python": (lambda s: s + "\nmatch = = 1\n", "SyntaxError"),
    "a module that raises": (lambda s: "raise RuntimeError('boom')\n", "boom"),
}


async def test_a_healthy_copy_is_on_and_raises_nothing(hass, vendored, hass_client_no_auth):
    vendored()
    assert await async_setup_component(hass, DOMAIN, {})
    assert wslink.status(hass)["ws"] == "on"
    assert ir.async_get(hass).async_get_issue(DOMAIN, wslink.WS_UNAVAILABLE) is None
    assert (await (await hass_client_no_auth()).get(PATH)).status == 400  # the route is there and wants an upgrade


@pytest.mark.parametrize(("edit", "named"), CASES.values(), ids=CASES.keys())
async def test_any_failure_is_off_with_its_reason_and_the_rest_still_loads(
    hass, vendored, hass_client_no_auth, edit, named
):
    vendored(edit)
    assert await async_setup_component(hass, DOMAIN, {})
    status = wslink.status(hass)
    assert status["ws"] == "off" and named in status["reason"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, wslink.WS_UNAVAILABLE)
    assert issue and named in issue.translation_placeholders["reason"]
    assert (await (await hass_client_no_auth()).get(PATH)).status == 404
    assert hass.services.has_service(DOMAIN, "show")
    assert (await checks.async_run(hass))["wslink"] == status


async def test_a_route_that_cannot_be_registered_leaves_no_broker_running(hass, vendored, monkeypatch):
    vendored()
    assert await async_setup_component(hass, "http", {})

    register = hass.http.register_view

    def refuse(view):
        if getattr(view, "url", None) == PATH:
            raise RuntimeError("router is frozen")
        register(view)

    monkeypatch.setattr(hass.http, "register_view", refuse)
    assert await async_setup_component(hass, DOMAIN, {})  # a broker left running fails the test as a lingering task
    assert wslink.status(hass)["ws"] == "off" and "frozen" in wslink.status(hass)["reason"]

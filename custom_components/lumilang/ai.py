"""An LLM API: any Assist conversation agent (the user's own provider and key) designs panel screens.

guide/render go to the LumiLang MCP server in the integration-wide settings, else render checks locally (parse_document
for a document, the spec compiler for a spec) and draws nothing. The MCP client is one POST: the server is stateless
Streamable HTTP, and the `mcp` package would pin pydantic against HA core's. A render's PNG is served here at a link
that is its own credential (as camera_feed's), since a tool answers the model in JSON and the chat shows markdown.
"""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
from dataclasses import dataclass, field
from http import HTTPStatus
import json
import re
import secrets
from time import monotonic
from typing import Any

import aiohttp
from aiohttp import web
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    llm,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.json import JsonObjectType
import voluptuous as vol

from . import assistant_document, energy, energy_day, pictures
from .bindings import (
    async_forecast_values,
    async_history_values,
    async_source_values,
    async_values,
    parse_bindings,
)
from .const import CONF_LUMILANG_MCP, DOMAIN, RENDER_PATH
from .display import BOARDS
from .lumilang import LumiLangError, count_nodes, emit_verbs, parse_document, state_keys
from .panel import DisplayPanel
from .spec import PAGE_VERBS, SPEC_SCHEMA, SpecError, entity_ids, expand
from .tiles import states_as_while
from .write_out import async_write_out

API_NAME = "LumiLang"
NOT_EXPOSED = "not exposed to Assist"
KEPT_BACK = "Addresses of the house's pictures are left out here, so applying this screen again would lose them."
MCP_TIMEOUT = 30
# lumilang-mcp's board ids are these sizes; other glass is checked without a board.
MCP_BOARDS = frozenset(f"{d.w}x{d.h}" for d in BOARDS.values() if d.touch)
ACTION = re.compile(r"^([a-z0-9_]+)\.[a-z0-9_]+$")
# Any other template could read an entity that is not exposed.
VALUE_TEMPLATE = re.compile(r"^\{\{\s*value(\s*\|\s*\w+(\([\d.,\s]*\))?)*\s*\}\}$")
RENDERS_KEPT = 32  # a render measured 3-14 kB
RENDER_SECONDS = 3600
DIAGNOSTICS_SHOWN = 20
# What a free design needs of lumilang-mcp's guide, at most the 8 topics one call takes (about 10k tokens).
GUIDE_TOPICS = (
    "syntax-nodes",
    "syntax-values",
    "syntax-actions",
    "syntax-layout",
    "paint",
    "design",
    "common-mistakes",
    "ex-card",
)
# Told with its value: without the step an assistant drew three speeds for a fan that has four.
TOLD = ("device_class", "unit_of_measurement", "percentage_step")
# Attributes that name or decorate an entity; every other one is something a document may bind.
PLAIN_ATTRIBUTES = frozenset(
    {"friendly_name", "icon", "entity_picture", "supported_features", "attribution", "device_class"}
    | {"unit_of_measurement", "state_class", "restored", "editable", "id"}
)

PROMPT = """You design screens for LumiLang panels (small touch displays in this home) and put them on a panel.
Steps: list_panels (each panel's glass: pixels, shape, room), list_entities (only these may appear), design,
render_document, then apply_screen. To change what a panel shows, get_screen first and change that.
A screen is one of two things:
1. A `spec` (prefer it: the panel's own tiles, touch-sized, styled, live): {"title": "Kitchen", "tiles": [...]},
or "pages": [{"title", "layout", "tiles"}]. A tile is an entity id or {"entity", "size": "1x1|2x1|2x2", "name",
"icon", "tile"}; `tile` picks the kind (light, toggle, button, sensor, climate, media, weather, cover, fan, lock, ...)
and three need no entity: "clock" (the time), "energy" (2x2 or 3x3: solar, grid, battery and home power flow from
HA's Energy settings) and "energy_today". "layout": grid (default), focus (one tile fills the glass: a thermostat),
hero, split, list, sections, scroll, carousel, bedside (a big clock over a few keys). "header": status (the time,
default), title or none. "look": standard, material or glass. A lone tile wants "layout": "focus". A render shows a
spec's first page and says how many `pages` it fills: if what was asked for one screen spills over, change sizes or
layout (bigger buttons: 2x1 tiles, or "layout": "list").
A cover's or a fan's tile switches at a tap and has a slider; no tile has buttons for open, stop and close, a set
position or each speed. Asked for such buttons, write a document, and name only controls the screen has.
2. A LumiLang `document` for a free design (dials, scenes, a layout no tile has): call `guide` once first.
{"lumilang": 1, "id": "kitchen", "root": {...}}. "{key}" reads state key `key`; `bindings` map keys to an
entity ("sensor.t") or attribute ("climate.x.temperature"), so the panel shows live values; a node with an id and
"on": {"tap": "verb"} emits `verb`; `actions` map a verb to [{"action": "light.toggle", "target": {"entity_id":
"light.x"}}], and "{{ value }}" in `data` is the value sent. A verb without its action does nothing: the answers of
render_document and apply_screen name each one; repair it, or tell the person. The time comes from the panel: declare
"globals": {"g.time.hour": 0, "g.time.minute": 0} and read them as state keys. The guide is written for LumiLang's
own tools: here render_document checks and renders, and you send the whole document each time.
A camera's or a player's picture: bind {"cam": {"camera": "camera.x"}} and draw {"type": "image", "src": "{cam}"}. The
panel shows it live; you never see it, and a render draws a placeholder.
Design for the panel's glass (a round one loses its corners). Fix every error render_document reports.
Show each render in your reply as a markdown image, ![screen](image_url), even when you otherwise answer in plain
text. apply_screen replaces what the panel shows at once; revert_screen puts back what the last one replaced."""

PANEL = {vol.Required("panel", description="The panel's id, from list_panels"): str}
SCREEN = {
    vol.Exclusive("document", "screen", description="A LumiLang document (JSON object)"): dict,
    vol.Exclusive("spec", "screen", description="A screen spec: title, and tiles or pages"): dict,
    vol.Optional("page", default=0, description="A spec's page"): vol.All(vol.Coerce(int), vol.Range(min=0)),
    vol.Optional("bindings", description="A document's state keys to entities"): dict,
    vol.Optional("actions", description="A document's verbs to action lists"): dict,
    vol.Optional("state", description="A document's state keys and values to show"): dict,
}
SCREEN_SCHEMA = vol.All(vol.Schema({**PANEL, **SCREEN}), cv.has_at_least_one_key("document", "spec"))


class Settings:
    """The integration-wide settings every panel shares: the LumiLang MCP server's URL."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.settings")
        self.data: dict[str, Any] = {}

    async def async_load(self) -> None:
        self.data = await self._store.async_load() or {}

    async def async_set(self, **changes: Any) -> None:
        self.data = {k: v for k, v in {**self.data, **changes}.items() if v}
        await self._store.async_save(self.data)


SETTINGS: HassKey[Settings] = HassKey(f"{DOMAIN}_settings")


class Renders:
    """The last renders, each at a link that is its own credential, for the chat to show."""

    def __init__(self) -> None:
        self._png: OrderedDict[str, tuple[float, bytes]] = OrderedDict()

    def add(self, png: bytes) -> str:
        token = secrets.token_urlsafe(24)
        self._png[token] = (monotonic() + RENDER_SECONDS, png)
        while len(self._png) > RENDERS_KEPT:
            self._png.popitem(last=False)
        return f"{RENDER_PATH}/{token}.png"

    def get(self, token: str) -> bytes | None:
        found = self._png.get(token)
        return found[1] if found and found[0] > monotonic() else None


class RenderView(HomeAssistantView):
    """GET a render by link: the link is the credential, so no HA login (an <img> in the chat sends none)."""

    url = RENDER_PATH + "/{token}.png"
    name = f"api:{DOMAIN}:ai_render"
    requires_auth = False

    def __init__(self, renders: Renders) -> None:
        self.renders = renders

    async def get(self, request: web.Request, token: str) -> web.Response:
        if (png := self.renders.get(token)) is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


def _panels(hass: HomeAssistant) -> dict[str, DisplayPanel]:
    loaded = hass.config_entries.async_loaded_entries(DOMAIN)
    return {p.panel_id: p for e in loaded if (p := getattr(e, "runtime_data", None)) is not None}  # an account has none


def _panel(hass: HomeAssistant, panel_id: str) -> DisplayPanel:
    if (panel := _panels(hass).get(panel_id)) is None:
        raise HomeAssistantError(f"no panel {panel_id!r}; list_panels names them")
    return panel


def _exposed(hass: HomeAssistant, ctx: llm.LLMContext, entity_id: str) -> bool:
    return bool(ctx.assistant) and async_should_expose(hass, ctx.assistant, entity_id)


def agents_with_api(hass: HomeAssistant) -> list[str]:
    """The conversation agents (an entry or its subentry) whose LLM API selection includes this one."""
    found = []
    for entry in hass.config_entries.async_entries():
        for title, data in [(entry.title, {**entry.data, **entry.options})] + [
            (sub.title, sub.data) for sub in entry.subentries.values()
        ]:
            apis = data.get("llm_hass_api")
            if DOMAIN in (apis if isinstance(apis, list) else [apis]):
                found.append(title)
    return found


def assistants_with_api(hass: HomeAssistant) -> list[str] | None:
    """The names of the assistants (Settings → Voice assistants) whose conversation agent has this API on: Assist
    talks to Home Assistant's own agent until one of these exists. None where Home Assistant does not let it be read."""
    try:
        from homeassistant.components.assist_pipeline.pipeline import async_get_pipelines

        pipelines, registry = async_get_pipelines(hass), er.async_get(hass)
        found = []
        for pipeline in pipelines:
            entity = registry.async_get(pipeline.conversation_engine)
            entry_id = entity.config_entry_id if entity else None
            entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
            if entry is None:
                continue
            sub = entry.subentries.get(getattr(entity, "config_subentry_id", None) or "")
            data = sub.data if sub else {**entry.data, **entry.options}
            apis = data.get("llm_hass_api")
            if DOMAIN in (apis if isinstance(apis, list) else [apis]):
                found.append(pipeline.name)
        return found
    except Exception:  # whatever Home Assistant changes there, the settings page shows the step instead
        return None


class ScreenAPI(llm.API):
    """The tools; the provider and its key are the conversation agent's, and nothing here stores one."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass=hass, id=DOMAIN, name=API_NAME)
        self.renders = Renders()
        hass.http.register_view(RenderView(self.renders))

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        tools = [
            ListPanels(),
            ListEntities(),
            GetScreen(),
            Guide(),
            RenderDocument(self.renders),
            ApplyScreen(),
            RevertScreen(),
        ]
        return llm.APIInstance(self, PROMPT, llm_context, tools, llm.selector_serializer)


class _Tool(llm.Tool):
    async def async_call(
        self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
    ) -> JsonObjectType:
        try:
            answer = await self._call(hass, self.parameters(tool_input.tool_args), llm_context)
        except (LumiLangError, SpecError, vol.Invalid) as err:
            raise HomeAssistantError(pictures.blanked(str(err))) from err
        return pictures.blanked(answer)

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        raise NotImplementedError


class ListPanels(_Tool):
    name = "list_panels"
    description = "The LumiLang panels: id, name, room, glass (px, dpi, shape), widget budget, online."

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        devices, areas = dr.async_get(hass), ar.async_get(hass)
        out = []
        for panel in _panels(hass).values():
            device = devices.async_get(panel.device_id) if panel.device_id else None
            area = areas.async_get_area(device.area_id) if device and device.area_id else None
            glass = panel.display
            out.append(
                {
                    "id": panel.panel_id,
                    "name": (device.name_by_user or device.name) if device else panel.panel_id,
                    "room": area.name if area else None,
                    "display": {"w": glass.w, "h": glass.h, "dpi": glass.dpi, "shape": glass.shape},
                    "widget_budget": glass.nodes,
                    "online": panel.data.online,
                }
            )
        return {"panels": out}


class ListEntities(_Tool):
    name = "list_entities"
    description = (
        "The entities exposed to Assist: the only ones a screen may show or control. With `domain`, each one's "
        "attributes a document may bind too."
    )
    parameters = vol.Schema({vol.Optional("domain", description="Only this domain, e.g. light"): str})

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        entities, devices, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
        out = []
        for st in hass.states.async_all(args.get("domain")):
            if not _exposed(hass, ctx, st.entity_id):
                continue
            entry = entities.async_get(st.entity_id)
            device = devices.async_get(entry.device_id) if entry and entry.device_id else None
            area_id = (entry and entry.area_id) or (device and device.area_id)
            area = areas.async_get_area(area_id) if area_id else None
            item = {"entity_id": st.entity_id, "name": st.name, "state": st.state, "room": area and area.name}
            item |= {k: st.attributes[k] for k in TOLD if k in st.attributes}
            if "domain" in args:
                item["attributes"] = sorted(k for k in st.attributes if k not in PLAIN_ATTRIBUTES)
            out.append(pictures.without(item, st.domain))
        hint = "Another entity can be used once it is exposed: Settings > Voice assistants > Expose."
        return {"entities": out, "hint": hint}


def _noted(screen: dict[str, Any]) -> JsonObjectType:
    """The screen as `get_screen` answers it, saying so when a picture's address will be missing in it."""
    return {"screen": screen} | ({} if pictures.blanked(screen) == screen else {"hint": KEPT_BACK})


class GetScreen(_Tool):
    name = "get_screen"
    description = "What a panel shows now: its spec, or its document with bindings and actions. Change that one."
    parameters = vol.Schema(PANEL)

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        screen = _panel(hass, args["panel"]).screen or {}
        named = {k: screen[k] for k in ("file", "design") if screen.get(k)}
        if screen.get("spec"):
            return _noted({"spec": screen["spec"], "page": screen.get("page", 0), **named})
        if not screen.get("document"):
            return {"screen": None}
        document = screen.get("source") or screen["document"]
        keys = ("bindings", "actions", "state")
        return _noted({"document": document, **{k: screen[k] for k in keys if screen.get(k)}, **named})


class Guide(_Tool):
    name = "guide"
    description = (
        "LumiLang's guide, for writing a document (a spec needs none). Without `topics`: the parts a screen needs; "
        "the answer lists every topic to ask for next."
    )
    parameters = vol.Schema(
        {vol.Optional("topics", description="Topic names, at most 8"): vol.All([str], vol.Length(min=1, max=8))}
    )

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        if not (url := hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP)):
            return {"note": "no LumiLang MCP server set in LumiLang's options, so no guide: prefer a spec"}
        found = (await _mcp(hass, url, "guide", {"topics": args.get("topics") or list(GUIDE_TOPICS)}))[
            "structuredContent"
        ]
        return {k: found[k] for k in ("text", "topics") if k in found}


async def _mcp(hass: HomeAssistant, url: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """One tools/call on a stateless Streamable HTTP MCP server: its result, structuredContent required.
    This integration has no MCP sign-in: a server that asks for one is asked again at its address without an account."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    try:
        for address in (url, f"{url.rstrip('/')}/anonymous"):
            async with async_get_clientsession(hass).post(
                address,
                json=body,
                headers={"Accept": "application/json, text/event-stream"},
                timeout=aiohttp.ClientTimeout(total=MCP_TIMEOUT),
            ) as resp:
                if resp.status == 401 and address == url:
                    continue
                resp.raise_for_status()
                text = await resp.text()
                break
        if text.lstrip().startswith("{"):
            reply = json.loads(text)
        else:
            events = (json.loads(ln[5:]) for ln in text.splitlines() if ln.startswith("data:"))
            reply = next((m for m in events if m.get("id") == 1), {})
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise HomeAssistantError(f"LumiLang MCP server {url}: {err or type(err).__name__}") from err
    result = reply.get("result") or {}
    if result.get("isError") or "structuredContent" not in result:
        texts = [c.get("text", "") for c in result.get("content", [])]
        raise HomeAssistantError(f"LumiLang MCP {tool}: {(reply.get('error') or {}).get('message') or ' '.join(texts)}")
    return result


def _exposed_only(spec: dict[str, Any], ctx: llm.LLMContext) -> dict[str, Any]:
    """A room spec keeps to what this assistant may see, at every recompile too."""
    return {**spec, "exposed_to": ctx.assistant} if "area" in spec else spec


def _bound(hass: HomeAssistant, bindings: dict[str, Any]) -> set[str]:
    """The entities bindings read; a template is refused, as it could read any entity."""
    named = set()
    for b in parse_bindings(hass, bindings):
        if b.template is not None:
            raise vol.Invalid(f"binding {b.key}: bind an entity or an attribute, not a template")
        named.add(b.entity)
    return named


def _held_inside(document: dict[str, Any], side: dict[str, Any]) -> None:
    """Refuse a screen that has readings of the house, a camera's link among them, and could send one out of it."""
    if why := assistant_document.refusal(document, side):
        raise vol.Invalid(why)


def _strings(v: Any) -> list[str]:
    if isinstance(v, dict):
        v = list(v.values())
    return [x for y in v for x in _strings(y)] if isinstance(v, list) else [v] if isinstance(v, str) else []


def _callable(hass: HomeAssistant, actions: dict[str, Any]) -> None:
    """Refuse an action this Home Assistant does not have, naming the ones it has: a tap would run nothing."""
    for verb, steps in actions.items():
        for step in steps if isinstance(steps, list) else [steps]:
            domain, name = step["action"].split(".", 1)
            if not hass.services.has_service(domain, name):
                has = ", ".join(sorted(hass.services.async_services_for_domain(domain))) or "none"
                raise vol.Invalid(f"{verb}: there is no action {domain}.{name}; {domain} has: {has}")


def _targeted(actions: dict[str, Any]) -> set[str]:
    """The entities actions target; each step is one literal action on entities of its domain."""
    named: set[str] = set()
    for verb, steps in actions.items():
        for step in steps if isinstance(steps, list) else [steps]:
            if not (
                isinstance(step, dict)
                and set(step) <= {"action", "target", "data"}
                and (m := ACTION.match(str(step.get("action"))))
                and isinstance(target := step.get("target"), dict)
                and set(target) == {"entity_id"}
            ):
                raise vol.Invalid(f"{verb}: each step is {{action, target: {{entity_id}}, data}}")
            ids, domain = cv.entity_ids(target["entity_id"]), m.group(1)
            if not ids or (domain != "homeassistant" and any(e.split(".")[0] != domain for e in ids)):
                raise vol.Invalid(f"{verb}: {step['action']} acts on {domain} entities only")
            if any(
                t in x and not VALUE_TEMPLATE.match(x) for x in _strings(step.get("data")) for t in ("{{", "{%", "{#")
            ):
                raise vol.Invalid(f"{verb}: data may template {{{{ value }}}} only")
            named.update(ids)
    return named


@dataclass
class Checked:
    """A screen the model sent, held to what this assistant may see: a spec, or a document."""

    panel: DisplayPanel
    spec: dict[str, Any] | None = None
    document: dict[str, Any] | None = None
    skipped: list[dict[str, str]] = field(default_factory=list)
    dead: list[str] = field(default_factory=list)  # the controls that would do nothing, each with what to do


DEAD_HINT = "The screen shows, and these controls have no action. Repair and apply it again, or tell the person which."
DEAD = (
    "no action answers this verb, so its control does nothing unless an automation of the home listens for it: "
    "add it to `actions`, or take the control off"
)


def _unanswered(document: dict[str, Any], actions: dict[str, Any]) -> list[str]:
    """What to say of each verb a document can send and `actions` lacks."""  # @req HA-12
    left = emit_verbs(document) - set(actions) - set(PAGE_VERBS)
    return [f"{verb}: {DEAD}" for verb in sorted(left) if "{" not in verb]  # one read from a row is known at the tap


async def _checked(hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> Checked:
    """The screen `args` name; raises HomeAssistantError naming each entity it may not use."""
    panel = _panel(hass, args["panel"])
    skipped: list[dict[str, str]] = []
    if "spec" in args:
        spec = _exposed_only(SPEC_SCHEMA(args["spec"]), ctx)
        named = entity_ids(SPEC_SCHEMA(expand(hass, spec, panel.device_id)))
        if "area" in spec:
            everything = {k: v for k, v in spec.items() if k != "exposed_to"}
            room = entity_ids(SPEC_SCHEMA(expand(hass, everything, panel.device_id)))
            skipped = [{"entity_id": e, "why": NOT_EXPOSED} for e in sorted(room - named)]
        tiles = [t for p in spec.get("pages") or [spec] for t in p.get("tiles") or []]
        for tile in tiles:
            tap = tile.get("tap")
            named |= _bound(hass, tile.get("bindings") or {}) | _targeted(tile.get("actions") or {})
            named |= _targeted({"tap": tap}) if isinstance(tap, list) else set()
        named |= await _energy_reads(hass, {t.get("tile") for t in tiles})
    else:
        named = _bound(hass, args.get("bindings") or {}) | _targeted(args.get("actions") or {})
    if hidden := sorted(e for e in named if not _exposed(hass, ctx, e)):
        raise HomeAssistantError(f"{NOT_EXPOSED}, so a screen may not use: {', '.join(hidden)}")
    if "spec" in args:
        for tile in tiles:
            tap = tile.get("tap")
            _callable(hass, (tile.get("actions") or {}) | ({"tap": tap} if isinstance(tap, list) else {}))
        if nodes := [t["node"] for t in tiles if "node" in t]:  # together: one tile's node reads another's keys
            bound = {k: b for t in tiles for k, b in (t.get("bindings") or {}).items()}
            _held_inside({"root": {"children": nodes}}, {"bindings": bound})
        dead = [d for t in tiles if "node" in t for d in _unanswered({"root": t["node"]}, t.get("actions") or {})]
        return Checked(panel, spec=spec, skipped=skipped, dead=dead)
    _callable(hass, args.get("actions") or {})
    doc = parse_document(args["document"])
    sent = await async_write_out(hass, doc, strict=True)  # what the panel builds
    if (nodes := count_nodes(sent["root"], sent.get("components") or {})) > panel.display.nodes:
        raise LumiLangError(f"{nodes} widgets; this panel takes {panel.display.nodes}")
    if args.get("bindings"):
        _held_inside(doc, args)
    return Checked(panel, document=doc, dead=_unanswered(sent, args.get("actions") or {}))


async def _energy_reads(hass: HomeAssistant, kinds: set[Any]) -> set[str]:
    """The sensors HA's Energy settings name for the energy tiles among `kinds`: a spec does not name them."""
    found: set[str] = set()
    if "energy" in kinds:
        setup = await energy.async_setup_of(hass)
        found |= {*setup.solar, *setup.grid, *setup.battery, *(e for e, _ in setup.devices)}
    if "energy_today" in kinds:
        meters = energy_day.meters((await energy.async_get_manager(hass)).data)
        found |= {m for ids in meters.values() for m in ids if valid_entity_id(m)}  # not an external statistic
    return found


def as_drawn(document: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """A compiled spec's state with what the compiler leaves to the panel as the panel draws it, so the checker
    reads it: a read-only chip's wait (waits.py declares only the waits it starts) and a list a tap fills (the
    energy tile's history), both empty until then."""
    out = {k: 0 for k in state_keys(document) if k.endswith(".busy")} | state

    def walk(v: Any) -> None:
        if isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            if v.get("type") == "repeat" and isinstance(count := v.get("count"), int):
                for read in (v.get("binding") or {}).values():
                    if isinstance(read, dict) and out.get(key := read.get("$")) == []:
                        out[key] = [0] * min(count, 1024)  # an assistant's number: never a list of any size
            for x in v.values():
                walk(x)

    walk(document)
    return out


def _found(diagnostic: dict[str, Any]) -> dict[str, Any]:
    return {k: diagnostic[k] for k in ("severity", "message", "pointer", "id", "hint") if diagnostic.get(k)}


class RenderDocument(_Tool):
    name = "render_document"
    description = (
        "Checks a spec or document for a panel's glass and draws it with live values: every problem at once, and "
        "an image_url per render to show the user. Nothing changes on the panel."
    )
    parameters = SCREEN_SCHEMA

    def __init__(self, renders: Renders) -> None:
        self.renders = renders

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        try:
            screen = await _checked(hass, args, ctx)
            pages = {}
            if screen.spec is not None:
                compiled = await screen.panel.async_compile_spec(screen.spec, 0, design_page=args["page"])
                document, bindings, state = compiled["document"], compiled["bindings"], compiled["state"]
                pages = {"pages": compiled["pages"]}
            else:
                document, bindings, state = screen.document, args.get("bindings") or {}, {}
        except (LumiLangError, SpecError, vol.Invalid) as err:
            return {"ok": False, "checked_by": API_NAME, "diagnostics": [{"severity": "error", "message": str(err)}]}
        dead = [{"severity": "warning", "message": d} for d in screen.dead]
        if not (url := hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP)):
            note = "checked here; nothing drawn: no LumiLang MCP server set in LumiLang's options"
            return {"ok": True, "checked_by": API_NAME, "diagnostics": dead, "renders": [], "note": note} | pages
        bound = parse_bindings(hass, bindings)
        house = (
            state
            | async_values(hass, bound)
            | await async_forecast_values(hass, bound)
            | await async_history_values(hass, bound)
            | await async_source_values(hass, bound)
        )
        state = pictures.blanked(house, reported=True) | (args.get("state") or {})
        if screen.spec is not None:
            state = as_drawn(document, state)
        # A spec compiles for the panel's announced features; the checker reads current LumiLang.
        arguments: dict[str, Any] = {"document": states_as_while(document), "state": state}
        if (board := f"{screen.panel.display.w}x{screen.panel.display.h}") in MCP_BOARDS:
            arguments["boards"] = [board]
        result = await _mcp(hass, url, "render", arguments)
        found = result["structuredContent"]
        # A spec's document is the compiler's: its warnings are not the model's to fix.
        shown = dead + [
            _found(d) for d in found.get("diagnostics", []) if screen.spec is None or d.get("severity") == "error"
        ]
        pngs = []
        for item in result.get("content", []):
            res = item.get("resource") or {}
            if item.get("type") == "resource" and res.get("mimeType") == "image/png":
                try:
                    pngs.append(base64.b64decode(res["blob"], validate=True))
                except (KeyError, binascii.Error):
                    continue
        renders = [
            {"board": r.get("board"), "image_url": self.renders.add(png)}
            for r, png in zip(found.get("renders") or [], pngs, strict=False)
        ]
        out: dict[str, Any] = {
            "ok": found.get("ok", False),
            "checked_by": "lumilang-mcp",
            "diagnostics": shown[:DIAGNOSTICS_SHOWN],
            "renders": renders,
        } | pages
        if len(shown) > DIAGNOSTICS_SHOWN:
            out["omitted"] = len(shown) - DIAGNOSTICS_SHOWN
        return out | ({"skipped": screen.skipped} if screen.skipped else {})


class ApplyScreen(_Tool):
    name = "apply_screen"
    description = "Shows a spec or document on a panel, replacing its screen; returns the panel's render report."
    parameters = SCREEN_SCHEMA

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        screen = await _checked(hass, args, ctx)
        panel, before = screen.panel, screen.panel.screen
        if screen.spec is not None:
            report = await panel.async_show_spec(screen.spec, 0, wait=True, design_page=args["page"], unconfirmed=True)
        else:
            show = (args["document"], args.get("bindings"), args.get("state"), args.get("actions"))
            report = await panel.async_show(*show, wait=True, extra={"unconfirmed": True})
        await panel.async_mark_ai(before)
        out: dict[str, Any] = {"report": report, **({"skipped": screen.skipped} if screen.skipped else {})}
        return out | ({"dead_controls": screen.dead, "hint": DEAD_HINT} if screen.dead else {})


class RevertScreen(_Tool):
    name = "revert_screen"
    description = "Puts back the screen the last apply_screen replaced on a panel; returns the render report."
    parameters = vol.Schema(PANEL)

    async def _call(self, hass: HomeAssistant, args: dict[str, Any], ctx: llm.LLMContext) -> JsonObjectType:
        return {"report": await _panel(hass, args["panel"]).async_revert_ai(wait=True)}

# Contracts: the editor's websocket API and the install link

Status: §1 and §2 are implemented in Home Assistant; the install page's side of §2 is LumiLang's (WEB-16).

Two contracts other code builds against: the **Displays** frontend (docs/ux/editor.md) calls the websocket
API, and the LumiLang install page and firmware consume the install link (docs/ux/journey.md §5-7).
Changing either is a breaking change for that side; add fields, don't rename them.

## 1. Websocket API

HA's websocket API, every command admin-only. Types are `lumilang/<command>`. Errors use HA's codes
`not_found` and `unauthorized`, plus `conflict` (a save over a version someone else saved since: `base_rev` is
stale) and `invalid_design` (the design does not validate; `message` says what, readable by a person). Entity
state for the live preview comes from HA's own `subscribe_entities`.

### A design, as the editor holds it

```json
{
  "id": "d3fa9c1d2",
  "name": "Kitchen",
  "board": "dlc35010r",
  "area_id": "kitchen",
  "title": "Kitchen",
  "theme": "ha",
  "pages": [{"title": "Kitchen", "tiles": [{"entity": "light.kitchen", "size": "1x1"}]}],
  "rev": 4,
  "created": "2026-09-29T01:02:03+00:00",
  "updated": "2026-09-29T01:20:00+00:00",
  "panels": ["disp-b2"]
}
```

- `board`: a board id from `boards/list`, a glass of its own `{w, h, dpi, shape, touch, color}`, or `null`
  (not chosen yet; compile then uses the recommended board). One design reflows onto any board: placement is
  order, not coordinates.
- `area_id`: the room the design is for (the palette opens there); `null` for none.
- `format`: the stored design's format (HA-10), migrated forward a step at a time on load: 1 (no `format`) had
  tiles by entity id alone; 2 binds a tile's entity by its registry unique id too (HA-5, below).
- `title`, `theme`: the screen's header and look (spec.py). `panels`: the panel ids showing the design.
- `layout`: how the pages are shown: `grid` (paged; left out, the same), `scroll` (one scrolling grid, no pages
  or dots), `carousel` (one horizontal strip that snaps to a tile), `focus` (one tile a screen, filling it: a
  switch is one key, a thermostat its room temperature over its modes), `hero` (the page's first tile drawn 2x2
  across every column, the rest a grid under it, paged), `list` (one scrolling column, each tile as wide as the
  glass), `split` (the page's first tile as tall as the page on half the columns, the rest a grid beside it, paged),
  `sections` (one scrolling grid in groups by the tiles' domains, each under a heading) or `bedside` (the panel's own
  time over up to three tiles as round keys a screen; the document declares `globals` `g.time.*`).
  docs/ux/layouts.md says what each is for. A page may carry its own `layout`, which wins over the design's;
  switching keeps every tile and its order (HA-7). A board that cannot have it shows another and says so
  (`layout_fallback`, below): scroll, carousel, list and sections need touch, split a second column, and every
  layout but grid, focus and bedside a rectangular glass wide enough for a tile.
- `pages`: always a list; a design made from a room screen instead has `"area": "this"` (or an area id) and
  `pages: []`: its tiles are the room's, read at every compile.
- A tile is an entity id or `{entity, tile, size, name, icon, tap, hold, features, while, min, max, override,
  field, data}` (schema/screen.schema.json):
  - `field`, `data` (a script, HA-25): the script field the tile's control drives and constants for its other
    fields. The control follows the field's selector: `number` is a slider (its `min`, `max`, `step`), `boolean`
    a switch, `select` a sheet of its options; no `field`, or one no control fits, is a button. Every control
    runs the script by its own service (`script.<id>` with the fields as data), which waits for the run: a
    script that fails shows the tile's failed look (HA-23). `<tile>.run` is 1 while the script is `on`, and the
    chip breathes as it does for the tap's wait. A switch or a choice shows what it last sent.
  - `size`: `1x1`, `2x1`, `2x2`; left out, the entity's default (`tiles.py`'s `default_size`).
  - `tap`: `toggle` (default), `none`, or an action sequence (a script, scene or service is one step; going to a
    page is `[{"action": "lumilang.page", "data": {"device_id": "{{ device_id }}", "page": n}}]`).
  - `hold`: an action sequence, `{"page": n}`, `"more_info"` or `"none"`.
  - `features`: what the tile shows of what the entity offers (`brightness`, `color`, `position`, `tilt`,
    `setpoint`, `mode`, `volume`, `source`, `speed`); left out, all it has.
  - `while`: looks, as UI-66 writes them: each entry has exactly one of `state`, `$`, `expr`.
  - `uid`: the entity's registry unique id, `platform:unique_id` (HA-5), kept by HA: `entity` is its display
    cache. A save takes the `entity` as the person's pick and sets its `uid`; a rename in HA, or the entity
    back under a new id, moves `entity` to the uid's (a rename also reaches the design's actions and a raw
    tile's bindings). An entity without a unique id is bound by its id alone.
  - `override`: `true` is an expert's explicit switch (HA-5): the entity drives this tile although it does not
    fit it. The binding is then reported as `override` rather than `mismatch`, and still checked where it can be
    (the entity exists, a number's value is a number).
- Names are unique (case-insensitive), not `room` or `configured`, and not a screen file's name (a file added
  later with a design's name shows as `<name> (file)` in a panel's select). At most 20 pages and 240 tiles.
  Every save adds one to `rev`. `empty` and `exposed_to` (spec.py) round-trip like `title` and `theme`.

### What a custom screen's verb calls (HA-25)

A LumiLang document shown by `lumilang.show`, a screen file's `name.lumi.yaml` sidecar and a design's raw
`lumilang` tile each take `actions`: an emitted verb (`{"verb", "from", "value"}` on the wire; `light.toggle`,
`cover.set`) maps to an HA action sequence, which gets `verb`, `value`, `from`, `state`, `panel_id` and
`device_id` as variables. The verb names nothing in HA by itself, and a state key need not be an entity id:
the mapping says what runs. Only a verb the document emits runs (HA-26): a panel sending another is logged with its id and
answered by nothing, unless an `emit` of the document is bound to state. Instead of a sequence, a verb may map to a call, or a list of calls:

```yaml
actions:
  cover.set: {call: script.set_blind, field: position, data: {speed: slow}}
  light.toggle:
    - {from: ceiling, call: light.toggle, target: {entity_id: light.ceiling}}
    - {from: lamp, call: light.toggle, target: {entity_id: light.lamp}}
```

`call` is any service; a script's own (`script.<id>`) waits for its run and fails when the script fails.
`field` is the field the emit's `value` goes to, `data` the other fields' constants, `target` the service's
target, and `from` the node id (a tap) or state key (a drag) the emit must come from. A call is written out as
the action sequence it stands for; nothing new reaches the panel. A call that would use a lock, an alarm, a valve, a
garage door or another way into the home, or a device marked *Ask every time*, waits for a yes to Home Assistant's own
question on the panel (HA-103): the document `ha.ask`, sent on `dn/lumilang/doc` without the retain flag, so its id is
reserved. While it is up the panel's other verbs are dropped; without a yes within 20 s the rest of the sequence does not run. A call naming a service HA does not have or a
field its script lacks, or a document whose panel-set key (a `set`'s, a drag's) is longer than 15 bytes, is refused:
`lumilang.show` raises, a screen file raises a repair and keeps its last good version (checked once HA has
started), and a design gets a `binding_missing` or `binding_mismatch` finding.

### Commands

| command | fields | result |
|---|---|---|
| `designs/list` | | `{designs: [design]}` |
| `designs/get` | `design_id` | the design |
| `designs/seed` | | the Displays page's first open (HA-55): the first design, *Clock (sample)* in HA's language on the recommended board with a clock, made once on a store that never had a design; else null |
| `designs/create` | `name`; `board`, `area_id`, `title`, `theme`, `layout`, `pages`? (default one empty page) | the design. A name another design, a screen file or a built-in screen holds is stored numbered ("Kitchen 2"), never refused (HA-56); the design carries the stored name |
| `designs/update` | `design_id`, `design` (the design as held, or just the fields that change: the rest keeps its stored value), `base_rev`? | the design plus `updates`: per panel showing it, `{panel_id, updated: true}` or `{panel_id, updated: false, why}` (a panel that cannot show the new version keeps its last screen), and `renamed: true` when the name asked was taken and a numbered one stored; `conflict` if `base_rev` is stale |
| `designs/delete` | `design_id` | null; panels showing it keep its last screen, unlinked |
| `designs/duplicate` | `design_id`, `name`? (default "<name> copy") | the copy |
| `designs/import` · `designs/export` | `name`, `yaml` (a screen file's text, plain YAML: no `!include`/`!secret`/`!env_var`, no anchors or aliases, at most 256 KB; error `controls` lists the security devices it controls until `controls: true`), `board`? · `design_id` | the design · `{yaml}` |
| `designs/history` | `design_id` | `{versions: [{rev, saved, name, pages, tiles, room}], kept, saves, dropped, max}`: every save (and the create) is a version, newest first; the last `max` (50) are kept, and `dropped` counts the older saves no longer kept |
| `designs/restore` | `design_id`, `rev`, `base_rev`? | as `designs/update`: the version saved again as a new one, so the restore is in the history too; `not_found` (`no_version`) for a version not kept |
| `designs/copy_layout` | `design_id`, `from_id`, `base_rev`? | as `designs/update`: the other design's `pages`/`tiles`/`area`, `layout`, `header` and `empty` saved over this one's, which keeps its name, board, room, title and look; `invalid_design` (`copy_layout_self`) for itself |
| `designs/subscribe` | | result null, then events `{designs: [design]}` at once and after every save or delete |
| `designs/compile` | `design_id` or `design`; `board`? (the design's, else the recommended one); `page`? (0); `area_id`?; `verify`? (false); `preview`? (false); `glass`? (`light`, `dark`) | see below |
| `designs/assign` | `design_id`, `panel_ids`, `wait`? (false) | `{panels: [panel], reports: {panel_id: render report or null}}`; each panel shows the design compiled for its own glass and follows its saves |
| `panels/keep_screen` | `panel_id`, `screen` | `{panels}`; the person confirms the screen an assistant or the website put up (HA-147). `screen` is the panel's `unconfirmed` from `panels`; error `not_found` once another screen is up |
| `designs/unassign` | `panel_ids`, `wait`? (false) | `{panels, errors: {panel_id: why}, reports}`; each goes back to its room screen (one that fails doesn't stop the others); `wait`: each report as `designs/assign` gives it |
| `screens/list` | | `{screens: [{file, origin, board, code, glass, idle}]}`: the screen files a panel can show; `code` says that the document carries a `script`; `idle` counts its buttons that are not allowed yet; `board` is the glass a kept one was drawn for (a catalogue id or a glass, as a design's), null where nothing says it, and `glass` its `{w, h}`; `origin` is `assistant` (kept, HA-82), `store` or `file` (written by hand) |
| `screens/assign` | `file`, `panel_ids`, `wait`? (false) | as `designs/assign`, for a screen file; `not_found` (`no_screen`) for one that is gone or did not load |
| `screens/connect_pictures` | `document` (text), `cameras`: `{key: camera entity}` (at most 8, only for keys an image of the document shows), `size`: `[width, height]` | a subscription for the Connect sheet's preview: `{values: {key: link}}` now and at each rotation; the links end with it. Administrators only |
| `designs/store_install` | `item`, `version` (ids from `designs/store`), `panel_id`, `name` (made a-z, 0-9, hyphens) | `{file, sidecar, folder, panel_id, pin, replaced, shown, online, problem}` (`online` false: sent to a panel that is offline, which shows it once it is back; a pin from a share link keeps its `share` token): the store's checked bytes written as a screen file pair pinned to the version, then shown; errors by code `hash`, `too_big`, `not_found`, `yanked`, `bad_document`, `bad_answer`, `unreachable`, `no_store`, `no_panel`, `name_taken` (a file of that name the item did not write), `write_failed`; with `mapping` (port → entity id) the mapping becomes the sidecar's bindings, an input in `unmapped` reaches the panel as `null`, `mapping_invalid` writes nothing, and a linked account counts the use |
| `store/list` | `q?`, `tag?`, `board?`, `sort?` (`rating`, `installs`, `new`), `cursor?`, `bindable_only?` | `{state: ok/off/offline, items, next}`: each item with `rating {avg, count, score}`, `installs`, `ports`, `bindable`, `missing_domains`, and `installed`/`update` for a pinned one |
| `store/item` | `item` | `{item (with description, versions), ratings, mine, account}` |
| `store/ratings` | `item`, `cursor?` | a further page of ratings |
| `store/rate` / `store/unrate` | `item`, `stars` (1–5), `comment?`, `version?` / `item` | the person's rating, signed in as the linked account; the store's refusal `code` (`store-rating-needs-use`, …) as the error |
| `store/ports` | `version`, `panel_id?` | `{source: bindings/state_keys, ports}`: each port with this home's `candidates` (domain, device class, unit, area) and `auto` when one stands out; nothing leaves HA |
| `store/check` | `version`, `mapping`, `panel_id?` | `{ok, findings}`: `missing_required`, `wrong_domain` (errors), `unit_mismatch`, `device_class`, `unavailable` (warnings) |
| `store/updates` | | `{updates: [{file, panel_ids, pin, title, mapping, latest, new_ports}]}`: pinned store screens with a newer version, never applied by itself; `mapping` is the one it was installed with, `new_ports` only the new or changed ones (asked again after an install, re-map or removal) |
| `store/installed` | | `{installed: [pin & {file, mapping, panel_ids}]}`: every store design installed here, listed or from a share link (local only) |
| `store/remap` | `file`, `mapping` | `{file, findings, unmapped}`: the installed version mapped again; only the sidecar's bindings change. `not_store` for a file no store install wrote, `mapping_invalid` as install |
| `store/remove` | `file` | `{removed, panels, kept}`: both files deleted; each panel that showed it goes back to its room screen (`kept` when it could not) |
| `store/shares` | | `{items: [{id, title, visibility, versions, share_url, submission}], more}`: the linked account's own items (`no_account` without one) |
| `store/unlist` | `item_id` | `{visibility: "private"}`: its share link stops opening it, a listing ends |
| `store/open_share` | `url` (a `…/v1/s/<token>` link, or the token) | `{item}` for the adopt sheet; its version is then read only under the link. `bad_link`, `other_store` (a link to a store this HA does not read), `not_found` |
| `store/publish` | `entry_id`, `title`, `summary?`, `tags?`, `license?`, `changelog?`, `ports`, `target?` (`private` default, `unlisted`, `public`) | `{item_id, version_id, seq, created, submission?}`: a lineage's second share is a new version; a link or listing is a submission approved on the store website, and one the store's checks refuse answers the saved draft with `gate: {target, failed: [{id, status, what, fix}]}`; `leak` (with the path) when a byte would name this home |
| `designs/preview_bundle` | `board`? | `{url, fw, display}`: the renderer a virtual panel runs (the bundle `virtual/bundle` serves), and the board's glass |
| `designs/compiler` | | `{texts, translations, temp_unit, scripts, outlines, library, themes}`: what the editor's own compiler (`frontend/src/compile`) reads besides `hass.states` — the glass texts and entity state names in HA's language, the temperature unit, each script's own service and fields by entity id (`{service, fields}`, the fields as HA describes them, with their selectors), the outlines of the icons the entities wear and of the tiles' own (`{name: d}`, HA-280), the pinned `ha` library (`{version, sha256, components, classes}`, or null before it loads) and HA's themes with the custom ones (`{themes, default, default_dark, custom: {id: {mode: {message, shown}}}}`). The editor draws an edit with it at once; `designs/compile` stays the authority |
| `designs/outlines` | `names` (at most 64, without `mdi:`) | `{name: d}`: the outlines of icons picked while editing, those that exist |
| `themes/list` · `themes/subscribe` | | `{themes: [theme]}` · result null, then events `{themes}` at once and after every save, derive, reload or delete. A theme is `{id, name, source (editor, yaml), variants: {mode: {seed, direction, overrides, message, shown}}, pin, rev, rederived}`: one variant (dark, light or night) or a dark and a light one, which a panel wears by HA's mode (the sun: light while it is up). `message` is a variant's `dn/lumilang/theme`, `shown` every token as the panel shows it (at night its own night colours), both derived by the editor with lumilang-theme at `pin`. A YAML theme (`y_<slug>`) is also `read_only` with its content's `key`; until derived its `message` is null and `pin` null. A design or panel wears one as `theme: "custom:<id>"` |
| `themes/create` | `name`, `variants`, `pin` | the theme. Each variant's `message` is the editor's lumilang-theme derivation of it (`frontend/src/vendor/lumilang-theme`): `{seed, mode, colors}` with every lumilang-theme token plus the overrides of tokens a panel defines itself, or `{seed, mode}` at night. Refused (`invalid_theme`) when a panel would refuse any of it (theme.py `check_message`, the panel's own words), when its seed or mode is not the variant's, or when it lacks a token; the integration never derives colours itself |
| `themes/update` | `theme_id`; any of `name`, `variants` with `pin`; `rederived`? (derived again for a new lumilang-theme: the list says so until the next save) | the theme; panels wearing it are sent it. A YAML theme is refused |
| `themes/derive` | `theme_id` (a YAML theme), `key` (its content as listed), `pin`, `variants: {mode: {message, shown}}` | the theme; refused when the YAML changed since (`key`) |
| `themes/duplicate` · `themes/delete` | `theme_id`, `name`? · `theme_id` | the copy ("<name> copy") · null; `in_use` naming the designs and panels that wear it; a YAML theme is removed in YAML |
| `lumilang.reload_themes` (service) | | reads `lumilang: themes:` again (README) |
| `designs/try` | `design_id` or `design`; `board`?; `page`?; `area_id`?; `session`? (a name the client picks, ≤64 chars, unique per connection); `acts`? (false: taps are only named) | a subscription: result null, then `{session}` if one was given, then events `{leaf, payload}` exactly as a panel is sent them (`dn/lumilang/theme`, `dn/lumilang/doc`, `dn/lumilang/state`, then `dn/lumilang/patch` as entities change); `{error}` if it cannot compile. Page verbs and page tiles page within the session. Unsubscribing ends it |
| `designs/try_emit` | `session` or `subscription` (the try's id), `leaf`, `payload` | null; `up/lumilang/emit` pages, or names what the tap would run (`{would_run}`) and runs nothing. Where the session `acts`, the tap runs as the signed-in person, each call checked against their rights: `{ran: {devices, away}}`, `{say, with}` with why it did not (`not_allowed`, `not_allowed_here`, `unavailable`, `press_failed`, `too_late`, `changed_meanwhile`), or `{ask: {token, device, action, also, opens, wide?}}` before anything that guards the home, or that reaches the whole home or Home Assistant itself (`wide`: `{all, where}`, everything or the names of the rooms, floors and labels; `device` is empty then); `{true}` holds the devices' values after it. On an assistant's entry (`assist/try`) it acts; other leaves are ignored |
| `designs/try_act` | `session`; one of `on` (whether taps act), `confirm`, `decline` (an `ask`'s token) | null. Turning it off ends a question that stands. A yes counts once, within 20 s, and only if the call would still do the same |
| `boards/list` | | `{boards, kinds, sizes, features, holds, types, inputs}`; `types` are the input types (HA-5: `onoff`, `number`, `value`, `run`, `options`, `page`, and the panel's own `time`, `date`, `nav`), `inputs` each kind's `[{name, type, part, size, domains}]` (`part`: only that part of an entity fits; `size`: drawn at that size or larger only; `domains`: the kind is for those alone); a board is `{id, name, vendor, diagonal_in, kind (lcd, amoled, epaper), price_usd, note, w, h, dpi, shape, touch, color, nodes, caps, mm: [w, h], recommended}`, largest glass first |
| `designs/wire` | one of `entity_id` (an entity, script or scene), `device_id`, `area_id`; or `service` with the `entity_id` it acts on and its `data`? | `{tiles}` (HA-5): what was picked as tiles to add, each `{tile, kind, size, parts, unfilled?}`: `tile` as the spec takes it (`tile` set only where the kind is not the domain's default), `parts` each drawn input with the offer that fills it (`{input, type, part, service?, ...}` as the palette's `offers`), `unfilled` the required fields of a script or service with no value. A device's and a room's entities come in a room screen's order, hidden, disabled and config ones left out; `not_found` for an unknown entity, device, area or service |
| `palette` | `area_id`?, `domain`?, `search`?, `controllable`? | `{items, areas}` (optional: the editor may build its palette from `hass` itself); an item is `{entity_id, name, domain, area_id, device_id, icon, device_class, unit, kind, controllable, features, supported_features, offers}`; `kind` is the tile it gets (wiring.kind_for), `offers` what it offers, each `{type, part, service?, field?, attribute?, lo?, hi?, step?, unit?, device_class?, options?, fields?}` (`fields`: a script's own, run by its own service) |
| `panels/list` | | `{panels: [panel], found: [found], listening_since}`; a panel is `{panel_id, device_id, name, area_id, status (online, offline, attention: a repair is open for it), attention (each repair that makes it so: `{issue_id, key, placeholders}`, its translation key, so the page says why), since (when online last changed, or null), last_seen (its last live message, or null), design_id, screen, board, fw, virtual, display, broker_restart_on_delete}`; a found one is a panel a broker shows that is not added, or an added one that lost its login and shows a code: `{panel_id, name, board, fw, via, broker, state (waiting, connecting: heard but its announce not here yet, for up to 30 s; blocked), reason (no_remote, version, unreadable, no_announce, install_link, or null), ignored, again (it is added already: its code gives its entry a new login), disabled (and that entry is disabled in Home Assistant), code (it shows a code, which `panels/add` needs), both (Home Assistant is reached over HTTPS and HTTP, so `panels/add` takes a `connection`), heard (a live message since listening_since), last_seen, status}` |
| `panels/subscribe` | | result null, then events like `panels/list`'s result at once and whenever a panel, its screen, a design, the set or a found panel changes |
| `panels/add` | `panel_id`, `name?`, `area_id?`, `code?`, `connection?` | adds a waiting panel as its *Discovered* card would (undoing an ignore); one whose row has `code` needs the six digits on its glass; `connection` is `https` (the default where there is a choice) or `http`; `{entry_id}`, else error `not_added` with the reason. No name: the room's ("Kitchen panel"). One whose row has `again` keeps its entry, name, room and screen; `name` and `area_id` are ignored |
| `panels/reach` | `opened?` | `{address, problem, others}`: what a person types on a panel that finds nothing (null when there is no address); `problem` is `off` (no panel is taken), `no_address`, `forwarded` (the page is open at `opened`, a home address Home Assistant does not have, as with a container network), `silent` (not announced) or null; `others` names the other Home Assistants announced here. Takes about 2 s |
| `panels/forget` | `panel_ids` | for panels not heard for 3 minutes: ends their discovered cards and clears their retained `up/announce`, `up/status`, `up/health`; `{forgotten}`, error `not_forgotten` for one still sending |
| `panels/remove` | `panel_id` | admin: removes an added panel as the device page's Delete does (its device, entities, broker login, claim; a virtual panel's retained state, and the browser holding it is sent `{end: "removed"}`); `{removed}`, error `not_removed` for an id not added or a panel on another server than the built-in one that is online |
| `designs/preview` | `panel_id`, `design`, `page?`, `force?`, `mine?`, `handoff_from?` | subscription: the editor's live preview on that panel (preview.py): its document and state go out not retained, its taps run nothing; events `{would_run}`, `{tapped}`, `{ended: closed, idle, replaced, moved, alert, reconnected, unloaded}`; error `in_use` (`tap:<s>` or `alert`) unless `force`; `mine` skips the recent-tap warning for the user's own device (an alert still asks). `handoff_from` is the panel whose preview moves here: it gets `{ended: moved}` and its saved screen, and this one starts on the page it showed, on the same counter. Ending sends the panel's saved screen again |
| `designs/preview_update` | `panel_id`, `design`, `page?` | the next state of the previewed design (the editor sends it 300 ms after the last edit); the document only when it changed, else a patch |
| `panels/resend` | `panel_id` | sends the panel its screen again, or its room's when it has none; error `not_sent` with the reason |
| `about` | | `{version, sha, ref}`: the manifest's version and what `scripts/install_into_config.sh` recorded (null when installed by hand) |
| `account` | | the linked account `{entry_id, name, email, state}` (`email` is null where the service sends none; it is kept in memory only) (`signed_in`, `unreachable`, `signed_out`), or null when none is linked (HA-42) |
| `account/unlink` | | removes the account's entry, which revokes its grant; error `not_linked` |
| `link/status` | | `{address, signed_in, account_state, insecure, unusable, account_elsewhere, state, assistants, ending, unknown, unknown_count, max, identity}`: the MCP server address a person pastes into their assistant (the same constant in every installation unless one is configured), the linked account while its sign-in is confirmed (else null, with `account_state` `signed_out` or `unreachable`, or null with none linked), whether a typed cloud address is plain http outside the home network or no web address at all (then nothing is dialled), the relay socket (`closed`, `connecting`, `online`, `backoff`), and every connected assistant `{id, kind: account\|trial, name (what it calls itself), elsewhere (`{name}` of an assistant that wants this waiting connection and still belongs to another Home Assistant of the account, else null), expires_at (a trial link's end, or the end of the ten minutes an account connection waits for its assistant; null: until revoked), first_seen (null: no assistant yet), last_used, shares, carried, others, ops, missed, pad_gone, origin, all (false: made with a picked list, which `screens.read` refuses: connect again), editing (`{name, kind, id, rev?}` of the screen its last `screens.read` named, else null), editing_op (its `ops` at that call)}` (HA-80, HA-105, HA-176; no secret). `ending` are revoked ones the cloud has not confirmed and `unknown` the first 20 of `unknown_count` the cloud lists and Home Assistant did not make, each `{id, kind, name}`; neither reads anything. `identity` is who HA signs in as for a trial link, `{kind: account\|installation, made_at, used, renewed: {at, why: reset\|restored} \| null}` (dates only, never the id or secret) |
| `link/subscribe` | | `link/status`'s answer now and after every change of it: a call by an assistant, a connection made, taken or ended, the socket's state. Administrators only. The card that hands a design to a person's own AI reads it, so what the assistant does shows without asking again (HA-176) |
| `link/preview` | `design_id?`, `consent?` `{domains, names, areas, safety, exclude}` | exactly what an assistant connected now would share: `consent` (completed), `domains`/`safety` with counts, the `catalog` (ids, domains, device classes, units, attribute names, options, state and attribute values now, service fields; `sha` covers its shape, not the values), the `pad` that would be uploaded, and the `sha` of it all |
| `link/create` | `accepted` (a preview's `sha`), `kind?` (`account`, the default, or `trial`), `design_id?`, `consent?`, `lifetime_s?` (3600 to 1209600), `replace?` | connects one assistant: `{link_id, kind, url, expires_at}`. `kind: account` needs an account whose sign-in is confirmed, answers the shared MCP server address, waits (`expires_at`: a day at most, never longer than `lifetime_s`) for the first assistant signed in with the same account, and then lasts `lifetime_s` from that moment (without it: waits ten minutes, lasts until revoked); `replace`: in place of the one that still waits, here or in another Home Assistant of the account, else `grant_waiting`; it takes no design; `kind: trial` needs none and answers an address carrying its own secret, shown this once, and always expires. Nothing is minted before every refusal below has been made. Errors `consent_stale`, `no_account`, `signed_out`, `account_unreachable`, `op_unknown` (the cloud is too old for this), `grant_waiting` (one waits already), `design_by_link`, `too_many_links` (4), `insecure` (a typed cloud address is plain http outside the home network), `off` (a typed address is no web address), `offline`, `timeout`, `no_design`, `pad_too_big` |
| `link/revoke` | `link_id` | ends that assistant here at once and at the cloud: `{confirmed}`, false while the cloud has not answered (it is asked again until it does); error `unknown_link` |
| `link/widen` | `link_id`, `accepted` (the `sha` of a preview with `consent: {all: true}`) | the person's yes to an account connection made with a picked list reading everything: `{widened}`. It stays the same connection, so its assistant has nothing to do; errors `consent_stale`, `unknown_link` (also for a trial link) |
| `link/move` | `link_id` | for a waiting account connection whose row has `elsewhere` (`{name, host, revoked}`): the person's yes to that assistant. It gets this connection, and its connection to another Home Assistant ends; `revoked`: the person ended its last one within a day: `{moved}`; errors `grant_not_wanted` (it no longer waits), `unknown_link` |
| `link/extend` | `link_id`, `lifetime_s` (3600 to 1209600) | gives an account connection that has an end a new one, counted from now, up to 14 days after it ended; the same assistant goes on without signing in: `{expires_at}`; errors `unknown_link` (also one without an end), `too_many_links`, `op_unknown` |
| `link/reset_identity` | | INTERIM (SRV-24, #247): revokes every open link at the cloud, asks the hub to retire the installation (`installation.retire`, proposed), and makes a new installation id and secret: `{revoked, unreached, hub}`, `hub` one of `retired`, `unsupported` (the hub has no retire yet), `unreachable`, `account` (an account is linked), `unused` (the hub never saw it). A backup restored on another machine does the same by itself at start, without telling the hub (the links are the other home's) |
| `link/catch_up` | `link_id` | pulls the pad versions the history missed while Home Assistant was offline (`status.assistants[].missed` counts them) and keeps each as an entry marked `caught_up`: `{added}` |
| `assist/list` | | the history, newest first, without document, state or pictures: `{entries: [{id, time, link, board, errors, warnings, touch_errors, findings, pictures, caught_up, version, pad_version}]}` (HA-81) |
| `assist/get` | `entry_id` | one entry whole, with `document`, `state` and `renderings`; error `not_found` |
| `assist/delete` | `entry_id` | removes it; error `not_found` |
| `assist/save_dismiss` | `entry_id` | the person says no to the assistant's save request (HA-149); nothing is written |
| `assist/try` | `entry_id`, `board?`, `session?`, `acts?` (default false) | Try it on an entry: events as `designs/try`'s (`designs/try_emit` reaches the same session). The entry's document goes out as it is with live values; a tap pages, or names what it would run (`{would_run}`), or, where the session `acts`, runs its device's control as the signed-in person (`{ran}`), or says why it does nothing (`{dead}`). One that reaches a way into the home asks first (`{ask: {token, verb, device, action, also, opens}}`; `opens`: `open`, `unlock`, `disarm` or null) and runs on `assist/try_confirm` (`session`, `token`), once, if it would still do the same |
| `assist/try_act` | `session`, `on` | null; whether taps of that session act on the person's devices from now on. False also ends a question that stands |
| `assist/preview` | `entry_id`, `panel_id`, `force?`, `mine?`, `confirm_errors?` | the entry on a panel, not retained, events as `designs/preview`'s; an entry with errors is refused (`has_errors`) without `confirm_errors` |
| `assist/check` | `document`, `state?` (objects or JSON text) | `{errors, findings}` for an edited version |
| `assist/save` | `entry_id`, `document`, `state?` | `{entry_id}`: the edit saved as a new version of the same link (the edited one stays); `invalid_document` |
| `assist/ports` | `entry_id`, `ports?`, `replacements?` (path → text) | what sharing would send: proposed generic `ports`, the rewritten `document`, `bindings`, `state`, `texts` (what a person may replace) and `leaks` (entity ids, addresses, email addresses, secrets; names are not looked for) |
| `diagnostics` | | `{integration, brokers: [{kind, state, broker?}], panels: [{panel_id, name, status, last_seen, board, fw, virtual, screen, render, refused, dn}], found, listening_since, issues, entries_not_loaded, setup_data}`; `dn` is `ok` when the broker hands HA's own retained `dn/lumilang/doc` back within 2 s, `unreadable` when not (an ACL without read), null when HA sent none; `setup_data` as `setup_data` below |
| `setup_data` | | the setup records an earlier release sent when a board was identified: `{sent, undeleted}`; `sent` those it keeps the key for, `undeleted` those deleted here that the service has not yet confirmed (retried hourly) |
| `setup_data/delete` | | "Delete what this HA sent": `DELETE /v1/identify/{id}` with each record's key, at once: the status plus `{deleted, failed}` |

A panel's colour tokens: its `up/lumilang/theme` report's `contract: {version, colors: [token]}`, else its announce's
`theme_contract: {version, colors}`, else lumilang-theme's contract (`custom_components/lumilang/lumilang_theme.json`,
written from the vendored `data.js` by `scripts/lumilang_theme.py`). What it is sent keeps to them: a token it does not
define is left out, one of its own is sent as the theme gives it. `panels/list` gives each panel's `theme_tokens`.

### Cards (HA-110) and drawn screens (HA-117)

`lumilang/card/*` is open to every signed-in user and works with that user's rights; `lumilang/draft/*` is an administrator's.

| command | takes | answers |
|---|---|---|
| `card/renderer` | | `{url, fw}`: the folder of the engine cards are drawn with |
| `card/open` | `session`, `glass: {w, h}` in CSS px, `screen` (a design's id, or for an administrator a draft's), `file` (a screen file's name; it keeps to what was agreed when it was kept) or `ready` with `entities`, `theme: {mode, vars}`, `own_colours`, `caps` | a subscription: `{leaf, payload}` as a panel's `dn/` messages; `{gone, all, shows}` (devices that are gone, by name, and the ids of those it shows and the person may read), `{deleted}`, `{glass: {w, h, dpi}}` (the glass a kept screen was drawn for, which its engine then draws on), `{confirm: {id, does, name, also, n, seconds}}`, `{more: entity}`, `{true: state}`, `{say, with}`, `{error}` |
| `card/press` | `session`, and `payload` (the engine's emit) or `confirm` or `decline` (the question's id) | |
| `card/printers` | | `{printers: [{entity, name, camera}]}`: for the card's editor, administrators only: the home's 3D printers; `entity` is what `card/open` takes with `ready: printer`, `camera` whether it has one |
| `draft/agents` | | `{agents: [{id, name}], preferred}`: the AI Task entities that generate data |
| `draft/make` | `wish`, `width`, `language`, `agent`, `draft` to change one or `ready` with `entities` and `grid_options` to start from a ready card, `faults: [{say, texts}]` for the one correction, `photos` (HA-320): up to three JPEGs as base64, each at most 1600 px and 900,000 bytes | a subscription: `{step}`, then `{made: {screen, title, note, rows, measured, uses, unshared, missing, seconds, mended}}`, with photos also `seen` (what the AI says they show; `null` where it does not say), or `{failed, with}`; unsubscribing stops it |
| `draft/readers` | `agents`: ids | `{id: {id, name}}`: the AI Task that reads photos for each (HA-320): itself, or for a conversation agent one of the same account; `null` where none can |
| `draft/ask` | `text`, `agent_id`, `language`, `photos` as above | the agent's answer in Home Assistant's own form; with photos the AI Task's in the same form, and `photos: {seen, blind}` (`blind`: it says it can see none) |
| `draft/get` | `draft`, `back` | what `made` holds and `back`: whether there is an earlier step; going back to the ready card it was made from: `{ready: {ready, entities, grid_options}}`; `null` for a screen made otherwise |
| `draft/devices` | `wish`, `used` (the entities on the page shown) | an administrator only: `{devices: [{entity, name, room?, state?, unit?}], more, fits, everything}`: what the AI is told of for this wish. Devices the wish can mean that Assist may not see come first and without a state; `more` of them did not fit. `fits` (`{kind: [entity]}`, for the page and not for the AI): what each kind the wish names can be. `everything`: the setting `ai_everything` is on |
| `draft/page` | `draft` | a drawn screen as one page of a design (HA-174): `{page: {title, layout?, fill?, tiles}}`, each tile with `made: {draft, at}` so "Change with AI" can go on from it, and `pages: {key, values, total}` where the drawing has several: the value that chooses, up to four of its numbers and how many there are; `{faults}` where a device it needs is gone or no longer shared; `null` where there is no such screen |
| `draft/connect` | `draft`, `old`, `new`: entities of one domain | as `draft/get` with `words_for` (the old device's name where the words do not hold it), or `{unfit: true}` |

`lumilang/talk/*` is the conversation with the AI about a design or a drawn screen (HA-321), for administrators only:

| command | takes | answers |
|---|---|---|
| `talk/get` | `of` (a design's or a drawn screen's id) or `talk` | `{talk, turns, dropped}`: `talk` its id, `dropped` how many of the oldest turns are gone. A turn: `{id, at, wish, ai, photos, state, said, seen, n, kind, lost, back}`; `state` is `asked`, `made`, `failed`, `stopped` or `back`, `n` the version's number, `kind` `page` or `drawn`, absent where the version is no longer kept |
| `talk/ask` | `of`, `talk`, `wish`, `ai`, `photos` (up to three JPEGs of at most 240 px and 20,000 bytes), or `back`: the version gone back to | `{talk, turn}` |
| `talk/done` | `talk`, `turn`, `state`, `said`, `seen`, and the version: `pages` with `header`, or `draft` | `{kept}`: false where the conversation was deleted meanwhile |
| `talk/open` | `talk`, `turn`, `draft`: the drawn screen the card shows now | `{pages, header}`, and for a drawing the `draft` it is again; `null` where it is no longer kept |
| `talk/clear` | `talk` | |

The card's configuration: `type: custom:lumilang-card` with `screen: <id>`, or `ready: lights | blinds | heating | music | room` and `entities: [...]`; `colours: own` keeps the screen's colours.

### `designs/compile`

```json
{
  "ok": false, "checked_by": "lumilang", "board": "dlc35010r",
  "verdict": "fits", "columns": 2, "pages": 1, "dotted": false, "rows_fit": 2, "tall": {"3": {"2x2": 3}},
  "layout": [{"page": 0, "title": "Kitchen", "tiles": [
    {"index": 0, "page": 0, "page_index": 0, "entity": "light.kitchen", "col": 0, "row": 0, "span": 1, "rows": 1,
     "size": "1x1", "shown_size": "1x1"}]}],
  "findings": [{"severity": "error", "code": "missing_entity", "message": "light.gone does not exist", "index": 2, "page": 0}],
  "screen": {"document": {}, "state": {}, "bindings": {}, "actions": {}, "page": 0, "tiles": {}}
}
```

- `layout`: every compiled page (a design page too full for the board continues on the next), each tile where
  the panel puts it. `index` is the tile's place in the design's flat order (all pages' tiles in turn); `page`
  and `page_index` its design page and place there. `col`, `row` in grid cells: rows fill left to right, a
  tile that does not fit the rest of a row starts the next (and a later one that fits a gap moves up into it),
  and a row is as tall as its tallest tile. `shown_size` is `size` clamped to the board's `columns`. A tile
  shown smaller than asked (see `tall`) carries `short: true` and `fitted`, the size it's shown at. A split
  page's first tile carries `lead: true`: it holds `span` columns of every row, and the rest are placed beside it.
  A sections page's group starts a row of its own. A filled screen (its page's `fill`) carries `rows`, the rows its
  tiles share the glass's height in; each tile's `span` and `rows` are the cells it grew to.
- Paging: every glass pages by what it shows at once; a touch glass swipes between screens and draws page
  dots under the grid when `dotted`. Tiles keep the design's order, except that a later tile moves up into
  an earlier screen's gap when that takes fewer screens.
- `rows_fit`: how many rows the board shows below a title. `tall`: by tile `index`, each size taller than
  that and the rows it needs (`{"2x2": 3}`); the editor's size picker disables those sizes and says why.
  Such a size still compiles: the tile is shown at the next size down (a `shortened` finding).
- `verdict`: `fits` (every design page is one screen), `split` (pages were split to fit; `pages` says into
  how many), `focus` (the glass is narrower than a tile: one tile per screen), `scrolls` (every design page is
  one screen and some scroll or snap: `scroll`, `carousel`, `list`, `sections`). Beyond the node budget, or the
  panel's 16 grid rows, a scrolling page is cut into more screens (`layout_budget`), which makes it `split`.
- A `layout` entry carries `layout` (any of `designs/get`'s) only when a page is not the glass's
  own natural layout, so a design that chooses nothing compiles as before. In a carousel every tile has `row` 0
  and `col` counts along the strip, as do a bedside screen's keys.
- When the design does not compile: `ok: false`, `verdict: null`, `pages: 0`, `layout: []`, `screen: null` and
  one `compile` finding; `checked_by` and `board` as always.
- `findings`: `{severity: error|warning|info, code, message, index?, page?}`; `ok` is false when any is an
  error. Codes: `compile` (error: the design does not compile, and there is no layout), `missing_entity`
  (error), `narrowed` (warning: shown `columns` wide, narrower than its size), `shortened` (warning: shown at
  `fitted`, its feature beside its name or a size down, because `size` is taller than the board), `hold_pending`,
  `layout_fallback` (warning, with `page`, `layout` asked, `to` shown, `why`: `touch`, `round` or `narrow`),
  `layout_budget` (warning, with `page`, `layout`, `tiles` that fit one screen, `pages` it was cut into: the
  board's `nodes` are spent),
  `while_pending`, `features_pending` (info: stored, not on the glass yet), `features_unmet` (warning: a light's
  colour without brightness is shown as a plain toggle), `verify_unavailable` (info); with
  `verify` and a LumiLang MCP server set, lumilangcheck's findings too. The type check's findings (HA-5), each a
  warning with its `binding` (and `entity`, `service`, `fix`: the kind that fits): `binding_mismatch` (the entity
  does not offer what the tile draws, a script or action runs without its required fields, a script tile's
  `field` takes nothing a control sends, or a key the panel sets is longer than lumilang's 15 bytes),
  `binding_missing` (an action, its target, an attribute, a script's field or a page that does not exist; a
  tile's own gone entity is
  `missing_entity`), `binding_override` (an explicit override, or a raw LumiLang tile's template: not checked).
  They never make `ok` false (HA-13).
- `wiring`: every binding's type check, by tile `index` and `page`: `{binding, type, status, entity?, service?,
  message?, fix?}`, `status` one of `ok`, `mismatch`, `missing`, `override`; a clock's time and date and a page
  tile's page are typed panel sources, and count as bound.
- `screen`: page `page`'s LumiLang document, state and bindings as a panel would be sent them. With `preview`,
  the page for the editor's renderer, which takes no `dn/lumilang/theme`: the look's colours are in the document,
  `theme` is that look's theme message (null for the panel's own look), and `values` the bindings' values now
  (a camera's left out). `glass` wears an HA look light or dark.

## 2. The install link

A one-time link that the LumiLang install page (WEB-16) reads, so the only thing a person types is their Wi-Fi password.
No screen makes one: *Install a panel* opens the plain page, and the panel joins with the code it shows (HA-84).

### Making one

`lumilang/install/link` (admin) with `name`? (the panel's name, default: its room's panel, else the board's name), `area_id`?,
`design_id`?, `detect`? (no board goes in the link: the install page asks which board it is or detects it), `board`? (a catalogue id or a glass, for a caller that knows the board; default: the design's
board, and nothing with `detect`) and `replace_panel_id`? (a panel being replaced; see below) returns.
Home Assistant lists no board (HA-84).

```json
{"url": "https://lumilang.ai/install/#t=eyJ2Ijox...", "panel_id": "dfp_3fa9c1d2e4b5a6f7",
 "expires": 1790001800, "broker": "builtin"}
```

- `broker` is always `builtin`: the login is one of the broker inside Home Assistant and opens nothing else.
- `lumilang/install/cancel` (`panel_id`) withdraws an unused link and removes its login.
- `lumilang/install/pending` lists unused links (`{pending: [{panel_id, name, area_id, design_id, expires,
  replaces}]}`), for "waiting for a Kitchen panel" on a design's card.

### The token

The URL's fragment is `t=` and the token: base64url (no padding) of this JSON, so it never reaches a server
log. The page removes the fragment from the address bar on load and shows, logs and stores none of it.

```json
{
  "v": 1,
  "exp": 1790001800,
  "id": "dfp_3fa9c1d2e4b5a6f7",
  "name": "Kitchen panel",
  "board": null,
  "detect": true,
  "design": "Kitchen",
  "mqtt": {"uri": "ws://192.168.1.10:8123/api/lumilang/mqtt", "id": "dfp_3fa9c1d2e4b5a6f7", "pass": "…", "cn": null},
  "claim": "Q2xhaW1TZWNyZXQxMjM0NQ"
}
```

| field | meaning |
|---|---|
| `v` | 1. A page that doesn't know the version says the link is from a newer Home Assistant and falls back to the typed flow |
| `exp` | Unix seconds, 30 min after the link was made. After it the page refuses the link ("This install link has expired. Make a new one in Home Assistant: Displays → Install a panel.") and offers the typed flow |
| `id` | The panel id HA picked: `dfp_` and 16 random hex digits, never taken from anything a board announced, never an existing login's name. It is the panel's topic id and its broker username (mqtt-link uses one for both) |
| `name`, `board`, `design` | For the page to show ("Expecting: …", the design's name); `board` and `design` may be null |
| `detect` | Present and true when the link names no board: the page shows its own board chooser and offers detection. Only a websocket caller sends it |
| `mqtt` | What the page writes into mqtt-link's `keep`. HA makes no link where it answers only over HTTPS: a link carries no certificate, so such a panel is paired with its code |
| `claim` | 128 random bits, base64url (22 characters; the panel keeps at most 47). The panel's proof that it was installed from this link |

### What the page writes

Over the one USB session, after the panel image is on the board and Wi-Fi is joined, with `keep`:

```
keep erase mqtt-link uri                 (first: an interrupted write leaves the panel unprovisioned, not half-provisioned)
keep set mqtt-link id <mqtt.id>
keep secret mqtt-link pass <mqtt.pass>
keep set mqtt-link cn <mqtt.cn>          (keep erase mqtt-link cn when it is null)
keep secret mqtt-link claim <claim>      (keep erase mqtt-link claim when the flow has no link)
keep set mqtt-link uri <mqtt.uri>        (last: it marks the panel provisioned, mqtt_link_keep.h)
```

Then it waits for the panel to reach the broker ("Connecting to Home Assistant… (up to 30 s)").

### The claim, and adoption

- On every broker connect while it keeps a claim, the panel publishes its retained `disp/<id>/up/announce`
  unchanged (no claim), then the same JSON with `"claim": "<claim>"` on the same topic, NOT retained.
- HA reads claims only from non-retained announces: a retained message could have been left by anyone who can
  publish. It keeps only a hash of the claim (from the moment the link is made), compares hashes in constant
  time, and never logs it. HA's own MQTT debug logging, if turned on, prints every payload, the claimed
  announce included: don't debug-log MQTT during an install.
- A matching claim before `exp` + 2 hours adopts the panel at once, with no discovery card: the link's name,
  room and design (compiled for the glass it announces), and a notification on every adoption ("Kitchen panel
  is on your wall. It's showing 'Kitchen'."). Only then is the link used up and the ack sent: an adoption that
  fails leaves the link usable until it expires.
- HA then publishes `{"adopted": true}` on `disp/<id>/dn/claim`, non-retained, QoS 1. The panel erases its
  claim and stops sending it; until then it resends on every reconnect, and HA answers a matching claim for an
  adopted panel with the ack again (never adopting twice).
- After the ack HA publishes `{"password": "…"}` on `disp/<id>/dn/login`, not retained, QoS 1: a new password for the same
  login, since the link's was in a browser's address bar. The panel stores it and signs in again; from then on the old
  one is refused. Firmware that does not know the message keeps the link's password, which then stays valid.
- A reserved id's ordinary (retained) announce gets no discovery card (`awaiting_claim`). A wrong, missing,
  used or late claim adopts nothing. A link nobody used expires at `exp` + 2 hours, and its login goes.

### Replacing a panel

With `replace_panel_id`, the new board gets a new id, login and claim. When it claims, the old panel's entry,
device and entities move to the new id (entity ids, and so automations, stay), and only then is the old login
removed. Cancelling or letting the link expire changes nothing on the existing panel.

### Residual risk

The login works for whoever signs in with it first, until a panel has claimed the link or it ran out: read the link to
nobody. A login reads and writes only its panel's own topics.

## 3. The WebSocket link

Status: implemented (HA-62, HA-63, HA-109). The broker opens no port of its own: a panel reaches it only over the
WebSocket on Home Assistant's own HTTP server, announced on the network (PROV-2) and named by an install link as
`ws://<HA's home-network address>:<port>/api/lumilang/mqtt` with `broker: builtin` and a login minted in Home
Assistant's store. The address is taken from the enabled home-network adapters' private IPv4 addresses only (no
tailnet or link-local one), the one Home Assistant routes by first.

The announcement also says how to reach Home Assistant over HTTPS (SEC-37): on its own port, or at the address its
network settings name when that leads to this server from inside the home. A panel paired there is told how to check the
certificate: `name:<host>` for one a public authority vouches for, else `pin:<SHA-256 of the certificate>`.

A panel that a person connected to Home Assistant's own MQTT server is read and written there. Nothing passes from one
server to the other (HA-109).

`/api/lumilang/mqtt` on Home Assistant's own port is MQTT 3.1.1 over a WebSocket: subprotocol `mqtt`, binary frames,
no Home Assistant token. The panel signs in with its CONNECT: the username is its account (the install link's `dfp_`
id), the password its secret, and the client id its own id, the one it names its topics by (or that id with a
`-suffix`, as the phone app's `<id>-android`, when its last will is under `disp/<id>/up/`); the first login binds that
id to the account (refused when another login or a configured panel holds it) and a later login with another id is
refused. Path and subprotocol are a contract every released panel honours.

The broker is our own (`wslink_broker.py`, `mqtt_codec.py`): a panel never receives what another panel sent, so it
routes only between Home Assistant and one panel. Each connection is one task that handles one packet at a time.

- Before a login: the first packet must be a CONNECT of at most 1 KB, within 5 s, else the socket closes unanswered
  and the address gets a strike. At most 2 sockets per address and 8 in all wait for their CONNECT; a third from one
  address is closed (HTTP 429), and a ninth in all pushes out the one that has waited longest. A refused login gets
  CONNACK 5 and a close, whatever the cause (unknown account, wrong secret, a taken id, a will outside
  `disp/<id>/up/`); 5 strikes from one address within a minute shut it (HTTP 429) for ten minutes. Panels behind one
  address (a NAT or proxy) share its strikes.
- A panel with no login signs in as `guest`, with no password, for ten minutes (SEC-36, PROV-4): it may publish its live
  `up/announce` and `up/adopt` and read `dn/adopt`; under the id of a panel that is added and not signed in it may also
  ask the server to prove itself (`up/verify`, `dn/verify`). Only the pairing hears it. At most 8 guests at once and 2 per
  address, 8 more under ids of added panels; one that says nothing within 15 s goes. A card goes 30 s after its panel left.
- MQTT 5 gets CONNACK 1 and a close. QoS 2 (a publish, a subscribe or a will) closes the connection; QoS 0 and 1 are
  served. Sessions are never kept: whatever `clean session` says, nothing is queued for a panel that is away.
- A panel reads only `disp/<id>/dn/#` and writes only `disp/<id>/up/#`; a publish or subscribe outside them, a topic
  starting with `$`, a malformed packet or one whose length disagrees with its type ends its connection.
- Bounds per connection: 64 KiB per packet; 100 packets a second on average with bursts of 400; 16 subscriptions;
  256 KiB waiting to be sent, or a write that takes 10 s (then it is cut off); silence of 1.5 times its keepalive (at
  most 300 s, also for keepalive 0). At most 64 panels at once (the next gets CONNACK 3). A panel's own retained
  `up/` topics: 32 and 256 KiB (a further one is passed on live only, and logged); its will counts too.
- One connection per panel id: a newer login cuts off the older at once, and the older's will is not sent. Removing
  the panel cuts off its connection, forgets its secret and drops its retained messages.
- Retained `dn/` messages are kept in `.storage/lumilang.wslink_retained`; Home Assistant keeps a salted SHA-256 of
  each secret (`.storage/lumilang.wslink`), compared in constant time. Both and the install links are written
  readable by their owner only.
- *Diagnostics* reports `wslink: {ws: on|off, reason, live}`. `off` means the
  broker module could not load (one repair says why); the route is then not registered.

## 4. Connected assistants (HA-80, HA-105)

Home Assistant dials the hub over an outbound WebSocket, only while an assistant is connected or being connected, redialled with backoff; no inbound port. The hub is the address typed under *Cloud address* when there is one, else the account service it is signed in with, else `https://lumilang.ai`, so connecting an assistant asks nothing of the person first. It signs in with the linked account's token (INTERIM, SRV-24: with no account, as this installation instead, `Authorization: Installation <id>.<secret>`, a random id and secret made once and kept in `.storage/lumilang.relay_installation`, never the MAC and never logged, which is what carries a trial link). On every connect HA reconciles with the hub's `link.list`: a grant the hub no longer has ends here, and one the hub holds that HA has no record of is taken into the list sharing nothing (HA-105). `link/create` uploads the chosen design as the hub's `link.create` wants it (`pad: {documents: [{slug, document}], sidecar?, origin}`): every page as a document of its own (`page-1`, `page-2`, up to 8), the sidecar with the page's bindings and actions so entity ids are real, and `origin` the design id and revision joined as `<id>@<rev>`; never states or values. The cloud then asks `bindings.list` (the consented entities with their values at that moment, kept nowhere, what a kept screen may do with them, and the panels: see *Controls* below) and, after each render it made without errors, `history.add` (document, renderings, base_version, actions?): Home Assistant checks the document (parse errors, ids that do not exist or are not shared, safety entities, `async_problems` of `actions`, where a service of a kind or a script that is not shared answers as one that is not there, `dead_control`: a control that would do nothing once kept, with where it is and what to write instead), keeps an entry in its own storage (50 entries or 8 MB) and answers `{entry_id, findings, errors, warnings}` (the hub's own table lists `{id}`; Home Assistant's answer is passed through untouched); the uploaded start, its first document, is entry 0. A safety domain (lock, alarm, siren, valve, garage/door/gate cover) is counted until ticked; friendly names and areas are off by default; every op is a logbook line. Frames and op names are in `relay_protocol.py` alone, written to lumilang-fleet-api's `docs/relay-protocol.md` (the source of truth) (`hello`/`ready`, `req`/`res`/`evt`). Where the push of a render never arrived, the next connect compares the pad's versions (`pad.versions`) with the history and offers to pull the missing ones (`pad.pull`); they are kept marked `caught_up`, not drawn by the cloud.

### Controls: what a kept screen's buttons do (HA-82)

An assistant writes no service call. A button's verb is the name of a control, `<entity>.<control>`, and Home Assistant looks it up in its own table (`controls.py`) at each tap; any other name runs nothing. It works only on a screen a person kept, and only for the names the review listed as working then: they are stored in the sidecar's `claim.controls` as `{name: {entity_id, registry?}}` (`registry`: the entity registry's own id, so that another device under the same entity id is refused). A name that meant nothing at the review, or that came into the file later, runs nothing until the screen is kept again. The own actions of the design the screen started from are kept with it where the screen can send them, each with its devices in `claim.runs` (`{verb: [{entity_id, registry?}]}`); one with a device or an action missing at the review, or with a template for its target or its service, in a field that takes devices or inside a list or a mapping, is left out. `bindings.list` answers:

- `controls`: `{domain: {control: takes}}` for the shared kinds. `takes` is `""` (nothing), `"0..100, shown by .current_position"` (a range: a slider's `change`, a drag's `drag-end` or a `set` of one key sends the value, or a number follows, `cover.blind.position.50`; `shown by` names the attribute that holds it) or, for a control written `<name>.<word>`, a word of the entity's `choices` (lower case, `_` for a space: `climate.hall.hvac_mode.heat`).
- per entity: `verb`, what its controls' names start with (its id, or the short name where the id would not fit; no `verb`: it can be shown, not operated); `key`, the short name (`e.` and six characters) its state keys need where the id, or the id and an attribute a screen shows (`entity_picture`, `media_title`), would pass 32 characters; `lacks`, the domain's controls this entity does not have; `choices`, the words per control. A player's sources carry names people gave, so without the consent to share names `source` is in `lacks`.
- `panels`: `[{board: "480x320", dpi, shape, paper?, name?, area?}]`, `name` and `area` only where the consent shares names and areas; never a panel's id.

A lock, a valve, a garage door and any other way into the home asks on the panel at every use (HA-103), as from every screen of the home; it is told only where the person shares its safety group. An alarm system and a siren have no `verb`. A slider's or a drag's own key is bound to the attribute its control sets when the screen is kept, so it follows the entity.

### Reading a screen and asking to save it (HA-146, HA-148, HA-149)

A connection made through the account has consent `{all: true}`: every entity and every screen is read, nothing is
controlled. The relay's `screens.read` `{link_id, name?}` answers the screen names, or for one name its document, what
each value shows and the current values, never actions or templates. A connection with a picked list answers
`reconnect_needed`. `history.add` with `screen` (the name read) and `save: {name}` marks the version with a save request
and notifies; no relay call writes a screen.

A screen the website or Assist drew and put on a panel is unconfirmed (HA-147): its taps fire
`lumilang_assistant_emit` until the person presses *Keep* on its panel (`panels/keep_screen`) or keeps it as a screen.

### Claiming what an assistant made (HA-82)

Admin-only websocket commands turn an assistant's work into a screen file pair (`<name>.lumi.json` plus a sidecar `<name>.lumi.yaml` with `bindings`, `actions`, `state` and a `claim` pin), as a store install writes them. It is never a tile design and can no longer be edited in the tile editor. Only documents and the sidecar are copied; any other file in a pad, a generator's source included, is never fetched, written, imported or run (SEC-18).

- `lumilang/claim/review` with one of `{entry_id}` (a history entry's document, with what Home Assistant compiles for the design it started from), `{link_id}` (the live pad of an open link: `pad.summary`, then `pad.pull` per file in chunks, each file's sha256 checked) or `{url}` (a pasted claim URL of a session that had no link). Nothing is written. It answers `{claim_id, source, name, pads: [{pages, sidecar, diff, introduced, controls, calls, not_allowed, needs_entity, findings, errors, warnings, skipped, problems}], existing, blocked}`: `same` says that `existing` is the screen this began from, not only one of its name, `named` is false where no design or screen gives the name, `diff` is the new pad against the origin design's current compile (null without one), `introduced` the entities the assistant added with the HA-33 check's verdict, `controls` what the screen will operate (`[{entity_id, name, controls}]`, the services its design's own actions call among them), `calls` the rest of what those actions do (`[{action, aim}]`, `aim` the fields as written, a code hidden), `not_allowed` the controls it names that mean nothing now and stay refused (`[{entity_id, control, problem}]`, `problem` `unknown_entity`, `not_offered` or `composed`: its name is put together from a value), `needs_entity` the state keys bound to nothing (saved with sample or empty state; there is no mapping yet). The bytes are kept in memory for 15 minutes.
- `lumilang/claim/apply` with `{claim_id, mode: "new" | "replace", name?}`. `new` picks a free name; `replace` overwrites only the pairs the review named in `existing`, which an earlier claim wrote (never a hand-made or store file); it is refused (`changed`) where `name` is another screen's, or a pair was changed or removed since the review. The old pair stays among the screen's earlier versions (`screens/edit`) and for `claim/undo {stem}`. A page per file: `<name>.lumi.json`, `<name>-<slug>.lumi.json`. Then the pad is handed over: `pad.done` with the latest sha256 of each pad (a link; the cloud deletes the pads and ends the link) or `POST /v1/relay/claims/redeem` `{token, ack: [{pad_id, sha256}]}` (the cloud deletes the pad and spends the token). Answer `{files, folder, undo, handed_over}`; `handed_over` is false when the files were written but the cloud could not be told.
- A claim URL is accepted only as `<Cloud address>/claim/<token>`: the configured address's host and port, https unless the configured address is http, no user, query or fragment. The redemption goes to the configured address, with the account's token, and follows no redirect. A token already claimed, expired or unknown answers 404 alike (`claim_unknown`).

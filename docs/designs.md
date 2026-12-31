# Designs, themes and the screen editor

[Back to the README](../README.md)

The sidebar's **Displays** page (admins) lists designs and panels. A design is a screen made for a board, before any
panel exists: drag devices, scripts and scenes onto the panel, click a tile to set its size, what it shows, what a tap
or hold does and how it looks, and *Try it* to use it as on a panel (it asks once whether taps may control your real devices; until then a tap is only named). *Compare boards* shows it on every board; saving updates
the panels that show it. The page's design is `docs/ux/`.

A design is a name, the board it is laid out for (or none yet), its room, and pages of tiles; a tile may also carry
`hold`, `features` (what a light shows) and `while` (looks, UI-66). Designs live in
`.storage/lumilang.designs` and need no panel. A panel showing a design gets each save, and its *Active screen*
select lists designs by name. A design's theme (and a panel's, on its page in Displays) is HA's (followed live),
light, dark, the panel's own, or a custom theme: *Themes* in the editor builds one from a single colour, a style
(Hearth, Instrument, Lumen, Enamel, Signal, Lantern) and a brightness (dark, light, night, or a light and a dark
variant that follow the sun, as HA's own mode does), or from **Random**; each colour can be changed, and the editor
says which the panel would move for contrast and to what. The editor computes every message with lumilang-tools'
`lumilang-theme` (vendored, pinned by `scripts/lumilang_theme.py`; a theme derived with an older pin is derived again when
the Displays page loads), and the integration checks it against the panel's contract and sends it. A panel whose
system names its own colour tokens (`contract.colors` in its `up/lumilang/theme` report, or `theme_contract.colors` in
its announce) is sent exactly those; one that names none gets lumilang-theme's. Only colour panels show a theme's colours.

What a tile draws follows the device: a fan its speed bar (in its speed steps), a thermostat its setpoint and a sheet
of its modes, a water heater its temperature and operation modes, a humidifier its target, a valve its position when
it can be set to one, an alarm panel its code keys, and a media player its keys, with the volume on its 2x2 tile.
*Shows* lists only the parts a tile can leave out, such as a light's brightness and colour, a forecast or a history.

### Themes in YAML
Like HA's `frontend: themes:`, themes can be registered in `configuration.yaml` (or a file or folder it includes) and
are listed and picked like the editor's, read-only (*Duplicate* to change one); `lumilang.reload_themes` reads them
again. Keyed by name: a `seed`, an optional `direction` (else the panel's own) and `mode` (`dark` by default, `light`,
`night`), and `colors` overriding tokens, or a `dark:` and a `light:` each with those:
```yaml
lumilang:
  themes:
    Harbour:
      seed: "#03a9f4"
      direction: lumen
      mode: light
      colors: {accent: "#0055aa"}
    Day and night:
      dark: {seed: "#c9743a"}
      light: {seed: "#c9743a", colors: {bg: "#fafafa"}}
# or: lumilang: {themes: !include_dir_merge_named lumilang_themes}
```
Until the editor has derived one (the first Displays page load after a change), a panel is sent its seed, mode and
colours over the panel's own direction.

### Board names and the install page
The install dialog opens https://lumilang.ai/install/ and asks for nothing: that page lists every board it can install, searches them and identifies a
blank one from its own fingerprint. A panel's electrical fingerprint is not read here. The identification service, which
Home Assistant asks only to delete records an earlier release sent, is the linked account's; with no account linked
nothing is asked. A local one (for tests) is set with
```yaml
lumilang:
  identify_url: http://127.0.0.1:8080
```
An install link (made over the websocket API only) opens the same page; `install_page:` under `lumilang:` names another page (a local build).

The editor's websocket API (designs, compile with the placed layout and findings, boards,
panels, Try it) and the install link's contract are in [docs/api.md](api.md).

The page is built from `frontend/` (Preact, pinned exact) into `custom_components/lumilang/frontend/displays.js`,
which is committed; CI rebuilds it and fails on any difference.
```sh
cd frontend && npm ci --include=dev && npm run check && npm test && npm run build
npm run dev   # the page on a test house with a mock API: ?seed ?dark ?lang=de
```

## Imported screens

A screen imported from a file, or kept from an assistant, stays a LumiLang file in `lumilang/screens/`; *Edit* on its
card or on its panel changes that file (`screen_edit.py`). A change is spliced into the JSON or XML text
(`screen_text.py`), so keys the editor does not know, comments in XML and the layout stay as written. An added device
gets its value and its allowed button in the sidecar, as *Connect a screen* keeps them. Each save, and each connect
over an existing file, first keeps the pair in `lumilang/screens/.history/<file>/` (the newest 20). Store designs are
pinned to their version and are not edited.

### What a design file says about itself
A design made elsewhere names no device of yours; *Connect a design* asks which of them fill it. Two members at the top
of the file, both optional, make that easier. They are notes for the person who connects the design: a panel is never sent
them, and a LumiLang version that does not know them ignores them.
```json
{"lumilang": 1, "id": "printer", "root": {},
 "_start": {"nozzle": 219, "job": "Gear case", "page": 0},
 "_parts": [
   {"key": "nozzle", "name": "Nozzle", "description": "Temperature now", "group": "Heating"},
   {"key": "print.pause", "name": "Pause"}]}
```
- `_start`: the value each key starts with: a number, true or false, or a text of up to 200 characters. The preview shows
  it until a device is connected; a panel gets only what the design keeps itself (such as its page) from it.
- `_parts`: what a value or a button is. `key` is the name in the design (a button's with its dot); `name` holds up to 80
  characters, `description` 160, `group` 40. A lock, an alarm or a door is never connected by a name alone.

A wrong entry is skipped, and the design still opens. Files with `_needs` work as before.

<p align="center">
  <a href="https://lumilang.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/lumilang/.github/main/profile/images/logo-dark.svg">
      <img src="https://raw.githubusercontent.com/lumilang/.github/main/profile/images/logo-light.svg" width="320" alt="LumiLang">
    </picture>
  </a>
</p>

<h1 align="center">LumiLang for Home Assistant</h1>

<p align="center">Put your Home Assistant devices on small touch screens that LumiLang draws.</p>

<p align="center"><a href="https://lumilang.ai">lumilang.ai</a> · <a href="https://lumilang.ai/docs/">Docs</a> · <a href="https://github.com/lumilang/lumilang-engine">Engine</a> · <a href="https://github.com/lumilang/lumilang-tools">Tools</a> · <a href="https://github.com/lumilang/lumilang-interfaces">Interfaces</a> · <strong>Home Assistant</strong></p>

<p align="center">
  <a href="https://lumilang.ai/home-assistant/"><img src="https://raw.githubusercontent.com/lumilang/.github/main/profile/images/home-assistant.png" width="480" alt="A panel made by the Home Assistant integration: the living room light at 60 %, the heating set to 21 degrees and a blind open at 70 %."></a>
</p>

<p align="center">Tap the picture to try the panel in your browser.</p>

LumiLang puts your Home Assistant devices on small touch screens: a panel on the wall, built on the ESP32 or another
32-bit embedded processor, or a browser tab. **This is an early preview.** Installing it and adding a panel is tested on
every change with a simulated panel, not yet with a real board. The store of ready-made screens is not open yet, and
letting your own AI design screens needs settings this guide does not cover. If you want something finished, wait for a
later release.

You pick which devices a screen shows; the panel draws them, follows their states as they change, and a tap on the panel
switches the light, opens the blind or sets the thermostat in Home Assistant. Swipe for more pages.

(Auf Deutsch: [docs/local-setup.de.md](docs/local-setup.de.md).)

## What you need
- Home Assistant 2026.2 or newer, on your home network. No MQTT broker and no add-on: LumiLang brings its own.
- For a real panel: a supported touch board, a USB data cable, and a computer with Chrome or Edge.
  [lumilang.ai/install](https://lumilang.ai/install/) lists the boards. To look around first, a browser tab can be the panel.
- No LumiLang account and no cloud service: everything runs in your home.

## Install
### 1. Get LumiLang into Home Assistant
**Home Assistant 2026.11 or newer** has a Marketplace. It asks once for a GitHub account, which is free.
1. *Settings → Marketplace*. The first time, tick *I understand the risks and agree*.
2. *Add from link*, paste `https://github.com/lumilang/lumilang-homeassistant`, then *Add*.
3. Connect GitHub if it asks: it shows a code to enter at `github.com/login/device`.
4. Install *LumiLang*, then restart Home Assistant if it asks you to.

**Older versions** do not include a store for integrations like this one. If you already added
[HACS](https://hacs.xyz) yourself: *HACS → ⋮ → Custom repositories*, add the same address as *Integration*, download
*LumiLang* and restart. HACS is optional; the next part works without it.

### Without the Marketplace
This works on every version and needs no account. It takes a terminal inside Home Assistant:
- Home Assistant OS: *Settings → Apps* (*Add-ons* in older versions), install **Terminal & SSH** from the official
  store, start it and open it.
- Home Assistant Container: `docker exec -it homeassistant bash`, with your container's name.

Then paste this, and restart with *Settings → System → ⋮ → Restart Home Assistant*:
```sh
cd /config
wget -O lumilang.zip https://github.com/lumilang/lumilang-homeassistant/releases/latest/download/lumilang.zip
mkdir -p custom_components/lumilang
unzip -o lumilang.zip -d custom_components/lumilang
rm lumilang.zip
```

### 2. Set it up
1. *Settings → Devices & services → Add integration*, search for **LumiLang** and choose it. A restart alone does not
   add it.
2. A dialog offers ways to add a panel.
   - Version 0.3.0: choose *ESP board*, then *LumiLang's own broker in Home Assistant*, then *Submit*. Panels talk to
     Home Assistant through it. If you already use an MQTT broker with Home Assistant, choose *Home Assistant's MQTT
     broker* instead. Until the first panel is added, restarting Home Assistant removes *Displays* again; then repeat
     this part.
   - Later versions: there is no broker to choose; close the dialog.

**Displays** is now in the sidebar. *Displays → Panels* names the version you have at the bottom.

### 3. Add a panel
Without a board: *Displays → Use this browser as a panel*. The tab is a panel for as long as it stays open.

With a board:
1. Open [lumilang.ai/install](https://lumilang.ai/install/) in Chrome or Edge on a computer, plug the board in by USB
   and follow the page. It puts LumiLang on the board and the board on your Wi-Fi; there is nothing to download.
2. The panel looks for Home Assistant on your network and shows a six-digit code. If it lists your home first, tap it.
3. In Home Assistant, *Settings → Devices & services* shows the new panel as a card. Press *Add*, enter the code and pick
   the panel's room. If the code was wrong or you closed the dialog, enter the one the panel shows now. Versions after
   0.3.0 also list the panel under *Displays → Panels*, *Waiting to be added*.
4. *Displays → Panels* shows it as **Online**, and it draws its first screen. Tap a tile: the device follows in Home
   Assistant, and a change in Home Assistant shows on the panel within a second or two.

![Displays → Panels with a panel online](docs/images/panels-online.png)

A separate broker for the panels: *Add integration → LumiLang → A panel on a LumiLang broker* (in 0.3.0: *ESP board → A
LumiLang broker*), with an account that reads `disp/+/up/#` and `disp/+/dn/#` and writes `disp/+/dn/#`. More on brokers,
ports and what can go wrong: [docs/local-setup.md](docs/local-setup.md).

## The first screen
A new panel shows its room's devices, a page per room, as tiles: lights and switches toggle with a tap, a thermostat
or a blind opens a sheet with its controls. To make your own: *Displays → Add a display*, drag devices onto the panel,
save, then *Change design* on the panel.

[![A panel showing its first screen](docs/images/first-screen.png)](https://lumilang.ai/home-assistant/)

Every step, what you see when it goes wrong and what to do next: [docs/user-journeys.md](docs/user-journeys.md).

## When something is wrong
- **The panel says Offline.** It has not been heard from: check its power and Wi-Fi. Offline comes first on its
  row, before any open repair, since nothing else can be fixed while it is away.
- **After Home Assistant restarts, a swipe or a tap does nothing.** Fixed in this version: the panel keeps working
  through a restart. If you still see it, update the integration.
- **After the broker restarts, the panel shows old states.** Fixed in this version: Home Assistant sends the screen
  and its states again once the broker is back, usually within half a minute (the broker connection's retry time).
  A broker that lost everything it kept gets the whole screen again.
- **The Wi-Fi dropped for a while.** The panel reconnects by itself and shows the current states; nothing to do.
- **Restart or Identify on the panel's page says it did not answer.** The panel is offline; an answer that comes at
  once is no longer missed.
- **A repair says the panel adjusted the theme's colours.** It opens only for a change you could see; a tiny shift
  opens none.
- **You removed a panel and want it back.** Removing it clears its screen from the broker, so it shows its own
  "add me" screen; it then appears under *Waiting to be added* again.

Each panel is a device with *Online*, *Screen*, *Last render*, an *Emit* event entity and, if it
reports one, *Brightness*; *Firmware*, *Free heap* and *Last restart* follow its `up/health` and are
unavailable while it is offline. What a panel measures becomes one entity each, only on a panel that sends it: *Temperature*, *Humidity*, *Air pressure*,
*Carbon dioxide*, *VOC index*, *Illuminance* or *Light level*, *Presence*, *Distance to person*, *Moving*, *Orientation*, *Battery*, *Charging*, *USB power* and
*Charger fault*; *Battery voltage* and *Battery current* are there but disabled until you enable them on the device page. A second sensor of one kind is
*Temperature 2*. *Configure* puts a starter screen on it (room lights, climate, media)
bound to the entities you pick.

## `lumilang.show`
```yaml
action: lumilang.show
data:
  device_id: <panel device>
  document: <LumiLang JSON object, JSON text, or LumiLang XML>
  bindings:                 # state key -> where its value comes from
    temp: sensor.outside_temperature            # the entity's state
    level: light.kitchen.brightness             # an attribute
    label: "{{ states('sensor.t') | round(1) }} °C"   # a template
    on: {entity_id: light.kitchen, map: {"on": 1, "off": 0}, default: 0}
    cam: {camera: camera.door, width: 240, height: 135}   # a short-lived link to its frame
  actions:                  # emit verb -> an action sequence (value, from, verb, state are variables), or a call (docs/api.md)
    lamp.set:
      - action: "light.turn_{{ 'on' if (value | float(0)) > 0 else 'off' }}"
        target: {entity_id: light.kitchen}
  wait: true                # wait for the panel's render report; fail if it refused
```
A bound entity's change is sent as a live `dn/lumilang/patch` (changes within 100 ms are folded
into one) and the retained `dn/lumilang/state` is republished. Documents are checked for what every
panel refuses (version, id, root, node types, duplicate ids, swipe directions); the rest is the
panel's render report, returned by `wait`/`return_response` and shown by *Last render*. The
full `lumilangcheck` is JavaScript and needs the panel's manifest, so it stays in LumiLang.
Every emit also fires `lumilang_emit` (`device_id`, `panel_id`, `verb`, `doc`, `value`, `from`); a tap whose action hands over a code carries no `value`.
`lumilang.clear` takes HA's screen off a panel. `lumilang.page` switches a spec screen to `next`, `prev` or a page number; `lumilang.patch` sets state keys on what is shown.
`lumilang.alert` puts `title`, `text`, `icon`, up to two `buttons`, a `camera` picture, a `flash` and a `timeout` (s, default 60) over whatever is shown, on the panels, areas, floors or labels it targets (`device_id: all`: every panel). A pressed button fires `lumilang_emit` with verb `alert.<action>` (a button without `action` uses its title as a slug); an alert without buttons has *OK*, and a tap beside it dismisses it too (`alert.dismissed`). However it ends, `lumilang_alert_ended` fires with `device_id`, `panel_id`, `title`, `reason` (`ok`: OK, the first button or a tap beside it; `button2`; `timeout`; `replaced`: a newer alert, or a screen with no room for it) and the button's `action`; each panel's device has *Alert ended* triggers for the same. The screen underneath is left as it was and a screen rebuilt meanwhile carries the alert; on a panel HA shows nothing on, its placeholder returns after it. An HA restart puts the alert back for the rest of its timeout, or takes it off when that has passed. On a glass under 60 mm or a round one the alert takes the whole screen (a round one without the icon and the picture, which a small one also drops when it has no room); a panel without touch gets no buttons and goes after its timeout; e-paper does not flash. Each panel also has a `notify` entity (*Alert*): `notify.send_message` shows the message under its title, or as the title.
A camera binding's value is a link to the snapshot, rotated every minute and ended 90 s after it is issued. A panel
adds the box it draws and the format it decodes (`?w=320&h=240&fmt=raw|jpeg`; each side 1 to 2048, at most
1,048,576 pixels, else 400); without them it gets the binding's size as raw. `raw` is one LVGL RGB565 image, `jpeg`
a baseline 4:2:0 JPEG at quality 75. Panels asking for the same camera at the same size share one fetch, made when
someone asks, as often as the source bears (at most every four times the last fetch took, or the binding's `pace` in
seconds where it asks for a slower picture). Every answer has an ETag; a panel that sends the newest one in
`If-None-Match` waits up to a second for the next frame, then gets a 304 whose `Retry-After` says when to ask again. The link is https when HA has it; otherwise a repair issue
recommends HTTPS.

## `lumilang.cycle`
```yaml
action: lumilang.cycle
data:
  device_id: <e-paper panel device>
  minutes: 15                   # per screen; slots start on the clock, so 15 is the quarter hours
  screens:                      # slot number modulo this list picks the screen
    - {type: weather, entity_id: weather.home}
    - type: calendar            # the next day with events of a calendar, beside the weather
      entity_id: calendar.family
      icons: {Restmüll: sack, Papier: bundle}   # a keyword of an event's title -> bin, bundle, box or sack; else a leaf
      weather: weather.garden   # optional
```
The turn is made by Home Assistant's clock, not by a wake: a panel that sleeps finds the slot's screen waiting. `screens: []` ends it. A calendar screen reads `calendar.get_events` at each slot, today and the 60 days after it, and shows only what the calendar holds.

## Automations

Each panel has a device trigger per entity tile on its screen (*light.kitchen tile used*, stable when tiles move) and per other verb its document sends, and a `select` of its screens (*Room*, *Configured screen*). The device also has *Page* (a `select` of the shown screen's pages by title, so an automation can open one), *Restart* (the firmware's `RESTART` on `dn/ctrl`; a refusal or no answer is an error, never silence) and *Identify* (the whole glass flashes with the panel's name for about 10 s; HA draws it, as the firmware has no identify verb). A panel that reports its rotation on `up/device` also has *Rotation* (0°, 90°, 180°, 270°) and, if it lists its methods, a configuration select *Rotation method* (only the ones it lists: automatic, display controller, processor). Both show what the panel reports, never what was asked: a choice sends `ROTATE`, the panel shows its corner test and puts the turn back unless the glass confirms it, and until then both say `confirmation: pending` (then `confirmed` or `reverted`). A reverted turn is a Repairs issue (*not confirmed on the panel*); an offline panel is unavailable and a panel that does not answer is an error. `MADCTL` is a glass-test command, not an entity: with the panel on Home Assistant's own broker, call `mqtt.publish` with topic `disp/<id>/dn/ctrl`, payload `MADCTL a0` (one byte in hex) and no retain, and read `@@MADCTL {"sent":"0xa0","result":"ESP_OK"}` on `disp/<id>/up/ctrl`; it writes the controller's register 0x36 raw and leaves the reported rotation as it was. Three blueprints are in `blueprints/automation/lumilang/`: a panel button runs a scene, motion wakes a panel's backlight, and a doorbell alerts panels (with a camera picture and a flash if picked, and Open unlocking a lock, if one is picked).

## What each device kind can do

A tile reads its entity as Home Assistant's own card does: in HA's words for the state, *Unavailable* or *Unknown* when the entity is, and *Entity not available* when it no longer exists. A control is drawn only where the entity supports the whole job (its `supported_features`); otherwise the tile is read-only or only toggles.

| Kind | On the tile |
|---|---|
| light | a tap toggles; dimmable: brightness bar; colour temperature or colour: a sheet of whites and hues |
| switch, input_boolean, siren, automation | a tap toggles |
| cover | a tap opens or closes, and stops it while it moves; position and tilt bars where the cover can set them |
| valve | as a cover: open, close, stop, and a position bar where it can set one |
| fan | a tap toggles; a speed bar that snaps to its speeds, off at the left end |
| humidifier | a tap toggles; a target-humidity bar within its range |
| climate, water_heater | target − and +, the mode (HVAC or operation) in a sheet |
| media_player | play/pause, previous, next; volume on a 2x2 tile |
| lock | a tap locks; unlocking has its own sheet; *Open* where the lock opens its latch; each use is then [confirmed](#what-asks-before-it-acts) |
| alarm_control_panel | arm and disarm keys, a keypad when it needs a code |
| select, input_select | the option in HA's words, a sheet to pick one |
| number, input_number | a bar within its range; the value at its step's decimals |
| vacuum, timer | start/pause and their other keys |
| scene, script, button, input_button | a tap runs it |
| sensor, binary_sensor, person, camera and the rest | the reading; a huge or tiny number keeps its unit (*123.5 TWh*) |

Not yet on the tile: volume on a 2x1 media tile, and a light's own colour on its icon.

### What asks before it acts

A tap on a panel acts at once: there is no list of allowed devices. What opens the home is different. Before a tap uses a lock, an alarm system, a valve, a garage door, window, door or gate, or a cover whose kind Home Assistant does not know, Home Assistant shows its own question on that panel, naming the device and the action, with *Cancel* and one key that lets it. This holds for every screen, whoever made it, and at every use; closing and locking ask too.

- The question ends after 20 seconds, when Home Assistant or the panel restarts, or when an alert comes. Nothing has run then, and the next tap asks again. One yes counts for that one panel, device and action, and nothing of it is stored.
- Only a press on the panel's own glass counts. For 40 seconds after a touch sent to the panel from afar no press opens anything, and a panel that reaches Home Assistant from outside the home network, or through Home Assistant Cloud, opens nothing. If your panels use an MQTT server, its address has to be in the home network.
- A blind, shutter, shade, curtain, awning or damper does not ask. A cover without a kind does, until you set *Show as* in its settings in Home Assistant.
- A script, an automation, a scene, a group or a button asks when Home Assistant can see that it uses such a device. **Where it cannot see that, the tap acts at once**: a script that sends an event or a command, a sentence handed to Assist, or a plain switch wired to a gate. Mark such a device under *Configure → Ask every time*; the mark adds a question and never removes one. The same goes for an automation of your own that listens to a panel's `lumilang_emit` event or triggers: it is yours, and it is not asked about.

## Screen files

Screens can live in `/config/lumilang/screens/`: `name.yaml` is a spec (JSON Schema: `schema/screen.schema.json`, regenerated by `python scripts/screen_schema.py`), `name.lumi.json` or `name.lumi.xml` is a LumiLang document with an optional `name.lumi.yaml` sidecar (`bindings`, `actions`, `state`). Each file is offered in the panel's *Active screen* select; a panel showing one gets each save within about a second. A save that does not load raises a repair and the last good version stays up.

## Use your own AI

Any Assist conversation agent you already have (Anthropic, OpenAI, Google Gemini, OpenRouter, Ollama, …, each with
your own key) can design screens. Home Assistant's built-in agent cannot: it has no model.

1. Add the agent's integration with your key (*Settings → Devices & services*), if you have none yet.
2. In the agent's options, under *Control Home Assistant*, turn on **LumiLang** (next to *Assist*, if you want
   it to control your home as well).
3. Pick that agent in an assistant (*Settings → Voice assistants*) and open Assist.
4. Optional, for pictures: set a **LumiLang MCP server** under any panel's *Configure → Design with Assist*, such as
   `https://lumilang.ai/mcp/anonymous` (the integration has no MCP sign-in, `/mcp` asks for one); it is one setting for every panel. That page and the panel's diagnostics name the agents that have LumiLang on.

Then ask, e.g. "make the kitchen panel a screen with the four lights" or "show my energy flow on the living room
panel". Your key stays in that integration; LumiLang stores none.

The agent gets seven tools: `list_panels` (id, room, glass), `list_entities` (only what is exposed under *Settings →
Voice assistants → Expose*), `get_screen`, `guide` (the LumiLang guide, from the LumiLang MCP server), `render_document`,
`apply_screen` and `revert_screen`. It designs a spec (the panel's own tiles) or, for a free design, a LumiLang document.
`render_document` checks the design for the panel's glass and draws it with live values; each picture is a link
(`/api/lumilang/ai_render/…png`, the link its own credential, kept an hour) that the agent shows in the chat.
Without a LumiLang MCP server, designs are checked here (structure, widget budget, spec compile) and nothing is drawn.

A screen may only show and control exposed entities, in a render as on the panel; bindings take no templates, and an
action is one `domain.service` on entities of that domain. An energy tile reads the sensors in HA's Energy settings,
so those must be exposed too. A room screen (`area`) leaves out the room's unexposed entities, now and at every
recompile, and `apply_screen` lists what it skipped. `apply_screen` replaces the panel's screen at once, as Assist's
own tools act; `revert_screen` or the panel's *Revert last AI change* button puts back the screen it replaced (one
step, kept across restarts).

## Topics
| topic | dir | retained | payload |
|---|---|---|---|
| `disp/<id>/up/announce` | panel→HA | yes | `{"v":1,"id","name","model","board","manufacturer","fw","lumilang":1,"remote":true,"display":{"w","h","dpi","shape","touch","color"},"features":[...],"brightness":bool}` |
| `disp/<id>/up/status` | panel→HA | yes | `online`, and `offline` as the MQTT last will |
| `disp/<id>/up/health` | panel→HA | yes | mqtt-link's health; a live one counts as online while no `up/status` exists |
| `disp/<id>/up/env` | panel→HA | yes | `{"temp_c":22.41,"rh":41.20}`: what the panel measures now; `custom_components/lumilang/readings.py` lists every key with its entity, and `<key>_2` to `_4` are further sensors of that kind |
| `disp/<id>/up/power` | panel→HA | yes | how a panel sleeps and what woke it, with its battery in `batt` (`mv`, `pct`, `ma`, `chg`, `ext`, `fault`); a sleeping panel sends the battery only every few wakes, and Home Assistant keeps the last |
| `disp/<id>/up/brightness` / `dn/brightness` | both | up: yes | `0`..`100` |
| `disp/<id>/up/lumilang/emit`, `up/lumilang/report` | panel→HA | report: yes | lumilang-remote's, unchanged |
| `disp/<id>/dn/lumilang/doc`, `state`, `patch` | HA→panel | doc, state: yes | lumilang-remote's, unchanged |
| `disp/<id>/dn/ctrl` / `up/ctrl` | both | no | one control line and its `@@` replies (LumiLang's `panel/CONTROL.md`); HA sends `#<tag> RESTART <id>` and `#<tag> ROTATE …` (the *Rotation* selects); `MADCTL` is for the glass test, below |
| `disp/<id>/up/device` | panel→HA | yes | what the panel is made of; `display.rotation`, `rotate_by`, `rotate_set` and `rotate_modes` are the *Rotation* selects' report (HW-70, DEV-28) |
| `disp/<id>/up/setup` | panel→HA | no | the verdict of a board-settings trial on images that report one (`{"t":"setup","confirmed":true}` or `"reverted":true`), read only while a remote turn is on trial (DEV-29) |
| `disp/<id>/dn/config/time` | HA→panel | yes | `{"tz":"Europe/Berlin","posix":"CET-1CEST,M3.5.0,M10.5.0/3"}`: HA's time zone, sent when a panel starts and when the zone changes; the panel's own clock ticks, HA never sends a time (HA-40) |

### A panel that moved from `admin` to its ident id
A panel is one device under the `id` it announces. On a broker that grants it, that is its ident id (DEV-35), not the account name. The old entry stays under `admin` with a panel that no longer answers there; nothing is renamed, because panels that shared the account cannot be told apart from the entry. Per panel: add the panel under its ident id (Displays, Panels), then delete the `admin` entry once its last panel has moved.

## Virtual panels
A browser is a panel through HA's websocket API, authenticated by its HA session; no broker is involved. An admin may be
any virtual panel and mirror any panel. A user who is not an admin (a wall tablet's kiosk user) may be a virtual panel
no other such user has been, which is then theirs, ask its renderer (`virtual/bundle`) and mirror it, and nothing else:
any other id is `unauthorized`. Removing the panel frees it.
| command | fields | does |
|---|---|---|
| `lumilang/virtual/connect` | `panel_id` | subscription: events `{"leaf","payload","retain"}` for `disp/<id>/dn/#`, retained first; a newer connect for the id sends the older one `{"end":"replaced"}`; closing it publishes `up/status` `offline`. Refused for any id but one HA issued (`v` + 8 digits, from *Add a panel → Virtual panel*), and for one a board announced |
| `lumilang/virtual/publish` | `panel_id`, `leaf` (an `up/` leaf above), `payload`, `retain` | only for an id this connection holds; `up/announce` must carry `"virtual": true` |
| `lumilang/virtual/mirror` | `panel_id` | subscription (an admin; any other user only their own virtual panel): any configured panel's `dn/` events, read-only, and `{"status": {online, since, screen, source, app}}` at once and on each change; a broker that serves no `dn/` within 3 s (an ACL without read) gets `source: "integration"` and HA's own last `dn/` messages instead. Errors `not_added`, `not_loaded` |

The sidebar's **Displays** page, `/lumilang?panel=<id>` (the link *Add a panel → Virtual panel* gives), makes
the browser that panel at its window's size, and `?mirror=<id>` shows a live view of any panel. Without either it is
the Displays home and screen editor (below). The dashboard card `custom:lumilang-card` is this browser as a panel
(`panel_id:`, else the remembered id) or a live view of any panel (`mirror: <panel id>`). Both run LumiLang's
own renderer, which the integration ships in `custom_components/lumilang/vendor/virtual-panel.tgz`: HA checks its
sha256 and each file against its `bundle.json`, unpacks it into `.storage/lumilang_virtual_panel/` and serves it
itself, so a browser panel needs no internet.

## Account link (optional)
Home Assistant works fully without an account. *Add integration → LumiLang → Link a LumiLang account* asks
for the account service's address (`https://lumilang.ai` unless you type another), shows a code
and a link, and finishes once the code is approved in a browser (OAuth device grant, client
`df-ha`, no secret). The tokens live in that config entry, the refresh token rotates on use, and the Displays → Panels
page says *Signed in as NAME* with *Unlink*, which revokes the grant. A refused refresh asks to link again under
Settings → Devices & services; an unreachable service changes nothing else. Endpoints come from the service's discovery document
but are always dialled at the address given, so a Home Assistant inside a cluster may use the service's in-cluster plain HTTP address.

## Displays: designs and the screen editor
The sidebar's **Displays** page (admins) lists designs and panels. A design is a screen made for a board, before any
panel exists: drag devices, scripts and scenes onto the panel, click a tile to set its size, what it shows, what a tap
or hold does and how it looks, and *Try it* to use it as on a panel (what a tap would run on Home Assistant is named, not run). *Compare boards* shows it on every board; saving updates
the panels that show it. The page's design is `docs/ux/`.

A design is a name, the board it is laid out for (or none yet), its room, and pages of tiles; a tile may also carry
`hold`, `features` (what a light shows) and `while` (looks, UI-66). Designs live in
`.storage/lumilang.designs` and need no panel. A panel showing a design gets each save, and its *Active screen*
select lists designs by name. A design's theme (and a panel's, under *Configure → Display*) is HA's (followed live),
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
panels, Try it) and the install link's contract are in [docs/api.md](docs/api.md).

The page is built from `frontend/` (Preact, pinned exact) into `custom_components/lumilang/frontend/displays.js`,
which is committed; CI rebuilds it and fails on any difference.
```sh
cd frontend && npm ci --include=dev && npm run check && npm test && npm run build
npm run dev   # the page on a test house with a mock API: ?seed ?dark ?lang=de
```

## Removing the integration
*Settings → Devices & services → LumiLang*: remove each panel (its broker login made by *Add a panel* goes with
it, and a WebSocket link's secret is forgotten), and the account link if there is one, which revokes the grant. Then
remove the integration in HACS, or delete `custom_components/lumilang`, and restart Home Assistant. What the
panels show stays retained on their broker until something else is sent; designs and assistant history stay in
`.storage/lumilang*` until you delete those files.

## How the repositories fit together

A document says what a screen shows. The tools check it, the engine draws it, and a server such as the Home
Assistant integration sends it to a panel together with the values it shows.

| Repository | What it holds |
|---|---|
| [lumilang-engine](https://github.com/lumilang/lumilang-engine) | The LumiLang language and the engine that draws it. |
| [lumilang-tools](https://github.com/lumilang/lumilang-tools) | The document checker, the formatter and the editor support. |
| [lumilang-interfaces](https://github.com/lumilang/lumilang-interfaces) | The contracts the repositories share: requirements, ids and test vectors. |
| [lumilang-homeassistant](https://github.com/lumilang/lumilang-homeassistant) | LumiLang for Home Assistant: your devices on LumiLang screens. |
| [.github](https://github.com/lumilang/.github) | Shared workflows, the contributor agreement and the organisation profile. |

The engine, the tools and the Home Assistant integration each hold lumilang-interfaces as a submodule; the engine
also holds lumilang-tools. The [organisation page](https://github.com/lumilang)
says what is not public yet.

## Development
```sh
uv venv -p 3.14 && uv pip install -r tests/requirements/ha-2026.9.txt ruff==0.16.9
pytest && ruff check . && ruff format --check .
python scripts/panel_emulator.py <panel-id> --render-harness <LumiLang engine checkout>/lumilang/render_harness/build/render_harness
```
`scripts/lumilang_theme.py --check` (CI) holds `frontend/src/vendor/lumilang-theme` to lumilang-tools' pinned commit; `--from <lumilang-tools checkout> --commit <sha>` refreshes it and the pin, then `node scripts/custom_theme_cases.mjs > tests/fixtures/custom_themes.json`.
The integration ships the panel renderer, the `ha` and `std` libraries and `write-out.js` (lumilang-tools' write-out of a document for a panel) in `custom_components/lumilang/vendor`, so the editor draws offline. `scripts/lumilang_build.sh FIRMWARE OUT` builds them from the panel firmware commit `deps/lumilang.json` names; `scripts/vp_pin_check.py OUT` and `scripts/lib_pin_check.py OUT` (CI) fail unless the shipped copies are that build (`--refresh OUT` copies a new build in after a pin move).
`scripts/panel_emulator.py` acts as a panel (announce, last will, report, patches, taps on stdin).
`scripts/local_e2e.py prove` runs a real Home Assistant and the panel emulator (or, with `--firmware`, the firmware's esp32c3 image under QEMU) through first setup, an install link, a tap and both restarts.
`scripts/lan_e2e.py --panel EXE` pairs the firmware's own panel code (`python3 plugin/host/live_panel.py --out EXE` in a firmware checkout) with real Home Assistants: over HTTP, a pinned and a public certificate, on a real Mosquitto, and beside hostile clients.

Translations follow LumiLang's translation contract: English sources are `strings.json` (then `python scripts/i18n.py en` writes `translations/en.json`), `frontend/src/i18n/en.json` (ICU MessageFormat) and the virtual panel's `frontend/text.json`; code holds keys, errors are raised by key (`messages.py`). `i18n/` holds the glossary, translator notes and per-language review sidecars. `ANTHROPIC_API_KEY=… python scripts/translate.py de` fills missing or stale entries with Claude (`review: machine` until a person sets `reviewed`); `tests/test_i18n.py` checks parity, ICU, glossary, staleness and the hardcoded-string ratchet (`i18n/hardcoded_baseline.json`), `node frontend/perf/pseudo.mjs` the en-XA screens.
Errors and repairs follow LumiLang's `lumilang-tools/MESSAGES.md`; `tests/test_messages.py` holds `strings.json` to it, exceptions in `tests/message_exceptions.json` with a reason.
`tests/fixtures/xml_pairs.json.gz` holds LumiLang's documents as `lumilangxml.js` spells them in XML;
regenerate with `node scripts/xml_pairs.mjs <LumiLang engine checkout> | gzip -9n > tests/fixtures/xml_pairs.json.gz`.

## End-to-end tests
`scripts/from-zero.sh [pytest args]` is a stranger's first day (HA-106, `tests/from_zero`): the newest Home Assistant with
nothing in it, everything through its pages in a browser, the built zip installed by this README's own commands, and
`scripts/panel_emulator.py` as a panel on another address. It prints each fault still open as `KNOWN FAULT`. Without docker,
`E2E_BACKEND=native HASS_BIN=<venv>/bin/hass` runs it on this machine, on port 8123.

`scripts/e2e.sh [HA version...] [-- pytest args]` starts mosquitto and a pinned HA (every version in
`harness/stack.py`'s `HA_IMAGES` by default), onboards it headlessly, seeds `harness/config/`, and
runs `tests/e2e/`: `scripts/panel_emulator.py` announces, HA discovers it, and taps change HA's state.
`harness/config/custom_components/e2e_agent` is a stub conversation agent that calls the tools its message names;
with `E2E_LUMILANG_MCP=<url>/mcp` the render test also runs against a real LumiLang MCP server.
`harness/config/custom_components/fake_camera` gives `camera.fake_<name>` per line of `configuration.yaml`'s
`fake_camera:` list (still, changing, sizes, slow, flaky, unavailable, and generated scenes from its
`draw_scenes.py`); `fake_camera.set` changes one's scenario at runtime.
```sh
pip install -r harness/requirements.txt && scripts/e2e.sh 2026.9.4    # docker: no HA or token of your own
python harness/stack.py serve                                          # the same stack, kept up until Ctrl-C
```
Without docker, `E2E_BACKEND=native HASS_BIN=<venv>/bin/hass` runs `hass` (exactly that version) and
`mosquitto` directly; HA installs its integrations' requirements into that venv on the first start.
`tests/e2e/test_virtual_panel.py` runs the step 3-5 tests again against the browser panel in one headless Chrome
(`$E2E_CHROME`, else the system Chrome; natively, the venv also needs `home-assistant-frontend`).

### Store story on a stub stack
`scripts/store-e2e.sh [HA version]` plays the store user story (find, adopt with ports, install pinned, update, edit,
share private and unlisted, approve, open a share link, re-map, remove, unlink) on a stack of its own and tears it
down: `harness/hub.py` starts LumiLang's cloud server, which is not public (`FFA_DIR`,
its checkout, or `FFA_REF=<ref>` to clone it) with `IDP=stub` on a fresh,
migrated Postgres, random secrets and `STORE_CHANNEL=dev`; `harness/stack.py` starts HA natively with this checkout
installed by `scripts/install_into_config.sh`, its store and cloud addresses set to that hub only. The personas sign
in through the hub's stub form (any name and email; the hub refuses `IDP=stub` with `NODE_ENV=production`): Anna
(HA's linked account), Ben (author of the design with ports), Olive (`DEV_OFFICIAL_OWNER`, the listed designs); all
three are in `STORE_OPEN_ACCOUNTS` and approve their own releases on the store website. Results land in
`out/store-e2e/<time>/`: `results.md` (one row per step, the live run of 2026-10-13 beside it), `shots/`, `run.log`,
`ha.log`, `hub.log`. It needs `HASS_BIN` (a venv's `hass` at that version with `home-assistant-frontend` and
`harness/requirements.txt`; `E2E_PYTHON` is the Python that has them), `mosquitto`, PostgreSQL (`initdb` from
`PG_BIN`, else `/usr/lib/postgresql/*/bin`), node 24 (`NODE_BIN`) and Playwright's Chromium (or `E2E_CHROME`).
`.github/workflows/store-e2e.yml` runs it every night and by hand (`workflow_dispatch`,
the secret `LUMILANG_READ_TOKEN` of the environment `ci`); it is not a required check. Its public log shows each step's
verdict only and it uploads nothing, since the private server's output must not be published: run it locally to read a
failure.
```sh
FFA_DIR=path/to/cloud-server HASS_BIN=/opt/ha/bin/hass E2E_PYTHON=/opt/ha/bin/python scripts/store-e2e.sh 2026.9.4
```
`tests/store_e2e/staging_smoke.py` is the one check against the real identity provider: a staging sign-in and
one device link at a hub that uses it (`E2E_STAGING=1 STAGING_HUB=https://… STAGING_EMAIL=… STAGING_PASSWORD=…`).
Nothing runs it automatically; it needs a staging user with a password.

## Contributing
Pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report a security problem as [SECURITY.md](SECURITY.md) says.

## Licence
AGPL-3.0-only, see [LICENSE](LICENSE). [NOTICE](NOTICE) lists third-party parts and their licences. The licence does not
grant the LumiLang name or logo.

# Tiles and devices

[Back to the README](../README.md)

A new panel shows its room's devices, a page per room, as tiles: lights and switches toggle with a tap, a thermostat
or a blind opens a sheet with its controls. To make your own: *Displays → Add a design*, drag devices onto the panel,
save, then *Change design* on the panel.

Every step, what you see when it goes wrong and what to do next: [docs/user-journeys.md](user-journeys.md).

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
| lock | a tap locks or unlocks; a sheet with *Unlock* and *Open* where the lock opens its latch; each use is [confirmed](#what-asks-before-it-acts) |
| alarm_control_panel | arm and disarm keys, a keypad when it needs a code |
| select, input_select | the option in HA's words, a sheet to pick one |
| number, input_number | a bar within its range; the value at its step's decimals |
| vacuum, timer | start/pause and their other keys |
| scene, script, button, input_button | a tap runs it |
| camera | the camera's picture, in a frame over the name (2×2; 1×1 in the chip's place, 2×1 beside the name), new ones as fast as the camera, Home Assistant and the panel manage while the screen is shown; a tap opens it full screen where that shows more (at least 1.3 times as large, or the tile cuts off more than a fifth of it), and a tap on the picture or the X closes it; with none, the reason: the camera is offline, not found or sends no picture. The editor's canvas, Try it, the browser panel and a dashboard card show the same picture, and say why when a picture did not load (HA-170) |
| sensor, binary_sensor, person and the rest | the reading; a huge or tiny number keeps its unit (*123.5 TWh*) |

Not yet on the tile: volume on a 2x1 media tile, and a light's own colour on its icon.

### Icons

A tile wears the icon you set for the device in Home Assistant, any of the 7,447 Material Design Icons (`mdi:`), and so does the *Icon* field of a tile and a page the AI draws. Icons of other collections (`phu:` and the like) are not drawn: the tile shows the one for its kind of device.

A panel holds 175 icons as pictures of 24 px. One of those at 24 px is drawn from its picture; every other name, and every other size, is sent with the page as an outline, sharp at any size. An outline is about 0.5 KB of page and 1 KB of the panel's memory; an icon that follows a value is one outline for each name it can be. One page takes up to 24 KB of them on a small panel (about 20 icons) and 96 KB on one with more memory; an icon past that, or on a Home Assistant without its frontend's files, is the nearest of the panel's own, as before.

### What asks before it acts

A tap on a panel acts at once: there is no list of allowed devices. What opens the home is different. Before a tap uses a lock, an alarm system, a valve, a garage door, window, door or gate, or a cover whose kind Home Assistant does not know, Home Assistant shows its own question on that panel, naming the device and the action, with *Cancel* and one key that lets it. This holds for every screen, whoever made it, and at every use; closing and locking ask too.

- The question ends after 20 seconds, when Home Assistant or the panel restarts, or when an alert comes. Nothing has run then, and the next tap asks again. One yes counts for that one panel, device and action, and nothing of it is stored.
- Only a press on the panel's own glass counts. For 40 seconds after a touch sent to the panel from afar no press opens anything, and a panel that reaches Home Assistant from outside the home network, or through Home Assistant Cloud, opens nothing. If your panels use an MQTT server, its address has to be in the home network.
- A blind, shutter, shade, curtain, awning or damper does not ask. A cover without a kind does, until you set *Show as* in its settings in Home Assistant.
- A script, an automation, a scene, a group or a button asks when Home Assistant can see that it uses such a device. **Where it cannot see that, the tap acts at once**: a script that sends an event or a command, a sentence handed to Assist, or a plain switch wired to a gate. Mark such a device under *Displays → Settings → Ask every time*; the mark adds a question and never removes one. The same goes for an automation of your own that listens to a panel's `lumilang_emit` event or triggers: it is yours, and it is not asked about.

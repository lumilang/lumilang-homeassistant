# Entities, actions and automations

[Back to the README](../README.md)

## What a panel adds to Home Assistant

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
    cam: {camera: camera.door, width: 240, height: 135}   # a short-lived link to its frame; the image element drawing it says `fit` and `object-position`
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

A screen the website or Assist drew that you have not confirmed yet fires `lumilang_assistant_emit` with the same data instead, and no event entity or device trigger. Once you press *Keep* on its panel, or keep it as a screen, it is yours and fires `lumilang_emit`.
`lumilang.clear` takes HA's screen off a panel. `lumilang.page` switches a spec screen to `next`, `prev` or a page number; `lumilang.patch` sets state keys on what is shown.
`lumilang.alert` puts `title`, `text`, `icon`, up to two `buttons`, a `camera` picture (`camera_fit`: `cover` fills the frame and cuts the edges, the default; `contain` shows the whole picture; `fill` stretches it; `camera_position`: what `cover` keeps, `center`, `top`, `bottom`, `left` or `right`), a `flash` and a `timeout` (s, default 60) over whatever is shown, on the panels, areas, floors or labels it targets (`device_id: all`: every panel). A pressed button fires `lumilang_emit` with verb `alert.<action>` (a button without `action` uses its title as a slug); an alert without buttons has *OK*, and a tap beside it or on its picture dismisses it too (`alert.dismissed`). However it ends, `lumilang_alert_ended` fires with `device_id`, `panel_id`, `title`, `reason` (`ok`: OK, the first button, a tap beside it or on its picture; `button2`; `timeout`; `replaced`: a newer alert, or a screen with no room for it) and the button's `action`; each panel's device has *Alert ended* triggers for the same. The screen underneath is left as it was and a screen rebuilt meanwhile carries the alert; on a panel HA shows nothing on, its placeholder returns after it. An HA restart puts the alert back for the rest of its timeout, or takes it off when that has passed. On a glass under 60 mm or a round one the alert takes the whole screen (a round one without the icon and the picture, which a small one also drops when it has no room); a panel without touch gets no buttons and goes after its timeout; e-paper does not flash. An alert lights a dimmed or dark screen and holds it lit while it is up (30 minutes at most); once a button is pressed, the panel's own timers count again. This needs a panel whose firmware offers the *Screen on* switch: other panels, the released firmware 0.1.2 among them, show the alert only on a lit screen, and the first touch of a dark one only lights it. Each panel also has a `notify` entity (*Alert*): `notify.send_message` shows the message under its title, or as the title.
A camera tile of a screen spec takes `fit` (`cover`, the default: fills the tile and cuts the edges; `contain`: the whole picture, the tile's background around it; `fill`: stretched) and `object-position` (CSS: what `cover` keeps, `center`, `top`, `bottom`, `left`, `right` or percentages), a `media` tile's artwork too. A camera binding's value is a link to the snapshot, rotated every minute and ended 90 s after it is issued. A panel
adds the box it draws and the format it decodes (`?w=320&h=240&fmt=raw|jpeg`; each side 1 to 2048, at most
1,048,576 pixels, else 400); without them it gets the binding's size as raw. `raw` is one LVGL RGB565 image, `jpeg`
a baseline 4:2:0 JPEG at quality 75. Panels asking for the same camera at the same size share one fetch, made when
someone asks, as often as the camera and Home Assistant bear (at most 15 times a second and never sooner than twice the time the last
fetch took; a camera that repeats its picture is asked at the pace it really changes; one on a battery, and any on an e-paper panel, at most every 5 s), or every `pace` seconds where the
binding asks for a slower picture. Every answer has an ETag; a panel that sends the newest one in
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

Each panel has a device trigger per entity tile on its screen (*light.kitchen tile used*, stable when tiles move) and per other verb its document sends, and a `select` of its screens (*Room*, *Configured screen*). The device also has *Page* (a `select` of the shown screen's pages by title, so an automation can open one), *Restart* (the firmware's `RESTART` on `dn/ctrl`; a refusal or no answer is an error, never silence) and *Identify* (the whole glass flashes with the panel's name for about 10 s; HA draws it, as the firmware has no identify verb). A panel that reports its rotation on `up/device` also has *Rotation* (0°, 90°, 180°, 270°) and, if it lists its methods, a configuration select *Rotation method* (only the ones it lists: automatic, display controller, processor). Both show what the panel reports, never what was asked: a choice sends `ROTATE`, the panel shows its corner test and puts the turn back unless the glass confirms it, and until then both say `confirmation: pending` (then `confirmed` or `reverted`). A reverted turn is a Repairs issue (*not confirmed on the panel*); an offline panel is unavailable and a panel that does not answer is an error. `MADCTL` is a glass-test command, not an entity: with the panel on Home Assistant's own broker, call `mqtt.publish` with topic `disp/<id>/dn/ctrl`, payload `MADCTL a0` (one byte in hex) and no retain, and read `@@MADCTL {"sent":"0xa0","result":"ESP_OK"}` on `disp/<id>/up/ctrl`; it writes the controller's register 0x36 raw and leaves the reported rotation as it was. Three blueprints are in `blueprints/automation/lumilang/`: a panel button runs a scene, motion wakes a panel's backlight, and a doorbell alerts panels (with a camera picture and a flash if picked, and Open unlocking a lock, if one is picked). The doorbell one, step by step: [Doorbell](#doorbell). An imported blueprint is a copy: after an update, import it again to get its changes.

## Doorbell

A doorbell that puts an alert with the front door's camera picture on a panel:

1. In Home Assistant, *Settings → Automations & scenes → Blueprints → Import blueprint*, paste
   `https://github.com/lumilang/lumilang-homeassistant/blob/main/blueprints/automation/lumilang/doorbell_alert.yaml`
   and import it. Installing LumiLang does not add the blueprints by itself.
2. Open *Doorbell alerts panels* there. Pick the *Doorbell* (an event entity, or a binary sensor that turns on), the
   *Panels*, and under *Camera picture* your camera. Save.
3. Ring once: the alert lies over the panel's screen with the picture and an *OK* key. With a binary sensor, its
   first change after it was *unknown*, as after a restart, does not count.

*OK*, or a tap on the picture or beside the alert, closes it and the screen is as before; left alone it goes after 60 s (*Alert stays up
for*). Ringing again replaces it. While it is up the picture follows the camera.

If you imported the blueprint before version 0.4.8, import it again: an imported blueprint is a copy.

What does not work yet:

- **A dark panel may stay dark.** A panel dims after a minute and turns its screen off after three minutes untouched.
  The alert lights it only on a panel whose firmware has the *Screen on* switch; the released firmware 0.1.2 does not.
  There the first touch only lights the screen, and an alert nobody saw is gone after its time.
- While the camera is unavailable, a new alert shows an empty frame without saying why; one already up keeps its last
  picture.
- Round panels and panels with little height leave the picture out.

## Waking a panel

A screen you send lights a dimmed or dark panel: from the editor (sending, previewing or saving an edit), `lumilang.show`, `show_weather`, `page`, the *Active screen* and *Page* selects, *Identify*, a question, and an alert. While an alert is up, an automation that turns *Screen on* off leaves it lit, and the screen goes dark when the alert ends, unless it is turned on again or presence sensors see someone first; you can still turn it off yourself. After that the panel's own *Dim after* and *Off after* count. Values that change on a screen, `lumilang.patch` and the turns of a cycle never light it.

To light a panel when someone is near, pick presence or motion sensors on the panel's page in *Displays*. To do it in an automation of your own, turn the panel's *Screen on* switch on and off; the *Presence wakes a panel* blueprint does this, or write it out:

```yaml
triggers:
  - {trigger: state, entity_id: binary_sensor.hall_presence, to: "on", id: someone}
  - {trigger: state, entity_id: binary_sensor.hall_presence, to: "off", for: {minutes: 2}, id: empty}
actions:
  - action: "switch.turn_{{ 'on' if trigger.id == 'someone' else 'off' }}"
    target: {entity_id: switch.hall_panel_screen_on}
```

*Screen on* lights the panel once; its *Off after* then counts, also while someone is still there. The blueprint turns it on again every 15 seconds, so only a *Dim after* or *Off after* of 15 seconds or less gets through. All of this needs a panel that has the *Screen on* switch: the released firmware of 2026-12-28 does not.

## Screen files

Screens can live in `/config/lumilang/screens/`: `name.yaml` is a spec (JSON Schema: [`schema/screen.schema.json`](../schema/screen.schema.json), regenerated by `python scripts/screen_schema.py`), `name.lumi.json` or `name.lumi.xml` is a LumiLang document with an optional `name.lumi.yaml` sidecar (`bindings`, `actions`, `state`). Each file is offered in the panel's *Active screen* select; a panel showing one gets each save within about a second. A save that does not load raises a repair and the last good version stays up.

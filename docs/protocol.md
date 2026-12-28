# Panel topics and virtual panels

[Back to the README](../README.md)

## Topics

| topic | dir | retained | payload |
|---|---|---|---|
| `disp/<id>/up/announce` | panel→HA | yes | `{"v":1,"id","name","model","board","manufacturer","fw","lumilang":1,"remote":true,"display":{"w","h","dpi","shape","touch","color"},"features":[...],"brightness":bool}` |
| `disp/<id>/up/status` | panel→HA | yes | `online`, and `offline` as the MQTT last will |
| `disp/<id>/up/health` | panel→HA | yes | mqtt-link's health; a live one counts as online while no `up/status` exists |
| `disp/<id>/up/env` | panel→HA | yes | `{"temp_c":22.41,"rh":41.20}`: what the panel measures now; `custom_components/lumilang/readings.py` lists every key with its entity, and `<key>_2` to `_4` are further sensors of that kind |
| `disp/<id>/up/power` | panel→HA | yes | how a panel sleeps and what woke it, with its battery in `batt` (`mv`, `pct`, `ma`, `chg`, `ext`, `fault`); a sleeping panel sends the battery only every few wakes, and Home Assistant keeps the last |
| `disp/<id>/up/brightness` / `dn/brightness` | both | up: yes | `1`..`100` |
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
| `lumilang/virtual/size` | `panel_id`, `size` (`{w, h, dpi?, shape?, color?, nodes?, turns?}` or null) | stores the panel's screen size (HA-155): HA compiles for it, and the browser draws it scaled to its window; `turns`: the device's own screen, turned as the device is held; null follows the window |
| `lumilang/virtual/mirror` | `panel_id` | subscription (an admin; any other user only their own virtual panel): any configured panel's `dn/` events, read-only, and `{"status": {online, since, screen, source, app}}` at once and on each change; a broker that serves no `dn/` within 3 s (an ACL without read) gets `source: "integration"` and HA's own last `dn/` messages instead. Errors `not_added`, `not_loaded` |

The sidebar's **Displays** page, `/lumilang?panel=<id>` (the link *Add a panel → Virtual panel* gives), makes
the browser that panel at its stored size, else its window's, and `?mirror=<id>` shows a live view of any panel. Without either it is
the Displays home and screen editor ([designs.md](designs.md)). The dashboard card `custom:lumilang-card` is this browser as a panel
(`panel_id:`, else the remembered id) or a live view of any panel (`mirror: <panel id>`). Both run LumiLang's
own renderer, which the integration ships in `custom_components/lumilang/vendor/virtual-panel.tgz`: HA checks its
sha256 and each file against its `bundle.json`, unpacks it into `.storage/lumilang_virtual_panel/` and serves it
itself, so a browser panel needs no internet.

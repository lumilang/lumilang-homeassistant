<p align="center">
  <a href="https://lumilang.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/lumilang/.github/main/profile/images/logo-dark.svg">
      <img src="https://raw.githubusercontent.com/lumilang/.github/main/profile/images/logo-light.svg" width="320" alt="LumiLang">
    </picture>
  </a>
</p>

<h1 align="center">LumiLang for Home Assistant</h1>

<p align="center">Put your Home Assistant devices on small touch screens.</p>

<p align="center"><a href="https://lumilang.ai">lumilang.ai</a> · <a href="https://lumilang.ai/docs/">Docs</a> · <a href="https://github.com/lumilang/lumilang-engine">Engine</a> · <a href="https://github.com/lumilang/lumilang-tools">Tools</a> · <a href="https://github.com/lumilang/lumilang-interfaces">Interfaces</a> · <a href="https://github.com/lumilang/lumilang-firmware">Firmware</a> · <strong>Home Assistant</strong></p>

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

(Auf Deutsch: [docs/local-setup.de.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/local-setup.de.md).)

## What you need

- Home Assistant 2026.2 or newer, on your home network. No MQTT broker and no add-on: LumiLang brings its own.
- For a real panel: a supported touch board, a USB data cable, and a computer with Chrome or Edge.
  [lumilang.ai/install](https://lumilang.ai/install/) lists the boards. To look around first, a browser tab can be the panel.
- No LumiLang account and no cloud service: everything runs in your home.

## Install

<!-- ha-marketplace:exclude-start -->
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

<!-- ha-marketplace:exclude-end -->

### Set it up
1. *Settings → Devices & services → Add integration*, search for **LumiLang** and choose it. A restart alone does not
   add it.
2. It offers ways to add a panel. You can close it: a panel is added in the next part, and there is no broker to choose.

**Designs** is now in the sidebar. *Designs → Panels* names the version you have at the bottom.

### Add a panel
Without a board: *Designs → Use this browser as a panel*. The tab is a panel for as long as it stays open.

With a board:
1. Open [lumilang.ai/install](https://lumilang.ai/install/) in Chrome or Edge on a computer, plug the board in by USB
   and follow the page. It puts LumiLang on the board and the board on your Wi-Fi; there is nothing to download.
2. The panel looks for Home Assistant on your network and shows a six-digit code. If it lists your home first, tap it.
3. In Home Assistant, *Settings → Devices & services* shows the new panel as a card. Press *Add*, enter the code and pick
   the panel's room. If the code was wrong or you closed the dialog, enter the one the panel shows now. It is also listed under
   *Designs → Panels*, *Waiting to be added*.
4. *Designs → Panels* shows it as **Online**, and it draws its first screen. Tap a tile: the device follows in Home
   Assistant, and a change in Home Assistant shows on the panel within a second or two.

![Designs → Panels with a panel online](https://raw.githubusercontent.com/lumilang/lumilang-homeassistant/main/docs/images/panels-online.png)

A separate broker for the panels: *Add integration → LumiLang → A panel on a LumiLang broker*,
with an account that reads `disp/+/up/#` and `disp/+/dn/#` and writes `disp/+/dn/#`. More on brokers,
ports and what can go wrong: [docs/local-setup.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/local-setup.md).

## The first screen

A new panel shows its room's devices, a page per room, as tiles: lights and switches toggle with a tap, a thermostat
or a blind opens a sheet with its controls. To make your own: *Designs → Add a design*, drag devices onto the panel,
save, then *Change design* on the panel.

[![A panel showing its first screen](https://raw.githubusercontent.com/lumilang/lumilang-homeassistant/main/docs/images/first-screen.png)](https://lumilang.ai/home-assistant/)

What each kind of device can do on a tile: [docs/tiles.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/tiles.md). Five screens to start from, for the
living room, the front door, the morning, energy and the climate: [docs/screens](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/screens/README.md).

## What asks before it acts

A tap on a panel acts at once: there is no list of allowed devices. What opens the home is different. Before a tap uses a lock, an alarm system, a valve, a garage door, window, door or gate, or a cover whose kind Home Assistant does not know, Home Assistant shows its own question on that panel, naming the device and the action, with *Cancel* and one key that lets it. This holds for every screen, whoever made it, and at every use; closing and locking ask too.

- The question ends after 20 seconds, when Home Assistant or the panel restarts, or when an alert comes. Nothing has run then, and the next tap asks again. One yes counts for that one panel, device and action, and nothing of it is stored.
- Only a press on the panel's own glass counts. For 40 seconds after a touch sent to the panel from afar no press opens anything, and a panel that reaches Home Assistant from outside the home network, or through Home Assistant Cloud, opens nothing. If your panels use an MQTT server, its address has to be in the home network.
- A blind, shutter, shade, curtain, awning or damper does not ask. A cover without a kind does, until you set *Show as* in its settings in Home Assistant.
- A script, an automation, a scene, a group or a button asks when Home Assistant can see that it uses such a device. **Where it cannot see that, the tap acts at once**: a script that sends an event or a command, a sentence handed to Assist, or a plain switch wired to a gate. Mark such a device under *Designs → Settings → Ask every time*; the mark adds a question and never removes one. The same goes for an automation of your own that listens to a panel's `lumilang_emit` event or triggers: it is yours, and it is not asked about.

## What goes to the internet

One thing goes out on its own, and you can switch it off: the daily look at the panel firmware feed (last item). Otherwise, with no account linked and no address set,
the integration dials no LumiLang server; panels talk to Home Assistant, or to the broker you picked, on your home network. These are the ways out:
- *Link a LumiLang account* (optional) contacts the account service at `https://lumilang.ai` once you submit its form,
  and then uses that account for the store, for sharing, for the assistant link and for recognising a board.
- A store address, an assistant-link address, an AI-connection address (MCP) or an Identify address (YAML) that you type is dialled; left empty, the integration keeps its built-in
  list of designs and makes no connection. The assistant link is described in [docs/ai.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/ai.md).
- Your own AI agent, if you add one, is the Home Assistant conversation agent you already chose, with its own terms.
- Installing a board uses the page [lumilang.ai/install](https://lumilang.ai/install/) in your browser.
- *Panel firmware* (on by default): Home Assistant reads `https://lumilang.ai/install/firmware/firmware.json` (a signed file of about 1 KB) at
  start and once a day to tell you that a panel has newer firmware, and downloads the image for a panel's chip (2.6 to 2.9 MB)
  only when you press *Install* on its update. It sends nothing about you or your home. Switch the daily look off under
  *Designs → Settings → Panel firmware*; *Check for updates* then still looks when you ask, and the panels follow their own store again (as they do when
  lumilang.ai cannot be reached). Without internet, put the
  files in `config/lumilang_firmware/` yourself ([docs/local-setup.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/local-setup.md)).
  The panel checks the signatures itself: Home Assistant holds no key, so it only checks that the file carries a
  signature line and that an image has the shape of one (and the panel refuses a forged or damaged one).
  This reads lumilang.ai, LumiLang's website; no server of yours is involved.

## Read more

| To | Read |
|---|---|
| Fix a panel that is offline or shows old states, or remove the integration | [docs/troubleshooting.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/troubleshooting.md) |
| Set up brokers, HTTPS and a home without internet | [docs/local-setup.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/local-setup.md) ([Deutsch](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/local-setup.de.md)) |
| See what each kind of device does on a tile | [docs/tiles.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/tiles.md) |
| Make your own screens and themes | [docs/designs.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/designs.md) |
| Send screens and alerts from automations | [docs/automations.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/automations.md) |
| Let your own AI design a screen | [docs/ai.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/ai.md) |
| Link a LumiLang account | [docs/account.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/account.md) |
| Build a panel of your own: topics and virtual panels | [docs/protocol.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/protocol.md), [docs/api.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/api.md) |
| Work on the integration and run its tests | [docs/development.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/docs/development.md) |
| See what changed in each version | [CHANGELOG.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/CHANGELOG.md) |

## The LumiLang family

**A document** says what a screen shows. The **tools** check it, the **engine** draws it, the **firmware** puts it on a
board, and a server such as **Home Assistant** sends it there together with the values it shows.

| Repository | Its part |
|---|---|
| [lumilang-engine](https://github.com/lumilang/lumilang-engine) | The LumiLang language, and the engine that draws it. |
| [lumilang-tools](https://github.com/lumilang/lumilang-tools) | Checks and formats a document before a panel gets it. |
| [lumilang-firmware](https://github.com/lumilang/lumilang-firmware) | Turns an ESP32 board with a screen into a panel. |
| **lumilang-homeassistant** (you are here) | Puts your Home Assistant devices on panels. |
| [lumilang-interfaces](https://github.com/lumilang/lumilang-interfaces) | What the repositories agree on: requirements, ids, test vectors. |
| [.github](https://github.com/lumilang/.github) | Shared workflows, the contributor agreement, the organisation page. |

## Contributing and licence

Pull requests are welcome, see [CONTRIBUTING.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/CONTRIBUTING.md). Report a security problem as [SECURITY.md](https://github.com/lumilang/lumilang-homeassistant/blob/main/SECURITY.md) says.

AGPL-3.0-only, see [LICENSE](https://github.com/lumilang/lumilang-homeassistant/blob/main/LICENSE). [NOTICE](https://github.com/lumilang/lumilang-homeassistant/blob/main/NOTICE) lists third-party parts. The licence does not grant the LumiLang name or logo.

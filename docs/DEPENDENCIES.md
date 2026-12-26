# Dependencies

The integration installs into Home Assistant Core's own Python environment, so a requirement it names shares
packages with Core. A requirement that pins one of them (`websockets==15.0.1`, which `amqtt` does) breaks either Core
or the integration the day Core moves. Home Assistant's manifest docs ask a custom integration to require only what
Core's own requirements do not.

## The rule

- No new entry in `custom_components/lumilang/manifest.json` `requirements` unless
  `python3 scripts/requirements_guard.py` is green with it. CI runs the same check in `tests/test_requirements_guard.py`
  on every Home Assistant version in `.github/workflows/test.yml`.
- The guard reads the installed `homeassistant`: its dependency closure and `package_constraints.txt` are "Core's set".
  A requirement fails when it pins a Core package with `==`, when its range excludes Core's own pin, when pip cannot
  resolve it under Core's constraints, or when anything pip would install pins a Core package exactly or replaces
  Core's version. Today's one requirement, `paho-mqtt>=2.1.0`, passes: Core 2026.9.4 pins `paho-mqtt==2.1.0`.
- Use `>=` for a package Core also uses, never `==`.
- Run `python3 scripts/requirements_guard.py amqtt==0.12.1` to ask about a package before adding it.

## Installed when first needed

`quickjs-ng==0.18.0.2` (MIT, a wrapper of the QuickJS engine; wheels for Alpine and glibc, x86-64 and ARM64) runs
`vendor/write-out.js`, which writes a document's `ticks`, `needle`, `scale` and library parts out for a panel (HA-101).
It is not in the manifest: a manifest requirement that cannot be installed stops the whole integration.
`write_out.py` asks Home Assistant to install it when a document first needs it; if that fails, that document is refused
with the reason. No Core package uses it, so it is pinned with `==`; the guard checks it with the manifest's.

## Security advisories

Only `paho-mqtt`, `quickjs-ng` and the bundled `displays.js` come from this repository. aiohttp, Pillow, orjson,
cryptography and zeroconf come with Home Assistant, whose release sets their versions: an update of Home Assistant is
what raises them, never this integration.

- `tests/requirements/*.txt` are for tests and reach nobody's Home Assistant. Each holds the exact packages of the
  Home Assistant release it tests, so an advisory against one of them stays listed until that release is no longer
  tested. The older file is the oldest release `hacs.json` allows.
- What the integration checks before one of those packages sees it (HA-111): a picture, in `camera_feed.py` (four
  formats, a lossless JPEG only at full size); and how many lists and objects end together, in an announcement or a
  pairing message (`transport.py`), a store design with its sample values (`store.py`) and a claimed screen
  (`claim.py`). Everything else is read as it comes.

## Vendoring

HACS does not forbid vendored code (its documentation, checked 2026-10-08, has no rule on requirements or vendored
code). When a library cannot pass the guard:

- Copy it into `custom_components/lumilang/`, in a directory renamed so it cannot shadow an installed package
  (`_<name>/`).
- Keep its licence file and copyright notices (MIT needs both) in that directory, and record the upstream version and
  commit in a pin beside the script that checks the copy (`deps/<name>.json`, `scripts/<name>.py --check`).
- It imports nothing outside the standard library, Core's set and itself.

### The panel broker (HA-62)

Home Assistant's broker for panels is our own (`wslink_broker.py`, `mqtt_codec.py`, about 600 lines), not a library.
A panel reads only its own `dn/` and writes only its own `up/`, so the broker never routes from one panel to another and
needs only MQTT 3.1.1 QoS 0 and 1, retained messages and a will. `amqtt` 0.12.1, used until 2026-12, could not be a
requirement (it pins `websockets==15.0.1`); its vendored copy was 5,766 lines, and an independent review found faults
inside it that no layer around it could close (retained messages sent to other panels, unbounded tasks per connection,
no keepalive). Dropping the copy removed its licence notice with it.

## Open findings

The `hacs` job in `.github/workflows/validate.yml` is blocking and ignores exactly the checks below; drop each from its
`ignore` when its cause goes. The `hassfest` job is blocking and a required check of `main` (2026-10-11); `hacs` becomes
one once this change is on `main`.

HACS (`hacs/action`, category integration):

- `topics`: set in the repository's settings; ignored until a run shows HACS accepts them.
- `brands`: no `custom_components/lumilang/brand/icon.png` and the domain is not in the brands repository. Needs a real icon.

Decisions this release waits on (#247):

- **Production cloud host.** `DEFAULT_CLOUD_URL` in `custom_components/lumilang/const.py` is the one address of
  LumiLang's cloud the release ships, `https://lumilang.ai`: the account link's form starts with it, and it is dialled
  only once a person submits the form. With no account linked nothing is dialled, and the install dialog asks for no
  board in any case. The assistant link's cloud address is a setting with no default. Either address may be plain http only to this machine or the home network (a loopback, private or link-local address,
  `localhost`, a name without a dot or under `.local`, `.lan`, `.home.arpa`, `.internal`, `.test`); anything else must be https.

## hassfest and strings.json

hassfest checks `strings.json` and `translations/en.json` against Core's schema. What it taught this file:

- The glass's texts and the composed notifications live under `config_panel.panel.*` and `config_panel.text.*`, the one
  free-form section the schema has; code reads them with `async_get_translations(hass, lang, TEXTS_CATEGORY, ...)`.
  A string there has no leading or trailing space (`camera_https` gets its two line breaks from `config_flow.py`).
- A literal `{` cannot be written (hassfest reads Python format, the editor ICU, and no escape serves both): describe the
  shape in words. `<` starts HTML: write `alert.ACTION`. A URL goes into a description placeholder (`{example_url}`).
- Run it here: clone `home-assistant/core` at the HA version, then `python -m script.hassfest --integration-path
  custom_components/lumilang` from the clone, in a venv with `homeassistant`, `ruff`, `tqdm` and `infrared_protocols`.

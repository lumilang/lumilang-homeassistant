# Usability tests of the Displays app and the editor

A usability test asks whether a person gets a thing done, not whether the code does what it says. This folder holds:

| File | What it is |
|---|---|
| `scenarios.yml` | every scenario: steps, expected result, the requirements it proves, how it is run, its result on main |
| `RUNS.md` | what each past run found and whether it is fixed |
| `FRESH_EYES.md` | the brief for a tester who has never seen the product |
| `lounge.lumi.json` | the made-up screen the scenarios import |

## Method

1. **Scenarios first.** From the requirements, the README and what was promised, write what a person must be able to do:
   a goal, what counts as passing, the requirement. Never how to do it in the interface.
2. **Two ways to run one.** What a machine can judge (a device's state, what the panel is sent, a word on the page) is a
   browser test. Whether a person finds the way, reads a label right or notices a feedback needs a fresh-eyes run
   (`FRESH_EYES.md`): it is the only one that can find what nobody thought of.
3. **Judge by the effect.** The panel's picture and the device's state, before and after each press, not the button's own
   reaction. Change a device from outside and watch the panel.
4. **Record.** A run adds a section to `RUNS.md`: date, commit, Home Assistant version, who ran it (fresh eyes or
   informed), each scenario's result, each fault with a reproduction, what was not tried.
5. **Every finding names a requirement.** Where none fits, add one to `requirements.yml` in the same change, then the
   scenario that proves it.
6. **A fixed fault keeps its test.** A fault still open is a test marked `open_fault` (a strict expected failure). The
   change that fixes it removes the mark and sets the scenario to `pass`; either alone fails CI.

## Run the browser tests

```
scripts/usability.sh            # one test: scripts/usability.sh -k s16
```

It starts Home Assistant 2026.9.4 and an MQTT broker with the made-up devices of `harness/config/`, opens the Displays
app and a browser panel in headless Chrome, and works them by clicks and touches. It needs what `scripts/e2e.sh` needs:
`pip install -r harness/requirements.txt`, a Chrome (`E2E_CHROME`, or the system's), and Docker or, without it,
`mosquitto` and `E2E_BACKEND=native HASS_BIN=<venv>/bin/hass`. CI runs them with the other end-to-end tests, on every
Home Assistant version it covers.

Limits: no real panel, no real phone and no on-screen keyboard. The unavailable device (S16) is set through Home
Assistant's REST API, which a real outage does not do.

## Fields of a scenario

- `requirements`: ids in `requirements.yml`; at least one.
- `run`: `browser` (the tests under `tests:` decide) or `fresh-eyes`.
- `result`: `pass`, `fail` or `not run`, on the main commit named in the last run of `RUNS.md`.

`tests/test_usability_scenarios.py` fails when a scenario names no requirement, names one that is gone or obsolete,
names a test that does not exist, or its result disagrees with the test's mark.

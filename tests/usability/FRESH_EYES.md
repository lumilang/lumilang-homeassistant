# The fresh-eyes run

The tester is a person, or an AI agent, that has not seen this product's code, documentation or interface. Run the
browser scenarios this way too when a flow has changed: a passing test says the path works, not that anyone finds it.

| Goal in the brief | Stories | Scenarios it must answer (only a fresh-eyes run can) |
|---|---|---|
| 1. My screen on the panel | US-03, US-10 | S17k (on a real phone) |
| 2. Change it | US-04, US-05 | S8i, S9i, E6 |
| 3. A new screen | US-06 | E12 |
| 4. What the panel shows, and back | US-09 | S14, E10 |
| 5. The panel's settings | US-12, US-02 | E5, E7, E11 |
| 6. A screen from a sentence | US-11 | S19 |
| Install through the Marketplace or HACS (needs a GitHub sign-in) | US-01 | S0c |

## Who sets up, who tests

Whoever sets up may read the harness and the scripts. The tester is a different person or a new agent: it gets the brief
below and nothing else. Do not hand it `scenarios.yml` as written, whose steps say how; hand it the goals.

## Environment

- A throwaway machine or container, never a home that is in use.
- `python3 scripts/usability.py serve --release vX.Y.Z`: a Home Assistant with that release and made-up devices
  (without `--release`, this checkout). The address and the token file are printed; log the tester's browser in.
- LumiLang added once, and one browser panel, opened in its own tab.
- `tests/usability/lounge.lumi.json` handed to the tester as "a screen file I got from somewhere".
- A headless browser is enough: one long-lived page, each command returning a screenshot. Drop-down lists and file
  choosers are invisible in such screenshots; the driver may list a list's entries and choose one, and pick the file.
- A second viewport of 390 x 844 with touch for the phone, and CPU slowed 4x for the quick switching.

## The brief (copy as it is, fill in the two places)

```
You are trying a Home Assistant add-on you have never seen. It shows screens on a small touch panel; here the panel is a
browser tab. Home Assistant is at <address>, already signed in. You have one file, <path to lounge.lumi.json>.

Your goals, in your own words as the person at home:
1. Put the screen from my file on the panel and make it show and control MY devices.
2. Change that screen afterwards: change what a button does, add one device, remove the clock.
3. Make a new screen for my panel and fill it.
4. Go back to the screen the panel showed before.
5. Find where the panel's own settings are (brightness, rotation, name, room).
6. If an AI is set up here: get a screen by saying in one sentence what you want.

Rules. Act only on what a screenshot shows, by clicking, touching and typing. Do not read source code, documentation,
tests, translations, the page's DOM or an API to find your way. Before each step write down what you see and what you
guess you should do. Judge each step by its effect: what the panel shows and what state the devices are in, not whether
a button reacted. Do goal 1 also in a phone-sized window by touch. Change nothing outside this test.

Report, in plain language: for each goal achieved, achieved with difficulty, or not achieved; every wrong guess, dead
end, unclear word and missing feedback, with the screenshot that shows it; what you did not try; and whether anything
told you the answer before you found it.
```

The table above names the scenarios each goal answers. Whoever sets up looks at what the tester did not reach and
records it as `informed`, not `fresh-eyes`.

## Recording

The person who set up appends the run to `results.yml` (kind `fresh-eyes`, the target as `release vX.Y.Z` or `source
<sha>`; only what was tried) and adds a section to `RUNS.md`: date, commit, Home Assistant version, desktop and phone, each goal and
scenario, each fault reproduced once more with its steps, the requirement it breaks (a new one where none fits), and the
limits. Screenshots stay out of the repository.

## What went wrong in earlier runs

- Re-read a list after every related choice: what a button offers depends on the values chosen.
- A layout moves after a choice: take a new screenshot before the next click.
- Two devices with the same name make a result ambiguous.
- Type whole words into search boxes: one box vanished at the first letter.

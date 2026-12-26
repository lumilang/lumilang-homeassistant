#!/usr/bin/env bash
# LumiLang from nothing, as a stranger meets it: scripts/from-zero.sh [pytest args]
# An empty Home Assistant, the built zip installed by the README's own commands, a browser, and panels beside it.
# Docker when it works, else E2E_BACKEND=native with $HASS_BIN (a venv's hass at harness/stack.py's NEWEST; port 8123);
# the Python here then needs harness/requirements.txt and zeroconf, by which a panel finds Home Assistant.
set -euo pipefail
cd "$(dirname "$0")/.."
FROM_ZERO=1 python3 -m pytest -p no:homeassistant -p no:cacheprovider --confcutdir tests/from_zero --durations 8 -q -rxX tests/from_zero "$@"

#!/usr/bin/env bash
# End-to-end tests against a real HA and broker: scripts/e2e.sh [HA version...] [-- pytest args]
# Default: every pinned version. Containers when docker works, else E2E_BACKEND=native with $HASS_BIN.
set -euo pipefail
cd "$(dirname "$0")/.."
versions=()
while [[ $# -gt 0 && $1 != -* ]]; do versions+=("$1"); shift; done
[[ ${1:-} == -- ]] && shift
[[ ${#versions[@]} -gt 0 ]] || read -ra versions <<< "$(python3 -c 'import sys; sys.path.insert(0, "harness"); import stack; print(*stack.HA_IMAGES)')"
for v in "${versions[@]}"; do
  echo "== HA $v"
  E2E=1 HA_VERSION=$v python3 -m pytest -p no:homeassistant -p no:cacheprovider --confcutdir tests/e2e \
    --durations 0 --durations-min 0.5 -q "${E2E_TESTS:-tests/e2e}" "$@"
done

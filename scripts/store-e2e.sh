#!/usr/bin/env bash
# The store user story on a throwaway stack: scripts/store-e2e.sh [HA version]
# Starts lumilang-fleet-api (IDP=stub, its own Postgres) and a pinned HA with this checkout installed by
# scripts/install_into_config.sh, plays tests/store_e2e/story.py and counted.py in one headless Chromium, writes
# out/store-e2e/<time>/results.md (+ shots/, run.log, ha.log, hub.log) and tears everything down.
# Needs: HASS_BIN (a venv's hass at exactly that version, with home-assistant-frontend), mosquitto, PostgreSQL's
# initdb (PG_BIN, else /usr/lib/postgresql/*/bin), node 24 (NODE_BIN), and the private-server checkout (FFA_DIR,
# default ../private-server; or FFA_REF=<ref> to clone it, GITHUB_TOKEN for the private repo).
set -euo pipefail
cd "$(dirname "$0")/.."
export HA_VERSION=${1:-${HA_VERSION:-2026.12.4}}
PY=${E2E_PYTHON:-python3}
if [[ -n ${FFA_REF:-} ]]; then
  clone=$(mktemp -d)
  trap 'rm -rf "$clone"' EXIT
  FFA_DIR=$clone/private-server
  "$PY" -c 'import sys; sys.path.insert(0, "harness"); import hub, pathlib; hub.checkout(sys.argv[1], pathlib.Path(sys.argv[2]))' "$FFA_REF" "$FFA_DIR"
fi
export FFA_DIR=${FFA_DIR:-$PWD/../private-server}
for need in "${HASS_BIN:-hass}" mosquitto "${NODE_BIN:-node}"; do
  command -v "$need" > /dev/null || { echo "store-e2e: $need not found (see the header of $0)" >&2; exit 2; }
done
echo "== store e2e: HA $HA_VERSION, lumilang $(git rev-parse --short HEAD), private-server $(git -C "$FFA_DIR" rev-parse --short HEAD 2>/dev/null || echo "$FFA_DIR")"
code=0
"$PY" tests/store_e2e/story.py || code=$?  # not exec: the EXIT trap removes a clone
# Sharing, opening and using a design within the server's limits of taps (HA-281); an older server has none.
if [[ -f $FFA_DIR/contract/tap-limits.json ]]; then
  E2E_OUT=${E2E_OUT:+$E2E_OUT-counted} "$PY" tests/store_e2e/counted.py || code=$?
fi
exit "$code"

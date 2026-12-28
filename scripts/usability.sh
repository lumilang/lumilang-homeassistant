#!/usr/bin/env bash
# The usability scenarios a machine can judge (tests/usability/README.md), in a real Home Assistant of a fixed version
# with made-up devices: scripts/usability.sh [pytest args]. It needs what scripts/e2e.sh needs.
set -euo pipefail
cd "$(dirname "$0")/.."
E2E_TESTS=tests/e2e/test_usability.py exec scripts/e2e.sh 2026.9.4 ${1:+-- "$@"}

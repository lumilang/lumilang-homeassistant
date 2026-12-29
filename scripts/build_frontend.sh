#!/bin/sh
# The Displays page and the code editor, built into custom_components/lumilang/frontend (displays.js, editor.js).
# They are not in git: a checkout builds them with this, CI and the release workflow build them the same way.
# usage: scripts/build_frontend.sh        (Node 20 or newer; the versions are pinned in frontend/package-lock.json)
set -eu
cd "$(dirname "$0")/../frontend"
npm ci --include=dev --no-audit --no-fund
npm run build

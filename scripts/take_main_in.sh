#!/bin/bash
# Bring an open pull request's branch up to main after displays.js and editor.js left git and the changelog became files:
#   git fetch origin main && git show origin/main:scripts/take_main_in.sh | bash
# It merges origin/main (never a rebase), drops the built files from the branch (build them: scripts/build_frontend.sh),
# moves the branch's own lines under `## Unreleased` of CHANGELOG.md into changelog.d/<branch>.<kind>.md and takes
# main's CHANGELOG.md; a conflict in requirements.yml goes to lumilang-interfaces' register_format.py resolve (run
# `git submodule update --init` once). A source file that still conflicts is left as git leaves it, for you; nothing is pushed.
set -euo pipefail
git diff --quiet && git diff --cached --quiet || { echo "uncommitted changes: commit or stash them first (git stash), then run this again" >&2; exit 1; }
git fetch -q origin main
echo "note: displays.js and editor.js leave git with this merge, so your built copies are deleted; rebuild with scripts/build_frontend.sh" >&2
mine=$(git rev-parse HEAD)
base=$(git merge-base HEAD origin/main)
slug=$(git rev-parse --abbrev-ref HEAD | tr 'A-Z_/' 'a-z--' | tr -cd 'a-z0-9-' | sed 's/^-*//')
if git merge-base --is-ancestor origin/main HEAD; then echo "already has main: nothing to merge" >&2; exit 0; fi
git merge --no-commit --no-ff origin/main > /dev/null 2>&1 || true
git rev-parse -q --verify MERGE_HEAD > /dev/null || { echo "git could not start the merge of origin/main; nothing was changed. Run: git merge origin/main, read what it says, and resolve it by hand" >&2; exit 1; }
git rm -q -f --ignore-unmatch custom_components/lumilang/frontend/displays.js custom_components/lumilang/frontend/editor.js
PYTHONDONTWRITEBYTECODE=1 python3 - "$mine" "$base" "$slug" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("changelog", "scripts/changelog.py")
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
sys.exit(module.adopt(*sys.argv[1:4]))
PY
git checkout origin/main -- CHANGELOG.md
# Two entries added at the end of requirements.yml: the register's own tool merges the three sides, normalised.
if git ls-files -u | grep -q $'\trequirements.yml$' && [ -f lumilang-interfaces/tools/register_format.py ]; then
  python3 lumilang-interfaces/tools/register_format.py resolve && git add requirements.yml || true
fi
git add changelog.d 2> /dev/null || true
if [ -n "$(git ls-files -u)" ]; then
  echo "These still conflict, in the source: resolve them, git add them, git commit (the merge is open):" >&2
  git ls-files -u | cut -f2 | sort -u >&2
  exit 2
fi
if git rev-parse -q --verify MERGE_HEAD > /dev/null; then
  git commit -q -m "Merge main: built files out, changelog entries as files"
fi
echo "$(git rev-parse --abbrev-ref HEAD) has main; build the page with scripts/build_frontend.sh"

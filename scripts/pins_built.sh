#!/usr/bin/env bash
# May a pin check go on, given the result of the build it compares with? scripts/pins_built.sh RESULT
# A build that did not succeed fails the check. One that was skipped (a fork gets no secret to build with) passes only
# while the pull request leaves the pins and what they build alone: main's own check has proved those.
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-} in
  success) ;;
  skipped)
    git rev-parse --verify --quiet HEAD^1 > /dev/null || { echo "::error::no base commit to compare the pins with"; exit 1; }
    git diff --exit-code --stat HEAD^1 -- deps custom_components/lumilang/vendor scripts/lumilang_build.sh scripts/write_out_build.mjs ||
      { echo "::error::this changes a pinned file, which a fork's run cannot rebuild: a maintainer opens it from a branch here"; exit 1; }
    ;;
  *) echo "::error::the build this check compares with ended as '${1:-}'"; exit 1 ;;
esac

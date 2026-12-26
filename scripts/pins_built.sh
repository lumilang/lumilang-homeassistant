#!/usr/bin/env bash
# May a pin check go on, given the result of the build it compares with? scripts/pins_built.sh RESULT, at the root
# A build that did not succeed fails the check. One that was skipped (a fork or Dependabot gets no secret to build with) passes only
# while the pull request leaves the pins, what builds them (lumilang.yml's cache key names the same scripts) and the
# checks themselves alone: main's own run has proved those.
set -euo pipefail
kept=(deps custom_components/lumilang/vendor .github/workflows scripts/lumilang_build.sh scripts/write_out_build.mjs
  scripts/pins_built.sh scripts/vp_pin_check.py scripts/lib_pin_check.py)
case ${1:-} in
  success) ;;
  skipped)
    git rev-parse --verify --quiet HEAD^1 > /dev/null || { echo "::error::no base commit to compare the pins with"; exit 1; }
    git diff --exit-code --stat HEAD^1 -- "${kept[@]}" ||
      { echo "::error::this changes a pinned file, which a run without secrets cannot rebuild: a maintainer opens it from a branch here"; exit 1; }
    ;;
  *) echo "::error::the build this check compares with ended as '${1:-}'"; exit 1 ;;
esac

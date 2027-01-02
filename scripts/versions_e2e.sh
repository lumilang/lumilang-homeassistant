#!/usr/bin/env bash
# A change against the last released version of the other side (scripts/versions_e2e.py says what is tried). @req HA-313
#
#   scripts/versions_e2e.sh integration            this checkout with the last released panel firmware
#   scripts/versions_e2e.sh firmware FOLDER        a firmware checkout with the last released integration
#   scripts/versions_e2e.sh integration|firmware [FOLDER] --oldest      with the oldest released one that pairs by a code
#   scripts/versions_e2e.sh key                    what $VERSIONS_CACHE is made of: another name when a release came out
#
# The side that changed also starts as its last release and is updated in place. Linux with a C compiler, git, curl and uv;
# no login. What is kept between runs is in $VERSIONS_CACHE (~/.cache/lumilang-versions): Home Assistant and built panels.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
side=${1:?integration, firmware or key}; shift
firmware=""
if [ "$side" = firmware ]; then firmware=$(cd "${1:?the firmware checkout}" && pwd); shift; fi
oldest=${1:-}
cache=${VERSIONS_CACHE:-$HOME/.cache/lumilang-versions}
site=https://github.com/lumilang
export UV_PYTHON_INSTALL_DIR=$cache/python  # kept with the environment that links to it
again() { # a network step, three tries; then it says so, which tells it from a pair that does not work
  local try
  for try in 1 2 3; do "$@" && return; sleep $((try * 5)); done
  echo "could not fetch, nothing was tried: $*" >&2; exit 2
}
tags() { # REPO PATTERN -> its tags, the newest version or day first
  git ls-remote --tags --refs "$site/$1.git" "$2" | sed 's#.*refs/tags/##' | sort -rV | head -12
}
uploaded() { # REPO TAG FILE -> when that file of the release went up, in seconds; nothing while it is not there
  local head when
  head=$(again curl -sSIL --retry 3 "$site/$1/releases/download/$2/$3") || exit 2
  head=$(tr -d '\r' <<< "$head")
  ! grep -q '^HTTP[^ ]* 404' <<< "$head" || return 0
  when=$(sed -n 's/^last-modified: //Ip' <<< "$head" | tail -1)
  [ -n "$when" ] || { echo "could not fetch, nothing was tried: $3 of $2" >&2; exit 2; }
  date -d "$when" +%s
}
newest_version() { # a release's tag is there some minutes before its file
  local tag when
  for tag in $(again tags "$1" "$2"); do
    when=$(uploaded "$1" "$tag" "$3") || exit 2
    if [ -n "$when" ]; then echo "$tag"; return; fi
  done
}
newest_of_its_day() { # the tag is a day and a hash: of one day's releases the file's own time says which was last
  local tag when best="" found="" day=""
  for tag in $(again tags "$1" "$2"); do
    [ -z "$found" ] || [ "${tag%-*}" = "$day" ] || break
    when=$(uploaded "$1" "$tag" "$3") || exit 2
    [ -n "$when" ] || continue
    if [ -z "$found" ] || [ "$when" -gt "$best" ]; then found=$tag best=$when day=${tag%-*}; fi
  done
  echo "$found"
}
last_firmware=$(newest_of_its_day lumilang-firmware 'firmware-2*' release.tar)
last_integration=$(newest_version lumilang-homeassistant 'v[0-9]*' lumilang.zip.sha256)  # not the zip itself: its downloads are counted
[ -n "$last_firmware" ] && [ -n "$last_integration" ] || { echo "could not fetch the releases" >&2; exit 2; }
ha=$(sed -n 's/^LATEST = "\(.*\)"$/\1/p' "$here/harness/stack.py")
if [ "$side" = key ]; then echo "$ha-$last_firmware-$last_integration"; exit; fi
mkdir -p "$cache/panels" "$cache/integrations" "$cache/sources"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python=$cache/ha-$ha/bin/python
home_assistant() {
  if [ ! -x "$cache/ha-$ha/bin/hass" ]; then
    uv venv -q --clear -p 3.14 "$cache/ha-$ha"
    uv pip install -q -p "$python" "homeassistant==$ha"
  fi
  # what Home Assistant would install by itself for the integrations this one names, and what the scripts import
  "$python" - "$here" > "$work/needs" <<'P'
import importlib.util, json, pathlib, sys
shipped = pathlib.Path(importlib.util.find_spec("homeassistant").submodule_search_locations[0]) / "components"
own = json.loads((pathlib.Path(sys.argv[1]) / "custom_components/lumilang/manifest.json").read_text())
todo = ["frontend", "onboarding", "template", "tts", *own["dependencies"], *own["after_dependencies"]]
seen, needs = set(), {*own["requirements"], "pillow", "websocket-client"}
while todo:
    if (name := todo.pop()) in seen or not (file := shipped / name / "manifest.json").exists():
        continue
    seen.add(name)
    manifest = json.loads(file.read_text())
    needs |= set(manifest.get("requirements", []))
    todo += manifest.get("dependencies", [])
print("\n".join(sorted(needs)))
P
  uv pip install -q -p "$python" -r "$work/needs"
}

panel_of() { # a released firmware's panel for Linux, built once; it loads a library from the folder it was built in
  local tag=$1 folder=$cache/panels/$1
  if [ ! -x "$folder/panel" ]; then
    rm -rf "$folder"
    again clone "$tag" "$folder/firmware"
    again git -C "$folder/firmware" submodule update -q --init --depth 1 lumilang-engine lumilang-tools lumilang-interfaces
    build "$folder/firmware" "$work/built" "$work/build-$tag.log"
    find "$folder/firmware" \( -type f -o -type l \) ! -name '*.so' -delete
    mv "$work/built" "$folder/panel"
  fi
}
clone() { rm -rf "$2"; git -c advice.detachedHead=false clone -q --depth 1 -b "$1" "$site/lumilang-firmware.git" "$2"; }
pinned() { (cd "$1" && FETCHDEP_CACHE=$cache/sources again "$builder" tools/fetchdep.py "$2"); }
build() { # FIRMWARE OUT LOG
  local lvgl cjson pin=plugin/test/deps/cjson.json
  [ -f "$1/$pin" ] || pin=plugin/plugins/samsung-proto/deps/cjson.json   # firmware before 2027-01-02
  lvgl=$(pinned "$1" lumilang-engine/host/deps/lvgl.json)
  cjson=$(pinned "$1" "$pin")
  (cd "$1" && env -u IDF_PATH LVGL_DIR="$lvgl" CJSON_DIR="$cjson" FETCHDEP_CACHE="$cache/sources" PATH="${builder%/*}:$PATH" \
    python3 plugin/host/live_panel.py --out "$2") > "$3" 2>&1 || { tail -40 "$3"; exit 1; }
}
integration_of() { # a released integration, as HACS installs it
  local out=$cache/integrations/$1
  if [ ! -d "$out" ]; then
    local zip
    zip=$(python3 "$here/scripts/release_file.py" "$1")  # kept between runs: a test's download is no home's
    mkdir -p "$work/unpacked/custom_components/lumilang"
    python3 -m zipfile -e "$zip" "$work/unpacked/custom_components/lumilang"
    mv "$work/unpacked" "$out"
  fi
}

# The first releases that pair by a code over Home Assistant's own port.
OLDEST_FIRMWARE=firmware-20261228-3b4c99ecc6ff
OLDEST_INTEGRATION=v0.4.4
builder=$cache/builder/bin/python   # what the firmware's build scripts need, so a build waits for no Home Assistant
[ -x "$builder" ] || { uv venv -q --clear -p 3.14 "$cache/builder" && again uv pip install -q -p "$builder" pyyaml; }
if [ "$side" = integration ]; then
  released_panel=$([ "$oldest" = --oldest ] && echo "$OLDEST_FIRMWARE" || echo "$last_firmware")
  released_integration=$last_integration
  set -- --panel "$released_panel=$cache/panels/$released_panel/panel" --plugin "this-change=$here" \
    --before-plugin "$last_integration=$cache/integrations/$last_integration"
else
  released_panel=$last_firmware
  released_integration=$([ "$oldest" = --oldest ] && echo "$OLDEST_INTEGRATION" || echo "$last_integration")
  set -- --panel "this-change=$work/panel" --plugin "$released_integration=$cache/integrations/$released_integration" \
    --before-panel "$last_firmware=$cache/panels/$last_firmware/panel"
fi
# All at once: after a release nothing is kept yet, and one after the other took a minute and a half longer.
jobs=()
home_assistant & jobs+=($!)
integration_of "$released_integration" & jobs+=($!)
panel_of "$released_panel" & jobs+=($!)
if [ "$side" = firmware ]; then build "$firmware" "$work/panel" "$work/build.log" & jobs+=($!); fi
for job in "${jobs[@]}"; do
  wait "$job" || { code=$?; kill "${jobs[@]}" 2> /dev/null || true; exit "$code"; }
done
HASS_BIN=$cache/ha-$ha/bin/hass PATH=$cache/ha-$ha/bin:$PATH "$python" "$here/scripts/versions_e2e.py" --workdir "$work/run" "$@"

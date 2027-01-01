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
released() { # REPO PATTERN -> the newest such tag
  git ls-remote --tags --refs "$site/$1.git" "$2" | sed 's#.*refs/tags/##' | sort -V | tail -1
}
last_firmware=$(released lumilang-firmware 'firmware-2*')
last_integration=$(released lumilang-homeassistant 'v[0-9]*')
ha=$(sed -n 's/^LATEST = "\(.*\)"$/\1/p' "$here/harness/stack.py")
if [ "$side" = key ]; then echo "$ha-$last_firmware-$last_integration"; exit; fi
mkdir -p "$cache/panels" "$cache/integrations"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python=$cache/ha-$ha/bin/python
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

panel_of() { # a released firmware's panel for Linux, built once; it loads a library from the folder it was built in
  local tag=$1 folder=$cache/panels/$1
  if [ ! -x "$folder/panel" ]; then
    rm -rf "$folder"
    git -c advice.detachedHead=false clone -q --depth 1 -b "$tag" "$site/lumilang-firmware.git" "$folder/firmware"
    git -C "$folder/firmware" submodule update -q --init --depth 1 lumilang-engine lumilang-tools lumilang-interfaces
    build "$folder/firmware" "$work/built"
    find "$folder/firmware" \( -type f -o -type l \) ! -name '*.so' -delete
    mv "$work/built" "$folder/panel"
  fi
}
pinned() { (cd "$1" && FETCHDEP_CACHE=$cache/sources python3 tools/fetchdep.py "$2"); }
build() {
  LVGL_DIR=$(pinned "$1" lumilang-engine/host/deps/lvgl.json)
  CJSON_DIR=$(pinned "$1" plugin/plugins/samsung-proto/deps/cjson.json)
  export LVGL_DIR CJSON_DIR FETCHDEP_CACHE=$cache/sources
  (cd "$1" && env -u IDF_PATH PATH="$cache/ha-$ha/bin:$PATH" python3 plugin/host/live_panel.py --out "$2") > "$work/build.log" 2>&1 || { tail -40 "$work/build.log"; exit 1; }
}
integration_of() { # a released integration, as HACS installs it
  local out=$cache/integrations/$1
  if [ ! -d "$out" ]; then
    curl -fsSL --retry 3 -o "$work/lumilang.zip" "$site/lumilang-homeassistant/releases/download/$1/lumilang.zip"
    mkdir -p "$work/unpacked/custom_components/lumilang"
    python3 -m zipfile -e "$work/lumilang.zip" "$work/unpacked/custom_components/lumilang"
    mv "$work/unpacked" "$out"
  fi
}

# The first releases that pair by a code over Home Assistant's own port.
OLDEST_FIRMWARE=firmware-20261228-3b4c99ecc6ff
OLDEST_INTEGRATION=v0.4.4
if [ "$side" = integration ]; then
  other=$([ "$oldest" = --oldest ] && echo "$OLDEST_FIRMWARE" || echo "$last_firmware")
  panel_of "$other"; integration_of "$last_integration"
  set -- --panel "$other=$cache/panels/$other/panel" --plugin "this-change=$here" \
    --before-plugin "$last_integration=$cache/integrations/$last_integration"
else
  other=$([ "$oldest" = --oldest ] && echo "$OLDEST_INTEGRATION" || echo "$last_integration")
  panel_of "$last_firmware"; integration_of "$other"
  build "$firmware" "$work/panel"
  set -- --panel "this-change=$work/panel" --plugin "$other=$cache/integrations/$other" \
    --before-panel "$last_firmware=$cache/panels/$last_firmware/panel"
fi
HASS_BIN=$cache/ha-$ha/bin/hass PATH=$cache/ha-$ha/bin:$PATH "$python" "$here/scripts/versions_e2e.py" --workdir "$work/run" "$@"

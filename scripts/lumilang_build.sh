#!/usr/bin/env bash
# The virtual panel's renderer, the libraries and the write-out, built from a lumilang-firmware checkout (deps/lumilang.json's commit, submodules included) into OUT:
#   OUT/virtual-panel.tgz       tools/websim/mkwebsim.py's bundle (render.wasm, wasi.js, panel.js, bundle.json, LICENSES), named for the firmware's version
#   OUT/ha-<version>.lib.json, OUT/std-<version>.lib.json   lumilang-engine's lumilang/lib/ha and lib/std, built by lumilang-tools' lumilanglib
#   OUT/write-out.js            lumilang-tools' write-out of a document for a panel (scripts/write_out_build.mjs)
#   scripts/lumilang_build.sh FIRMWARE_DIR OUT   (CI: .github/workflows/lumilang.yml). Needs python3, node, cc and wasi-sdk ($WASI_SDK); LVGL and cJSON from $LVGL_DIR and $CJSON_DIR, else the firmware's pins.
set -euxo pipefail
case "${1:-}" in -h|--help|"") sed -n 2,6p "$0"; exit 0;; esac
here=$(cd "$(dirname "$0")" && pwd)
firmware=$(cd "$1" && pwd)
out=$(mkdir -p "$2" && cd "$2" && pwd)
tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
cd "$firmware"
if [ -z "${LVGL_DIR:-}" ]; then
  tag=v$(sed -n 's/.*lvgl\/lvgl: *"[~^]*\([0-9.]*\)".*/\1/p' panel/main/idf_component.yml)
  git clone -q --depth 1 --branch "$tag" https://github.com/lvgl/lvgl.git "$tmp/lvgl"
  export LVGL_DIR=$tmp/lvgl
fi
python3 -m venv "$tmp/venv"
"$tmp/venv/bin/pip" install -q -r .github/ci-requirements.txt
export PATH="$tmp/venv/bin:$PATH"
if [ -z "${CJSON_DIR:-}" ]; then
  pin=plugin/test/deps/cjson.json
  [ -f "$pin" ] || pin=plugin/plugins/samsung-proto/deps/cjson.json   # firmware before 2027-01-02
  CJSON_DIR=$(python3 tools/fetchdep.py "$pin")
  export CJSON_DIR
fi
bash tools/npm_ci.sh
python3 tools/websim/mkwebsim.py --no-ref32 --no-2x "$tmp/sim"
# The version the firmware's shipped set carries, as its own CI names the bundle (build.yml's PANEL_SET).
set=$(sed -n 's/^  PANEL_SET: *//p' .github/workflows/build.yml)
# shellcheck disable=SC2086 # the set is a list of names
version=$(PLUG_BUILD=$(git rev-parse --short=7 HEAD) python3 plugin/plugc.py --target esp32s3 resolve $set | awk '$1 == "version" {print $2}')
[ -n "$version" ] || { echo "plugc.py resolve named no version for: $set" >&2; exit 1; }
python3 tools/websim/mkwebsim.py "$tmp/sim" --bundle "$version"
mv "$tmp/virtual-panel-$version.tgz" "$out/virtual-panel.tgz"
rm -f "$out"/ha-*.lib.json "$out"/std-*.lib.json
node_modules/.bin/lumilanglib build lumilang/lib/ha --out "$out"
node_modules/.bin/lumilanglib build lumilang/lib/std --out "$out"
npm install --silent --no-save --prefix "$tmp/esbuild" esbuild@0.25.12
node "$here/write_out_build.mjs" "$firmware" "$tmp/esbuild" "$out"
echo "lumilang-firmware $(git rev-parse HEAD): virtual panel $version and $(cd "$out" && echo ./*.lib.json write-out.js) in $out"

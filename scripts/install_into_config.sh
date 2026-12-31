#!/usr/bin/env bash
# Install lumilang at one ref into a Home Assistant config dir: download, back up, swap, say what is installed.
# usage: scripts/install_into_config.sh <lumilang.zip|tag|branch|sha|checkout dir> [config dir, default /config]
# A release's lumilang.zip is unpacked; a ref is fetched from GitHub (GITHUB_TOKEN for a private repo; a tag with a
# release installs the release's zip, since a tree from git holds no built Displays page); a directory is copied as it is
# checked out (build it first: scripts/build_frontend.sh).
# The installed copy carries .installed-from (sha, then ref), which Displays → Panels and the diagnostics show.
# Restart Home Assistant afterwards. Undo: move the printed backup back in place.
set -euo pipefail
REPO=${LUMILANG_HA_REPO:-lumilang/lumilang-homeassistant}
ref=${1:?usage: $0 <lumilang.zip|tag|branch|sha|checkout dir> [config dir]}
config=${2:-/config}
[ -d "$config" ] || { echo "no config dir at $config" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

zipfile=""
norelease=""
[ -f "$ref" ] && [ "${ref%.zip}" != "$ref" ] && zipfile=$ref
if [ -z "$zipfile" ] && [ ! -d "$ref" ]; then  # a tag with a release installs the release's zip
  auth=()
  [ -n "${GITHUB_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
  if why=$(curl -fsSL "${auth[@]}" -o "$work/release.zip" "https://github.com/$REPO/releases/download/$ref/lumilang.zip" 2>&1); then
    zipfile=$work/release.zip
  else
    norelease="no release zip for $ref (${why:-curl failed})"
  fi
fi
if [ -n "$zipfile" ]; then
  mkdir "$work/zip"
  python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$zipfile" "$work/zip"
  src=$work/zip
  [ -f "$src/.installed-from" ] || { echo "$ref is not a lumilang release zip (no .installed-from)" >&2; exit 1; }
  sha=$(sed -n 1p "$src/.installed-from")
  ref=$(sed -n 2p "$src/.installed-from")
elif [ -d "$ref" ]; then
  src=$ref/custom_components/lumilang
  sha=$(git -C "$ref" rev-parse HEAD)
  ref=$(git -C "$ref" describe --tags --exact-match 2>/dev/null || git -C "$ref" rev-parse --abbrev-ref HEAD)
else
  auth=()
  [ -n "${GITHUB_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
  sha=$(curl -fsSL "${auth[@]}" -H "Accept: application/vnd.github.sha" "https://api.github.com/repos/$REPO/commits/$ref") ||
    { echo "$ref is not a ref of $REPO (a private repo needs GITHUB_TOKEN)" >&2; exit 1; }
  curl -fsSL "${auth[@]}" "https://api.github.com/repos/$REPO/tarball/$sha" | tar -xzf - -C "$work"
  src=$(echo "$work"/*/custom_components/lumilang)
fi
[ -f "$src/manifest.json" ] || { echo "no custom_components/lumilang at $ref" >&2; exit 1; }
# The Displays page is built, not committed: a release zip carries it, a tree from git does not.
[ -f "$src/frontend/displays.js" ] || { echo "$ref has no built Displays page (displays.js)${norelease:+; $norelease}. Do this by hand: download lumilang.zip from the repository's releases page and run $0 lumilang.zip, or build a checkout with scripts/build_frontend.sh and run $0 <that checkout>" >&2; exit 1; }
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$src/manifest.json")

dest=$config/custom_components/lumilang
mkdir -p "$config/custom_components"
new=$config/.lumilang.new  # beside, not in, custom_components: HA would try to load it
rm -rf "$new"
cp -R "$src" "$new"
find "$new" -name __pycache__ -prune -exec rm -rf {} +
printf '%s\n%s\n' "$sha" "$ref" > "$new/.installed-from"
backup=""
if [ -d "$dest" ]; then
  was=$(head -c 12 "$dest/.installed-from" 2>/dev/null || echo unknown)
  mkdir -p "$config/lumilang_backups"
  backup=$config/lumilang_backups/$(date +%Y%m%d-%H%M%S)-$was
  mv "$dest" "$backup"
fi
mv "$new" "$dest"
echo "installed lumilang $version ($ref @ ${sha:0:12}) into $dest"
[ -n "$backup" ] && echo "previous copy: $backup"
echo "restart Home Assistant to load it"

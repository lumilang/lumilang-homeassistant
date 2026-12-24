#!/bin/sh
# The virtual panel's renderer into perf/bundle, each file checked against its bundle.json as the integration checks it.
#   sh perf/bundle.sh                          the renderer the integration ships (custom_components/lumilang/vendor)
#   VIRTUAL_PANEL_TGZ=FILE sh perf/bundle.sh   another tarball (scripts/lumilang_build.sh's, say)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tgz=${VIRTUAL_PANEL_TGZ:-$here/../../custom_components/lumilang/vendor/virtual-panel.tgz}
rm -rf "$here/bundle" && mkdir -p "$here/bundle"
tar -xzf "$tgz" -C "$here/bundle"
node -e "
const fs = require('fs'), c = require('crypto'), d = process.argv[1];
const b = JSON.parse(fs.readFileSync(d + '/bundle.json', 'utf8'));
for (const [n, f] of Object.entries(b.files)) if (c.createHash('sha256').update(fs.readFileSync(d + '/' + n)).digest('hex') !== f.sha256) throw new Error(n + ' differs from bundle.json');
console.log('virtual panel ' + b.fw + ' in ' + d);" "$here/bundle"

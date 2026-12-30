#!/bin/sh
# HA-7: one run per board in parallel (edges.mjs --only), then the matrix of them (--merge). Run from frontend/ (perf/parts.json).
mkdir -p perf/out
for b in dlc35010r esp32_8048s070c gc9a01 esp32_2432s024; do node perf/edges.mjs --only $b > "perf/out/edges-$b.log" 2>&1 & done
s=0; for j in $(jobs -p); do wait $j || s=1; done
node perf/edges.mjs --merge || s=1
cat perf/out/edges-*.log perf/out/edges.md; exit $s

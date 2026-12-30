#!/bin/bash
# HA-7: one run per board in parallel (edges.mjs --only), then the matrix of them (--merge). Run from frontend/ (perf/parts.json).
# Each board's pid is kept by name: `$(jobs -p)` lists nothing in sh, and the merge would run over empty results and pass.
mkdir -p perf/out
pids=()
for b in dlc35010r esp32_8048s070c gc9a01 esp32_2432s024; do node perf/edges.mjs --only $b > "perf/out/edges-$b.log" 2>&1 & pids+=($!); done
s=0; for p in "${pids[@]}"; do wait "$p" || s=1; done
for b in dlc35010r esp32_8048s070c gc9a01 esp32_2432s024; do test -s "perf/out/edges-$b.json" || { echo "edges: no result of $b"; s=1; }; done
node perf/edges.mjs --merge || s=1
cat perf/out/edges-*.log perf/out/edges.md; exit $s

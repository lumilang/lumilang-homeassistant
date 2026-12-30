/* One part of the CI job `perf`: runs the commands of perf/parts.json[part] in order, from frontend/, and fails when any failed.
 *   node perf/part.mjs <part>        (after `sh perf/bundle.sh` and `vite build --config perf/vite.config.ts`)
 * A command's `when` is the old step `if:`: "success" (default) is skipped once an earlier command of the part failed,
 * "not-cancelled" and "always" run anyway (a cancelled job kills this process, so the two are the same here). */
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

const part = process.argv[2];
const parts = JSON.parse(readFileSync(new URL("parts.json", import.meta.url), "utf8")).parts;
if (!parts[part]) { console.error(`perf part: no part "${part}" (${Object.keys(parts).join(", ")})`); process.exit(2); }
let failed = false;
const rows = [];
for (const { run, when = "success" } of parts[part]) {
  if (failed && when === "success") { rows.push([run, "skipped after a failure", 0]); console.log(`::group::${run} (skipped after an earlier failure)\n::endgroup::`); continue; }
  console.log(`::group::${run}`);
  const t0 = Date.now();
  const r = spawnSync("bash", ["-c", run], { stdio: "inherit" });
  const s = (Date.now() - t0) / 1000;
  console.log("::endgroup::");
  const ok = r.status === 0;
  if (!ok) { failed = true; console.log(`::error::${run} failed (${r.signal ?? `exit ${r.status}`}) after ${s.toFixed(0)} s`); }
  rows.push([run, ok ? "ok" : "FAILED", s]);
}
console.log(`\nperf part ${part}:\n` + rows.map(([c, v, s]) => `${v.padEnd(24)} ${s.toFixed(0).padStart(4)} s  ${c}`).join("\n"));
process.exit(failed ? 1 : 0);

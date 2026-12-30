// Issue #85 — bundle size budget.
//
// Fails `npm run build` when the FIRST-LOAD JavaScript regresses: the entry
// chunk is what every visitor downloads before anything renders, so that is
// the number a regression hurts. Route chunks loaded on demand are measured
// and reported, but only the total JS gets a (generous) ceiling so chunks
// cannot silently pile up either.
//
// Mechanism: a post-build assertion rather than a vitest test over dist/ —
// it runs on every `npm run build` without needing a prior build to exist,
// and rather than `build.chunkSizeWarningLimit`/`onwarn` in vite.config.ts,
// which only turns Rollup's generic warning into a failure and can't tell
// the entry chunk apart from an on-demand chunk. Budgets are env-overridable
// so an intentional bump can be staged (`BUNDLE_ENTRY_BUDGET_KB=…`) while
// the defaults fail closed.
//
// Baseline (pre-split, master): entry chunk 1,581.70 kB (~420 kB gzip),
// every page + ag-grid + react-simple-maps in one file.

import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const dist = join(process.cwd(), "dist", "assets");

// Default budgets, rounded up from the measured post-split build with
// headroom for normal iteration — not so loose they never fire.
const ENTRY_BUDGET_KB = Number(process.env.BUNDLE_ENTRY_BUDGET_KB ?? 300);
const TOTAL_BUDGET_KB = Number(process.env.BUNDLE_TOTAL_BUDGET_KB ?? 1900);

const kb = (bytes) => Math.round(bytes / 1024);

const js = readdirSync(dist)
  .filter((f) => f.endsWith(".js"))
  .map((f) => ({ name: f, bytes: statSync(join(dist, f)).size }));

const entry = js.find((c) => /^index-.*\.js$/.test(c.name));
if (!entry) {
  console.error("✗ bundle check: no entry chunk (index-*.js) found in dist/assets");
  process.exit(1);
}

const totalBytes = js.reduce((sum, c) => sum + c.bytes, 0);
const failures = [];

console.log("Bundle budget check (kB, minified):");
console.log(`  entry  ${entry.name.padEnd(30)} ${String(kb(entry.bytes)).padStart(6)} / ${ENTRY_BUDGET_KB}`);
for (const c of js.sort((a, b) => b.bytes - a.bytes)) {
  if (c === entry) continue;
  console.log(`  lazy   ${c.name.padEnd(30)} ${String(kb(c.bytes)).padStart(6)}`);
}
console.log(`  total  ${"(all JS chunks)".padEnd(30)} ${String(kb(totalBytes)).padStart(6)} / ${TOTAL_BUDGET_KB}`);

if (entry.bytes > ENTRY_BUDGET_KB * 1024) {
  failures.push(
    `entry chunk ${kb(entry.bytes)} kB exceeds the ${ENTRY_BUDGET_KB} kB first-load budget ` +
      `(was ~${Math.round(1581700 / 1024)} kB before issue #85). ` +
      `If the growth is intentional, re-set BUNDLE_ENTRY_BUDGET_KB for one build and update the default here.`,
  );
}
if (totalBytes > TOTAL_BUDGET_KB * 1024) {
  failures.push(`total JS ${kb(totalBytes)} kB exceeds the ${TOTAL_BUDGET_KB} kB budget`);
}

if (failures.length > 0) {
  for (const f of failures) console.error(`✗ ${f}`);
  process.exit(1);
}
console.log("✓ bundle budgets met");

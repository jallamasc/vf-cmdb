// Issue #84 — automated accessibility gate over the redesigned pages.
//
// Choice: wire `axe-core` directly instead of `vitest-axe`. vitest-axe (last
// published years ago) only contributes a `toHaveNoViolations` matcher, but
// the gate needs custom severity semantics — fail on critical, report
// serious, ignore moderate/minor — and its own WCAG 2.2 ruleset, which means
// post-processing `AxeResults` ourselves anyway. Direct axe-core keeps one
// small, explicit helper instead of a stale matcher we would bypass.
//
// Known limit of the virtual-DOM environment: `color-contrast` comes back
// "incomplete" under happy-dom (it has no layout engine, so text/background
// geometry cannot be measured). This gate therefore enforces the structural,
// ARIA and keyboard rules of WCAG 2.2 AA; contrast still needs the
// browser-based review pass (see the wcag-accessibility discipline).
import axe, { type AxeResults, type Result } from "axe-core";
import { expect } from "vitest";

// Default axe rules cover WCAG 2.0/2.1 A+AA; the wcag22* tags add the rules
// axe knows for WCAG 2.2. This is the EN 301 549 / EAA bar the gate enforces.
const RULE_TAGS = [
  "wcag2a",
  "wcag2aa",
  "wcag21a",
  "wcag21aa",
  "wcag22a",
  "wcag22aa",
];

export interface A11yGateResult {
  critical: Result[];
  serious: Result[];
  minor: Result[];
  raw: AxeResults;
}

/**
 * A deliberate, recorded exception to the gate — never a global rule
 * disable. `on` is matched against the axe target selectors of each failing
 * node; `why` documents the trade so the next reader can judge it.
 */
export interface A11yTrade {
  rule: string;
  on: string;
  why: string;
}

export async function auditA11y(container: HTMLElement): Promise<A11yGateResult> {
  const raw = await axe.run(container, {
    runOnly: { type: "tag", values: RULE_TAGS },
  });
  const byImpact = (impact: string) =>
    raw.violations.filter((v) => v.impact === impact);
  return {
    critical: byImpact("critical"),
    serious: byImpact("serious"),
    minor: byImpact("moderate").concat(byImpact("minor")),
    raw,
  };
}

function describeViolation(v: Result): string {
  const nodes = v.nodes
    .slice(0, 3)
    .map((n) => `    - ${n.target.join(" ") || "(root)"}`)
    .join("\n");
  const more =
    v.nodes.length > 3 ? `\n    … and ${v.nodes.length - 3} more` : "";
  return `  [${v.impact}] ${v.id} — ${v.help}\n${nodes}${more}\n    ${v.helpUrl}`;
}

/**
 * The gate (issue #84): assert ZERO critical violations and let the test
 * fail with a readable report; log serious violations as warnings without
 * failing, so the gate stays a signal rather than noise. Moderate/minor
 * findings are out of scope for this gate.
 */
export async function expectNoCriticalA11yViolations(
  container: HTMLElement,
  label: string,
  trades: A11yTrade[] = [],
): Promise<A11yGateResult> {
  const { critical: found, serious, minor, raw } = await auditA11y(container);

  // Split criticals into "recorded trade" and "must fix" without ever
  // touching the rule configuration itself.
  const failing: Result[] = [];
  for (const v of found) {
    const trade = trades.find(
      (t) =>
        t.rule === v.id &&
        v.nodes.some((n) =>
          n.target.some((sel) => typeof sel === "string" && sel.includes(t.on))
        ),
    );
    if (trade) {
      console.warn(
        `[a11y gate] <${label}> recorded trade: ${v.id} on ${trade.on} — ${trade.why}`,
      );
    } else {
      failing.push(v);
    }
  }
  const critical = failing;

  const parts: string[] = [];
  if (critical.length) {
    parts.push(
      `  critical (${critical.length}) — these FAIL the gate:\n${critical
        .map(describeViolation)
        .join("\n")}`,
    );
  }
  if (serious.length) {
    parts.push(
      `  serious (${serious.length}) — reported, not failing (fix forward):\n${serious
        .map(describeViolation)
        .join("\n")}`,
    );
  }

  if (serious.length) {
    console.warn(`[a11y gate] <${label}> serious findings:\n${parts.join("\n\n")}`);
  }
  // Custom message is only shown on failure, so passing stays quiet.
  expect(critical, parts.length ? `axe a11y gate on <${label}>:\n${parts.join("\n\n")}` : "").toHaveLength(0);

  return { critical, serious, minor, raw };
}

export { axe };

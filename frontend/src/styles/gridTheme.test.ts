/**
 * #69 — AG Grid dark-mode theme: durable structural + contrast assertions.
 *
 * jsdom/happy-dom cannot resolve custom properties or color-mix(), so these
 * tests assert on the CSS text itself:
 *
 *   PROVES — that both the light grid block and BOTH dark mechanism blocks
 *   ([data-theme="dark"] and prefers-color-scheme) declare the full set of
 *   --ag-* overrides; that no grid-scoped --ag-* rule hard-codes a white/
 *   light literal that would leak into dark mode; that every zone chip has
 *   dark counterparts; and (by re-implementing WCAG relative-luminance +
 *   sRGB color-mix arithmetic over the token values in tokens.css) that every
 *   colour pair that actually appears inside grid cells measures ≥ 4.5:1 in
 *   BOTH themes.
 *
 *   DOES NOT PROVE — the runtime cascade (that the bundler emits these rules
 *   after ag-grid's own theme defaults, or that AG Grid consumes the vars the
 *   way its CSS does). Those are pinned by deliberate specificity bumps in
 *   index.css and were verified against ag-grid-community@32.3.9's stylesheet.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

// vitest runs from the frontend root; happy-dom's import.meta.url is not file:
// scheme, so resolve relative to cwd instead.
const indexCss = readFileSync(resolve(process.cwd(), "src/index.css"), "utf8");
const tokensCss = readFileSync(resolve(process.cwd(), "src/styles/tokens.css"), "utf8");

/** Extract the body of the first rule whose selector matches `sel`. */
function ruleBody(css: string, sel: string): string | null {
  const at = css.indexOf(sel);
  if (at < 0) return null;
  let depth = 0, start = css.indexOf("{", at);
  for (let i = start; i < css.length; i++) {
    if (css[i] === "{") depth++;
    else if (css[i] === "}") { depth--; if (depth === 0) return css.slice(start + 1, i); }
  }
  return null;
}

const REQUIRED_AG_VARS = [
  "--ag-background-color", "--ag-foreground-color", "--ag-data-color",
  "--ag-secondary-foreground-color", "--ag-header-foreground-color",
  "--ag-icon-font-color", "--ag-disabled-foreground-color", "--ag-active-color",
  "--ag-header-background-color", "--ag-subheader-background-color",
  "--ag-control-panel-background-color", "--ag-panel-background-color",
  "--ag-menu-background-color", "--ag-tooltip-background-color",
  "--ag-side-button-selected-background-color", "--ag-chip-background-color",
  "--ag-odd-row-background-color", "--ag-row-hover-color",
  "--ag-selected-row-background-color", "--ag-column-hover-color",
  "--ag-range-selection-background-color", "--ag-range-selection-border-color",
  "--ag-border-color", "--ag-secondary-border-color", "--ag-row-border-color",
  "--ag-menu-border-color", "--ag-panel-border-color",
  "--ag-header-column-separator-color", "--ag-header-column-resize-handle-color",
  "--ag-input-border-color", "--ag-input-focus-border-color",
  "--ag-input-border-color-invalid", "--ag-invalid-color",
  "--ag-input-disabled-background-color", "--ag-input-disabled-border-color",
  "--ag-checkbox-background-color", "--ag-checkbox-checked-color",
  "--ag-checkbox-unchecked-color", "--ag-modal-overlay-background-color",
  "--ag-row-loading-skeleton-effect-color", "--ag-popup-shadow",
  "--ag-card-shadow", "--ag-font-family", "--ag-font-size",
  "--ag-border-radius", "--ag-wrapper-border-radius",
];

const LIGHT_SEL = "html .ag-theme-quartz";
const DARK_SELS = [
  '[data-theme="dark"] .ag-theme-quartz',
  ':root:not([data-theme="light"]) .ag-theme-quartz', // inside @media dark
];

function declaredVars(body: string): Set<string> {
  return new Set([...body.matchAll(/(--ag-[a-z0-9-]+)\s*:/g)].map((m) => m[1]));
}

describe("#69 AG Grid theme mapping", () => {
  it("declares the full --ag-* mapping on the light grid block", () => {
    const body = ruleBody(indexCss, LIGHT_SEL);
    expect(body).toBeTruthy();
    const have = declaredVars(body!);
    const missing = REQUIRED_AG_VARS.filter((v) => !have.has(v));
    expect(missing).toEqual([]);
  });

  it.each(DARK_SELS)("declares the same --ag-* set in the dark block %s", (sel) => {
    const body = ruleBody(indexCss, sel);
    expect(body).toBeTruthy();
    const have = declaredVars(body!);
    const missing = REQUIRED_AG_VARS.filter((v) => !have.has(v));
    expect(missing).toEqual([]);
    // drift guard: dark must not declare extra/dropped vars vs light
    const lightVars = declaredVars(ruleBody(indexCss, LIGHT_SEL)!);
    const darkOnly = [...have].filter((v) => !lightVars.has(v));
    const lightOnly = [...lightVars].filter((v) => !have.has(v));
    expect({ darkOnly, lightOnly }).toEqual({ darkOnly: [], lightOnly: [] });
  });

  it("never hard-codes a white/light literal in a grid-scoped --ag-* rule", () => {
    // every declaration line setting an --ag-* var inside the grid theme blocks
    const lines = indexCss.match(/--ag-[a-z0-9-]+\s*:\s*[^;]+;/g) ?? [];
    // near-white hex in ANY length: 3-digit (#fff), 6-digit (#ffffff) and
    // 6-digit near-whites (#f8fafc, #fefefe) — [#f][8-9a-f]{2,5} + word boundary
    // catches all of them (a shorter \b never falls out mid-hex).
    const offenders = lines.filter((l) =>
      /#f[8-9a-f]{2,5}\b|white/i.test(l) && !/var\(/.test(l)
    );
    expect(offenders).toEqual([]);
  });

  it("fails if a dark mechanism block hard-codes a light literal", () => {
    // Regression guard: a `#ffffff` (or #f8fafc/#fefefe/white) painted inside a
    // dark-scoped grid rule would glare on the dark surface. Scan every
    // background/colour declaration in both dark blocks (not just --ag-* lines,
    // so a hard-coded chip/cell rule can't slip through either).
    for (const sel of DARK_SELS) {
      const body = ruleBody(indexCss, sel);
      expect(body, sel).toBeTruthy();
      const offenders = [...body!.matchAll(/(?:^|[{;])\s*(?:background|background-color|color)\s*:\s*[^;]+;/g)]
        .map((m) => m[0])
        .filter((l) => /#f[8-9a-f]{2,5}\b|white/i.test(l) && !/var\(/.test(l));
      expect(offenders, `light literal in dark block ${sel}`).toEqual([]);
    }
  });

  it("remaps in-cell utility text to AA-safe tokens (both themes)", () => {
    const slate = ruleBody(indexCss, ".ag-theme-quartz .text-slate-500");
    expect(slate).toContain("var(--color-text-muted)");
    const err = ruleBody(indexCss, ".ag-theme-quartz .text-error");
    expect(err).toContain("var(--color-error-text)");
  });

  it("gives every hard-coded zone chip a dark counterpart in both mechanisms", () => {
    const zones = [...indexCss.matchAll(/^\.zone-(\w[\w-]*)\s*\{/gm)].map((m) => m[1]);
    expect(zones.length).toBeGreaterThanOrEqual(11);
    for (const z of zones) {
      if (z === "management") continue; // token-based; flips with the theme
      for (const sel of [`[data-theme="dark"] .ag-theme-quartz .zone-${z}`,
                         `:root:not([data-theme="light"]) .ag-theme-quartz .zone-${z}`]) {
        const body = ruleBody(indexCss, sel);
        expect(body, `dark rule for zone-${z} (${sel})`).toBeTruthy();
        expect(body).toContain("var(--color-surface)");
        expect(body).not.toMatch(/background:\s*#/);
      }
    }
  });
});

/* ----------------------------------------------------------------------- */
/* Token-level WCAG contrast arithmetic (jsdom can't compute color-mix).    */
/* ----------------------------------------------------------------------- */

type RGB = [number, number, number];

function parseColor(c: string): RGB {
  c = c.trim();
  if (c.startsWith("#") && c.length === 7)
    return [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)];
  const m = c.match(/rgba?\(([^)]+)\)/);
  if (m) return m[1]!.split(",").slice(0, 3).map(Number) as RGB;
  throw new Error(`unparseable colour: ${c}`);
}

function srgbLuminance([r, g, b]: RGB): number {
  const f = (v: number) => {
    v /= 255;
    return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function contrastRatio(fg: RGB, bg: RGB): number {
  const [hi, lo] = [srgbLuminance(fg), srgbLuminance(bg)].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
}

/** color-mix(in srgb, a P%, b) with sRGB interpolation. */
function colorMix(a: string, pct: number, b: string): RGB {
  const [A, B] = [parseColor(a), parseColor(b)].map((c) => c) as [RGB, RGB];
  const w = pct / 100;
  return A.map((v, i) => Math.round(v * w + B[i] * (1 - w))) as RGB;
}

/** Composite a translucent colour (rgba(r,g,b,a)) over an opaque one. */
function over(fg: string | RGB, bg: RGB): RGB {
  if (Array.isArray(fg)) return fg as RGB;
  if (!fg.includes("(")) return parseColor(fg); // opaque hex/rgb literal
  const m = fg.match(/rgba?\(([^)]+)\)/)!;
  const parts = m[1]!.split(",").map(Number);
  const a = parts[3] ?? 1;
  return parts.slice(0, 3).map((v, i) => Math.round(v * a + bg[i] * (1 - a))) as RGB;
}

function tokensFrom(block: string): Record<string, string> {
  const t: Record<string, string> = {};
  for (const m of block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) t["--" + m[1]] = m[2]!.trim();
  return t;
}

const LIGHT_TOKENS = tokensFrom(tokensCss.slice(tokensCss.indexOf(":root {"), tokensCss.indexOf("/* Dark mode colors")));
const DARK_TOKENS = tokensFrom(tokensCss.slice(tokensCss.indexOf('[data-theme="dark"] {'), tokensCss.indexOf('[data-theme="light"] {')));

function resolveToken(T: Record<string, string>, name: string): string {
  let v = T[name];
  if (!v) throw new Error(`token ${name} not defined`);
  while (v.startsWith("var(")) v = T[v.slice(4, -1).trim()];
  return v;
}

/** Derived in-cell backgrounds, exactly as index.css declares them.
 *  Odd rows equal the normal row in BOTH themes (AG default, no striping);
 *  light uses AG Grid's default interaction strengths (hover 12%, selected
 *  8%), dark keeps its own (hover 8%, selected 10%). */
function gridSurfaces(T: Record<string, string>, dark: boolean) {
  const surface = resolveToken(T, "--color-surface");
  const primary = resolveToken(T, "--color-primary-500");
  return {
    cell: parseColor(surface),
    odd: parseColor(surface),
    hover: over(colorMix(primary, dark ? 8 : 12, surface), parseColor(surface)),
    selected: over(colorMix(primary, dark ? 10 : 8, surface), parseColor(surface)),
    generated: over(resolveToken(T, "--color-warning-subtle"), parseColor(surface)),
  };
}

describe("#69 in-cell contrast (measured against tokens.css in both themes)", () => {
  const zonesLight: Record<string, [string, string]> = {};
  for (const m of indexCss.matchAll(/^\.zone-(\w[\w-]*)\s*\{\s*background:([^;]+);\s*color:([^;]+);\s*\}/gm))
    zonesLight[m[1]!] = [m[2]!.trim(), m[3]!.trim()];
  const zonesDark: Record<string, [string, string]> = {};
  for (const m of indexCss.matchAll(
    /\[data-theme="dark"\] \.ag-theme-quartz \.zone-(\w[\w-]*)\s*\{\s*background:\s*color-mix\(in srgb, (#[0-9a-f]{6}) 22%, var\(--color-surface\)\);\s*color:(#[0-9a-f]{6});\s*\}/g
  ))
    zonesDark[m[1]!] = [m[2]!, m[3]!];

  it.each([
    ["light", LIGHT_TOKENS, false],
    ["dark", DARK_TOKENS, true],
  ])("keeps every in-cell text pair at AA (4.5:1) in %s", (theme, T, dark) => {
    const s = gridSurfaces(T, dark);
    const text = parseColor(resolveToken(T, "--color-text"));
    const muted = parseColor(resolveToken(T, "--color-text-muted"));
    const secondary = parseColor(resolveToken(T, "--color-text-secondary"));
    const errText = parseColor(resolveToken(T, "--color-error-text"));
    const warnInk = parseColor(resolveToken(T, "--color-warning-800"));
    const pairs: [string, RGB, RGB][] = [
      ["plain text", text, s.cell], ["plain text / odd row", text, s.odd],
      ["muted text (roCol)", muted, s.cell], ["muted / odd row", muted, s.odd],
      ["muted / hover", muted, s.hover], ["muted / selected", muted, s.selected],
      ["secondary (utilisation numbers)", secondary, s.cell],
      ["secondary / odd row", secondary, s.odd], ["secondary / selected", secondary, s.selected],
      ["error text (guarded in-cell path)", errText, s.cell],
      ["error text / odd row", errText, s.odd],
      ["generated-cell amber text", warnInk, s.generated],
    ];
    for (const z of Object.keys(zonesLight)) {
      if (z === "management") {
        pairs.push(["zone-management chip",
          parseColor(resolveToken(T, "--color-primary-800")),
          parseColor(resolveToken(T, "--color-primary-100"))]);
      } else if (dark) {
        const [hue, ink] = zonesDark[z]!;
        pairs.push([`zone-${z} chip`,
          parseColor(ink),
          colorMix(hue, 22, resolveToken(T, "--color-surface"))]);
      } else {
        const [a, b] = zonesLight[z]!;
        // #65 moved the zone colours into tokens.css, so index.css now
        // references them as var(--zone-*-bg/fg) instead of holding literals:
        // resolve the reference through the theme's tokens (the ratio is
        // symmetric, so the fg/bg order here does not matter).
        const resolveRef = (v: string) =>
          v.startsWith("var(") ? resolveToken(T, v.slice(4, -1).trim()) : v;
        pairs.push([`zone-${z} chip`, parseColor(resolveRef(a)), parseColor(resolveRef(b))]);
      }
    }
    const measured = Object.fromEntries(pairs.map(([l, f, b]) => [l, contrastRatio(f, b)]));
    for (const [label, r] of Object.entries(measured))
      if (r < 4.5) throw new Error(`${theme} in-cell pair "${label}" = ${r.toFixed(2)}:1 (< 4.5 AA)`);
    // the raw --color-error is a UI colour (borders/icons): 3:1 floor
    expect(contrastRatio(parseColor(resolveToken(T, "--color-error")), s.cell)).toBeGreaterThanOrEqual(3);
  });
});

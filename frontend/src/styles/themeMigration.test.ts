/**
 * #68 — token migration of the components/pages the #28 redesign never
 * reached, plus the SVG diagram palettes and the topology VLAN edge.
 *
 * jsdom/happy-dom cannot resolve custom properties or the cascade, so this is
 * a TEXT-LEVEL test over the real files, following the pattern
 * styles/gridTheme.test.ts uses:
 *
 *   PROVES — that every file migrated in #68 contains no raw hex colour and
 *   no Tailwind palette literal (any slate-N/blue-N/red-N/rose-N/amber-N/
 *   green-N step, i.e. anything that would NOT flip under [data-theme=dark]);
 *   that the
 *   two new tokens (--color-edge-vlan, --color-success-subtle-text) are
 *   declared in the light block AND in BOTH dark mechanisms
 *   ([data-theme="dark"] and the prefers-color-scheme guard block); and — by
 *   re-implementing WCAG relative luminance and alpha compositing over the
 *   token values in tokens.css — that every colour pair the migrated surfaces
 *   actually render text with measures ≥ 4.5:1 (AA) in BOTH themes.
 *
 *   DOES NOT PROVE — the runtime cascade: that Tailwind emits the var()-
 *   backmapped utilities, that the browser resolves them inside SVG
 *   presentation attributes and style objects, or that a rendered dark
 *   surface is actually dark (a token could resolve to something unexpected
 *   at runtime). That last part is pinned by the browser screenshots from the
 *   #64/#69 passes and by the component tests that assert token references,
 *   not hexes (components/RegionMap.test.tsx).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

const tokensCss = readFileSync(
  resolve(process.cwd(), "src/styles/tokens.css"),
  "utf8"
);

// Every file migrated by #68. If you migrate another one, add it here.
const MIGRATED_FILES = [
  // Tailwind colour literals -> tokens
  "components/SiteFilter.tsx",
  "components/SequenceGapHelper.tsx",
  "components/RackSlotEditor.tsx",
  "components/AutomationTab.tsx",
  "components/CredentialField.tsx",
  "components/VersionFooter.tsx",
  "components/DeviceOverviewForm.tsx",
  "components/StencilLibraryPicker.tsx",
  "components/ColumnManager.tsx",
  "components/ConnectPanel.tsx",
  "components/ThemeNamePicker.tsx",
  "components/CityAirportField.tsx",
  "components/AnchorEditor.tsx",
  "components/HardwareSpecPanel.tsx",
  "components/StencilField.tsx",
  "components/PhotoField.tsx",
  "components/BlueprintField.tsx",
  "components/EntityTypeDetailPanel.tsx",
  "components/RegionMap.tsx",
  "pages/PortConfigView.tsx",
  "pages/PatchPanelView.tsx",
  "pages/Naming.tsx",
  // raw hex in SVG fills/strokes -> var() tokens
  "components/PatchPanelDiagramSVG.tsx",
  "components/PortConfigDiagramSVG.tsx",
  "components/PowerDiagramSVG.tsx",
  // the one remaining literal violet edge
  "pages/Topology.tsx",
];

/** Strip // line comments and /* *​/ block comments so doc mentions like
 *  "violet-400" or "slate-400 (was #94a3b8)" don't trip the literal scan. */
function stripComments(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/(^|\n)\s*\/\/[^\n]*/g, "\n");
}

// Any Tailwind palette step literal — none of these flip under
// [data-theme=dark], which is exactly what #68 exists to fix.
const PALETTE_LITERAL =
  /\b(slate|blue|red|rose|amber|green|emerald|orange|yellow|purple|violet|indigo|pink|teal|cyan|sky|gray|grey|zinc|lime|fuchsia|stone)-\d{2,3}\b/;
// Raw hex of any length (3–8 digits), inside the code (not comments).
const RAW_HEX = /#[0-9a-fA-F]{3,8}\b/;

describe("#68 migrated files carry no theme-dead colour literals", () => {
  it.each(MIGRATED_FILES)("has no raw hex or palette literal in %s", (file) => {
    const src = readFileSync(resolve(process.cwd(), "src", file), "utf8");
    const code = stripComments(src);
    const hexHits = code.match(new RegExp(RAW_HEX, "g")) ?? [];
    const paletteHits = code.match(new RegExp(PALETTE_LITERAL, "g")) ?? [];
    expect(
      { hex: hexHits, palette: paletteHits },
      `${file} still carries theme-dead colour literals`
    ).toEqual({ hex: [], palette: [] });
  });

  it("keeps Topology's edge map on tokens (the #64 follow-up violet)", () => {
    const src = stripComments(
      readFileSync(resolve(process.cwd(), "src/pages/Topology.tsx"), "utf8")
    );
    expect(src).toContain('vlan: "var(--color-edge-vlan)"');
    expect(src).not.toContain("#8b5cf6");
  });

  it("keeps the RegionMap diagram on tokens (the #64 audit's #dc2626)", () => {
    const src = stripComments(
      readFileSync(resolve(process.cwd(), "src/components/RegionMap.tsx"), "utf8")
    );
    expect(src).toContain('fill={isFocused ? "var(--color-primary-600)" : "var(--color-error-strong)"}');
    expect(src).toContain('"var(--color-neutral-400)"'); // was stroke #94a3b8
  });
});

/* ----------------------------------------------------------------------- */
/* Structural: the two new tokens exist in light AND both dark mechanisms.  */
/* ----------------------------------------------------------------------- */

function blockBetween(css: string, start: string, end: string): string {
  const a = css.indexOf(start);
  const b = css.indexOf(end, a);
  if (a < 0 || b < 0) throw new Error(`tokens.css: cannot slice ${start}`);
  return css.slice(a, b);
}

const LIGHT = blockBetween(tokensCss, ":root {", "/* Dark mode colors");
const DARK_MEDIA = blockBetween(
  tokensCss,
  ':root:not([data-theme="light"]) {',
  "/* Manual theme override"
);
const DARK_CLASS = blockBetween(
  tokensCss,
  '[data-theme="dark"] {',
  '[data-theme="light"] {'
);

describe("#68 new tokens are declared in both dark mechanisms", () => {
  const NEW_TOKENS = ["--color-edge-vlan", "--color-success-subtle-text"];

  it("declares them in the light :root block", () => {
    for (const t of NEW_TOKENS) expect(LIGHT).toContain(`${t}:`);
    expect(LIGHT).toContain("--color-warning-strong-text:");
  });

  it.each([
    ["prefers-color-scheme guard", DARK_MEDIA],
    ['[data-theme="dark"] override', DARK_CLASS],
  ])("declares the dark overrides in %s", (_label, block) => {
    // Light values that must flip get an explicit dark declaration; the
    // solid-warning ink deliberately does not (same fill in both themes).
    expect(block).toContain("--color-edge-vlan: #a78bfa");
    expect(block).toContain("--color-success-subtle-text: #6ee7b7");
    expect(block).not.toContain("--color-warning-strong-text");
  });
});

/* ----------------------------------------------------------------------- */
/* WCAG contrast arithmetic over the token values (jsdom can't compute the  */
/* cascade — same approach as gridTheme.test.ts's in-cell check).           */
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

/** Composite a translucent colour over an opaque one (subtle tints over the
 *  dark surface). */
function over(fg: string, bg: RGB): RGB {
  if (!fg.includes("(")) return parseColor(fg);
  const parts = fg.match(/rgba?\(([^)]+)\)/)![1]!.split(",").map(Number);
  const a = parts[3] ?? 1;
  return parts.slice(0, 3).map((v, i) => Math.round(v * a + bg[i]! * (1 - a))) as RGB;
}

function tokensFrom(block: string): Record<string, string> {
  const t: Record<string, string> = {};
  for (const m of block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) t["--" + m[1]] = m[2]!.trim();
  return t;
}

function resolveToken(T: Record<string, string>, name: string): string {
  let v = T[name];
  if (!v) throw new Error(`token ${name} not defined`);
  while (v.startsWith("var(")) v = T[v.slice(4, -1).trim()];
  return v;
}

describe("#68 text pairs the migrated surfaces render, per theme (AA 4.5:1)", () => {
  it.each([
    ["light", LIGHT_TOKENS(), false],
    ["dark", DARK_TOKENS(), true],
  ])("keeps every migrated text pair at AA in %s", (theme, T, dark) => {
    const surface = resolveToken(T, "--color-surface");
    const surfaceRgb = parseColor(surface);
    const bg = parseColor(resolveToken(T, "--color-background"));
    // Subtle status tints composite over the surface in dark mode.
    const errSubtle = over(resolveToken(T, "--color-error-subtle"), surfaceRgb);
    const okSubtle = over(resolveToken(T, "--color-success-subtle"), surfaceRgb);
    const warnSubtle = over(resolveToken(T, "--color-warning-subtle"), surfaceRgb);

    const pairs: [string, string, RGB][] = [
      // error text: alert banners (bg-red-100/text-red-800), inline errors
      ["error text / error-subtle banner", resolveToken(T, "--color-error-text"), errSubtle],
      ["error text / plain surface", resolveToken(T, "--color-error-text"), surfaceRgb],
      // solid error button (bg-error-strong + white)
      ["white / error-strong fill", "#ffffff", parseColor(resolveToken(T, "--color-error-strong"))],
      // success pill (bg-success-subtle) and plain "saved" text
      ["success-subtle text / success-subtle", resolveToken(T, "--color-success-subtle-text"), okSubtle],
      ["success-subtle text / plain surface", resolveToken(T, "--color-success-subtle-text"), surfaceRgb],
      // solid success button (bg-success + success-text ink)
      ["success-text / success fill", resolveToken(T, "--color-success-text"), parseColor(resolveToken(T, "--color-success"))],
      // warning pill and warning text on plain surfaces
      ["warning-800 / warning-subtle", resolveToken(T, "--color-warning-800"), warnSubtle],
      ["warning-800 / plain surface", resolveToken(T, "--color-warning-800"), surfaceRgb],
      // solid warning buttons (bg-warning + strong ink)
      ["warning-strong-text / warning fill", resolveToken(T, "--color-warning-strong-text"), parseColor(resolveToken(T, "--color-warning"))],
      // SVG diagram legend text on their token surfaces
      ["svg text / neutral-100 panel", resolveToken(T, "--color-neutral-700"), parseColor(resolveToken(T, "--color-neutral-100"))],
      // Port-number labels in the three diagram SVGs use text-muted (the
      // raw neutral-500 they had before is only 4.34:1 on neutral-100).
      ["svg label (text-muted) / neutral-100 panel", resolveToken(T, "--color-text-muted"), parseColor(resolveToken(T, "--color-neutral-100"))],
      ["svg secondary / neutral-100 panel", resolveToken(T, "--color-text-secondary"), parseColor(resolveToken(T, "--color-neutral-100"))],
      ["svg tooltip text / overlay", resolveToken(T, "--color-text"), parseColor(resolveToken(T, "--color-surface-overlay"))],
      // disabled state (exempt) still asserted as UI-visible for info
    ];

    const measured: Record<string, number> = {};
    for (const [label, fg, bgColor] of pairs) {
      const r = contrastRatio(parseColor(fg), bgColor);
      measured[label] = r;
      if (r < 4.5)
        throw new Error(`${theme} pair "${label}" = ${r.toFixed(2)}:1 (< 4.5 AA)`);
    }

    // Graphical/edge pairs need only the 3:1 UI floor (WCAG 1.4.11):
    // the VLAN topology edge, the RegionMap selected-country fill, and the
    // --color-error raw hue used for borders/dots.
    const uiFloor: [string, string, RGB][] = [
      ["edge-vlan / background", resolveToken(T, "--color-edge-vlan"), dark ? bg : parseColor(resolveToken(T, "--color-neutral-100"))],
      ["primary-600 / neutral-200 country", resolveToken(T, "--color-primary-600"), parseColor(resolveToken(T, "--color-neutral-200"))],
      ["error hue / surface (borders, dots)", resolveToken(T, "--color-error"), surfaceRgb],
    ];
    for (const [label, fg, bgColor] of uiFloor) {
      const r = contrastRatio(parseColor(fg), bgColor);
      measured[label] = r;
      if (r < 3)
        throw new Error(`${theme} UI pair "${label}" = ${r.toFixed(2)}:1 (< 3:1)`);
    }
    expect(Object.keys(measured).length).toBeGreaterThan(10);
  });
});

/* Token block slices are used above — keep the helpers close to their use.
 * The dark theme is the light block + the [data-theme="dark"] overrides:
 * tokens deliberately NOT overridden (solid fills like --color-error-strong,
 * --color-success, --color-warning, --color-warning-strong-text,
 * --color-success-text) keep their light value in dark mode too. */
const BASE_TOKENS = tokensFrom(LIGHT);
function LIGHT_TOKENS(): Record<string, string> {
  return BASE_TOKENS;
}
function DARK_TOKENS(): Record<string, string> {
  return { ...BASE_TOKENS, ...tokensFrom(DARK_CLASS) };
}

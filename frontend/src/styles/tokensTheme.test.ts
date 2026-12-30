/**
 * #76 — token-level theme override: durable structural assertions.
 *
 * jsdom/happy-dom cannot evaluate the cascade — no real layout engine, so
 * @media queries, specificity and source-order ties are never resolved at
 * import time (gridTheme.test.ts explains the same limitation). These tests
 * therefore assert on the CSS text of the real tokens.css:
 *
 *   PROVES — that the prefers-color-scheme: dark block in tokens.css is
 *   guarded with :not([data-theme="light"]), so an explicit light choice on
 *   <html> beats an OS dark preference for the token palette; that the block
 *   contains no unguarded bare `:root {` rule; and that [data-theme="light"]
 *   only re-declares color-scheme (i.e. it is NOT load-bearing for the light
 *   palette — the :root defaults are, and only the guard protects them).
 *
 *   DOES NOT PROVE — runtime rendering. The four OS×choice combinations still
 *   need a human/browser check; a text assertion can only pin the structure
 *   that produces the cascade, not the computed styles.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

// vitest runs from the frontend root; happy-dom's import.meta.url is not file:
// scheme, so resolve relative to cwd instead.
const tokensCss = readFileSync(resolve(process.cwd(), "src/styles/tokens.css"), "utf8");
const indexCss = readFileSync(resolve(process.cwd(), "src/index.css"), "utf8");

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

const MEDIA_SEL = "@media (prefers-color-scheme: dark)";

describe("#76 explicit light beats an OS dark preference", () => {
  const mediaBody = ruleBody(tokensCss, MEDIA_SEL);

  it("guards the prefers-color-scheme: dark token block with :not([data-theme=\"light\"])", () => {
    expect(mediaBody, "tokens.css must contain the dark media block").toBeTruthy();
    // Equal specificity + later source order would let the media block win
    // every token property over [data-theme="light"], leaving an OS-dark user
    // who picks light stuck on the dark chrome.
    expect(mediaBody).toContain(':root:not([data-theme="light"]) {');
  });

  it("contains no unguarded bare :root rule inside the dark media block", () => {
    // A future bare `:root { … }` added inside the media block would silently
    // reintroduce the #76 regression: unguarded, it applies on OS-dark even
    // when the user chose light.
    const bare = (mediaBody ?? "").match(/(^|[\s;{])\b:root\s*\{/m);
    expect(bare).toBeNull();
  });

  it("does not rely on [data-theme=\"light\"] to re-declare the light palette", () => {
    // The light block may only declare color-scheme: the palette itself comes
    // from the unmedia'd :root defaults, which hold on OS-dark ONLY because of
    // the guard above. If this block grows colour declarations, that's a smell
    // the guard broke; if it disappears entirely the cascade still works, but
    // keep color-scheme so form controls/scrollbars follow the light chrome.
    // include the brace: `[data-theme="light"]` also appears inside comments
    // above the real rule.
    const lightBody = ruleBody(tokensCss, '[data-theme="light"] {');
    expect(lightBody, 'tokens.css must keep a [data-theme="light"] block').toBeTruthy();
    expect(lightBody).toContain("color-scheme: light");
    expect(lightBody).not.toMatch(/--color-(background|surface|text|border)\s*:/);
  });

  it("keeps the grid's dark media block in index.css guarded the same way", () => {
    // tokens.css and index.css must not drift: both dark mechanisms use the
    // same :not([data-theme="light"]) guard so chrome and grid can't disagree.
    const gridBody = ruleBody(indexCss, MEDIA_SEL);
    expect(gridBody, "index.css dark media block").toBeTruthy();
    expect(gridBody).toContain(':root:not([data-theme="light"])');
  });
});

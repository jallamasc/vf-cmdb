// Issue #60 — wiring tests for the Domains kernel page.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Domains from "./Domains";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let capturedProps: any = null;

vi.mock("../components/EntityGrid", () => ({
  default: (props: any) => {
    capturedProps = props;
    // Render the page's `panel` slot too, so the empty state is reachable.
    return (
      <div data-testid="entity-grid">
        {props.resource}
        {props.panel}
      </div>
    );
  },
}));

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: { ...actual.api, list: vi.fn().mockResolvedValue([]) },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <Domains />
    </QueryClientProvider>
  );
}

describe("Domains — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
  });

  it("renders an EntityGrid over the domains resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("domains");
    expect(api.list).toHaveBeenCalledWith("domains");
  });

  it("exposes the ADR-002 columns (code/kind/label/site/successor)", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.columns.map((c: any) => c.field);
    ["code", "kind", "label", "region", "account_id", "site_id", "replaced_by_id", "deprecated_at"].forEach(
      (f) => expect(fields).toContain(f)
    );
    // The model has no `replaced_at` — deprecation is one timestamp
    // (deprecated_at) plus the successor FK (replaced_by_id).
    expect(fields).not.toContain("replaced_at");
  });

  it("blocks an add that would violate the database NOT NULLs", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(expect.arrayContaining(["code", "kind", "label"]));
  });

  it("pre-fills a new row with kind=premises and a unique code placeholder", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const defaults = capturedProps.newRowDefaults;
    expect(defaults.kind).toBe("premises");
    expect(defaults.code).toMatch(/^hq-/);
  });

  it("shows the empty state when the table has no rows", async () => {
    wrap();
    await screen.findByText("No domains defined yet");
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("Domains a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "Domains");
  });
});

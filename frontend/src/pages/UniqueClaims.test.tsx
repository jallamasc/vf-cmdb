// Issue #60 — wiring tests for the Unique Claims kernel page.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import UniqueClaims from "./UniqueClaims";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let capturedProps: any = null;

vi.mock("../components/EntityGrid", () => ({
  default: (props: any) => {
    capturedProps = props;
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
      <UniqueClaims />
    </QueryClientProvider>
  );
}

describe("UniqueClaims — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
  });

  it("renders an EntityGrid over the unique-claims resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("unique-claims");
    expect(api.list).toHaveBeenCalledWith("unique-claims");
  });

  it("exposes the claim identity columns and the domain FK", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.columns.map((c: any) => c.field);
    ["entity_type", "entity_id", "field_key", "value", "domain_id", "status", "created_at"].forEach(
      (f) => expect(fields).toContain(f)
    );
  });

  it("requires every NOT NULL claim column on a new row", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(
      expect.arrayContaining(["entity_type", "entity_id", "field_key", "value", "status"])
    );
  });

  it("defaults a new claim to active status", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.newRowDefaults.status).toBe("active");
  });

  it("shows the empty state when the table has no rows", async () => {
    wrap();
    await screen.findByText("No unique claims recorded yet");
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("UniqueClaims a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "UniqueClaims");
  });
});

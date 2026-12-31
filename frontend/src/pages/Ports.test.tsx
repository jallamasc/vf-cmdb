// Issue #60 — wiring tests for the kernel Ports page (polymorphic ports table).
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Ports from "./Ports";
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
      <Ports />
    </QueryClientProvider>
  );
}

describe("Ports — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
  });

  it("renders an EntityGrid over the ports resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("ports");
    expect(api.list).toHaveBeenCalledWith("ports");
  });

  it("exposes the polymorphic owner + silkscreen columns", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.columns.map((c: any) => c.field);
    ["owner_type", "owner_id", "port_name", "port_kind", "label"].forEach((f) =>
      expect(fields).toContain(f)
    );
  });

  it("lists the closed ADR-002 port kinds in the dropdown", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const kind = capturedProps.columns.find((c: any) => c.field === "port_kind");
    expect(kind.cellEditorParams.values).toEqual(
      expect.arrayContaining(["rj45", "sfp", "hdmi", "dp", "usbc", "tb", "power", "other"])
    );
  });

  it("requires owner type, owner id, port name and kind on a new row", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(
      expect.arrayContaining(["owner_type", "owner_id", "port_name", "port_kind"])
    );
  });

  it("shows the empty state when the table has no rows", async () => {
    wrap();
    await screen.findByText("No kernel ports recorded yet");
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("Ports a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "Ports");
  });
});

import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import SimpleGridPage from "./SimpleGridPage";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let capturedProps: any[] = [];

vi.mock("../components/EntityGrid", () => ({
  default: (props: any) => {
    capturedProps.push(props);
    // Issue #63 — the real EntityGrid renders `toolbarExtra` (which carries
    // the aria-live test-dispatch status), so the mock must render it too
    // for the outcome message to be assertable.
    return (
      <div data-testid={`entity-grid-${props.resource}`}>
        {props.toolbarExtra}
        mock entity grid
      </div>
    );
  },
}));

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([]),
      testDispatch: vi.fn(),
    },
  };
});

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // MemoryRouter — toolbarExtra carries the alertLink <Link> (issue #28c).
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>
  );
}

describe("Alert pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = [];
  });

  it.each(["alert-rules", "alert-deliveries"] as const)(
    "renders %s grid",
    async (kind) => {
      wrap(<SimpleGridPage kind={kind} />);
      await waitFor(() =>
        expect(capturedProps.some((p) => p.resource === kind)).toBe(true)
      );
      const props = capturedProps.find((p) => p.resource === kind);
      expect(props).toBeDefined();
      expect(props.columns.length).toBeGreaterThan(0);
    }
  );
});

// Issue #63 — one-click test dispatch on the alert-rules grid.
describe("Alert rules — test dispatch (issue #63)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = [];
  });

  async function rulesGridProps() {
    wrap(<SimpleGridPage kind="alert-rules" />);
    await waitFor(() =>
      expect(capturedProps.some((p) => p.resource === "alert-rules")).toBe(true)
    );
    return capturedProps.find((p) => p.resource === "alert-rules");
  }

  it("carries a Send test action column on the rules grid (and not on deliveries)", async () => {
    const props = await rulesGridProps();
    const action = props.columns.find((c: any) => c.colId === "send-test");
    expect(action).toBeDefined();
    expect(action.cellRenderer).toBeTypeOf("function");

    wrap(<SimpleGridPage kind="alert-deliveries" />);
    await waitFor(() =>
      expect(capturedProps.some((p) => p.resource === "alert-deliveries")).toBe(true)
    );
    const deliveries = capturedProps.find((p) => p.resource === "alert-deliveries");
    expect(deliveries.columns.find((c: any) => c.colId === "send-test")).toBeUndefined();
  });

  it("clicking Send test POSTs to the endpoint and announces acceptance in the aria-live region", async () => {
    vi.mocked(api.testDispatch).mockResolvedValue({
      message: "Test alert dispatched",
      change_log_id: 123,
    });
    const props = await rulesGridProps();
    const action = props.columns.find((c: any) => c.colId === "send-test");
    // Render the cell exactly as the grid would for rule id 7.
    const cell = render(action.cellRenderer({ data: { id: 7, name: "CPU spike" } }));
    fireEvent.click(screen.getByRole("button", { name: /send test dispatch for rule CPU spike/i }));
    expect(api.testDispatch).toHaveBeenCalledWith(7);
    // The live region is present before the message lands…
    const live = screen.getByRole("status");
    expect(live).toHaveAttribute("aria-live", "polite");
    // …and both the acceptance copy and the change-log id are readable.
    expect(await screen.findByText(/Test accepted for “CPU spike”/)).toHaveTextContent(
      "change log #123"
    );
    expect(live).toHaveTextContent(/delivery log/);
    cell.unmount();
  });

  it("announces a failed dispatch readably, without claiming anything was sent", async () => {
    vi.mocked(api.testDispatch).mockRejectedValue(
      new Error("503 upstream unavailable")
    );
    const props = await rulesGridProps();
    const action = props.columns.find((c: any) => c.colId === "send-test");
    render(action.cellRenderer({ data: { id: 9, name: "Disk full" } }));
    fireEvent.click(screen.getByRole("button", { name: /send test dispatch for rule Disk full/i }));
    const msg = await screen.findByText(/Test dispatch FAILED for “Disk full”/);
    expect(msg).toHaveTextContent("503 upstream unavailable");
    expect(msg).toHaveTextContent(/Nothing was sent/);
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("Alert pages a11y gate (issue #84)", () => {
  it.each(["alert-rules", "alert-deliveries"] as const)(
    "renders %s with zero critical axe violations",
    async (kind) => {
      const { container } = wrap(<SimpleGridPage kind={kind} />);
      await waitFor(() =>
        expect(capturedProps.some((p) => p.resource === kind)).toBe(true)
      );
    await new Promise((r) => setTimeout(r, 10));
      await expectNoCriticalA11yViolations(container, `AlertPages:${kind}`);
    }
  );
});

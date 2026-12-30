// Issue #78 — Brands management surface. AgGridReact is mocked (the same
// approach EntityGrid.test.tsx uses) so the tests exercise Brands.tsx through
// the REAL EntityGrid while asserting api.* calls directly.
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Brands from "./Brands";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let latestGridProps: any = null;
// Rows the mocked grid reports as "selected" — set per test (default: none).
let mockSelectedRows: any[] = [];

vi.mock("ag-grid-react", () => ({
  AgGridReact: React.forwardRef((props: any, ref: any) => {
    latestGridProps = props;
    React.useImperativeHandle(ref, () => ({
      api: {
        getEditingCells: () => [],
        getSelectedRows: () => mockSelectedRows,
        autoSizeAllColumns: () => {},
        onFilterChanged: () => {},
        getRowNode: () => undefined,
      },
    }));
    return null;
  }),
}));

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([]),
      create: vi.fn().mockResolvedValue({ id: 99 }),
      update: vi.fn().mockResolvedValue({}),
      remove: vi.fn().mockResolvedValue(null),
    },
  };
});

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Brands (issue #78)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    latestGridProps = null;
    mockSelectedRows = [];
    // EntityGrid's delete path goes through window.confirm — auto-confirm so
    // the mutation (and api.remove) is actually reached.
    vi.stubGlobal("confirm", vi.fn(() => true));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders and fetches the brands resource through api.list", async () => {
    (api.list as any).mockResolvedValue([
      { id: 1, full_name: "Dell", abbreviation: "de", max_length: null, description: null },
    ]);
    wrap(<Brands />);
    await waitFor(() =>
      expect(api.list).toHaveBeenCalledWith("brands", undefined)
    );
    // The grid receives the fetched rows.
    await waitFor(() =>
      expect(latestGridProps?.rowData).toEqual([
        { id: 1, full_name: "Dell", abbreviation: "de", max_length: null, description: null },
      ])
    );
  });

  it("shows the empty state when the list is empty", async () => {
    (api.list as any).mockResolvedValue([]);
    wrap(<Brands />);
    await waitFor(() =>
      expect(screen.getByText("No brands recorded yet")).toBeTruthy()
    );
  });

  it("states the seed-time-only / no-curated-marker truth in the page copy", async () => {
    (api.list as any).mockResolvedValue([]);
    wrap(<Brands />);
    await waitFor(() =>
      expect(screen.getByText(/seed-time only/)).toBeTruthy()
    );
    expect(screen.getByText(/no curated-vs-seed marker/)).toBeTruthy();
    // The delete path is described honestly: referenced brands fail with a
    // bare "Internal Server Error", not an actionable message.
    expect(screen.getByText(/Internal Server Error/)).toBeTruthy();
    expect(screen.getByText(/remove the device reference first/)).toBeTruthy();
  });

  it("creates a brand through api.create when “+ Add row” is clicked", async () => {
    (api.list as any).mockResolvedValue([]);
    wrap(<Brands />);
    await waitFor(() =>
      expect(screen.getByText("No brands recorded yet")).toBeTruthy()
    );
    fireEvent.click(screen.getByText("+ Add row"));
    await waitFor(() => expect(api.create).toHaveBeenCalledTimes(1));
    const [resource, payload] = (api.create as any).mock.calls[0];
    expect(resource).toBe("brands");
    expect(payload.full_name).toMatch(/^New brand /);
  });

  // The retire path rests on delete — drive "Delete selected" with a row
  // selected and assert the real endpoint call the page's only delete
  // mechanism makes (via EntityGrid's delete mutation).
  it("deletes a selected brand through api.remove", async () => {
    (api.list as any).mockResolvedValue([
      { id: 1, full_name: "Dell", abbreviation: "de", max_length: null, description: null },
    ]);
    wrap(<Brands />);
    await waitFor(() => expect(latestGridProps?.rowData).toHaveLength(1));
    mockSelectedRows = [
      { id: 1, full_name: "Dell", abbreviation: "de", max_length: null, description: null },
    ];
    fireEvent.click(screen.getByText("Delete selected"));
    await waitFor(() => expect(api.remove).toHaveBeenCalledTimes(1));
    expect((api.remove as any).mock.calls[0]).toEqual(["brands", 1]);
  });

  it("saves an inline edit through api.update", async () => {
    (api.list as any).mockResolvedValue([
      { id: 1, full_name: "Dell", abbreviation: "de", max_length: null, description: null },
    ]);
    wrap(<Brands />);
    await waitFor(() => expect(latestGridProps?.rowData).toHaveLength(1));
    latestGridProps.onCellValueChanged({
      colDef: { field: "description" },
      data: { id: 1, full_name: "Dell", description: null },
      newValue: "Vendor-maintained",
    });
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1));
    expect((api.update as any).mock.calls[0]).toEqual([
      "brands",
      1,
      { description: "Vendor-maintained" },
    ]);
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("Brands a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap(<Brands />);
    await waitFor(() => expect(api.list).toHaveBeenCalledWith("brands", undefined));
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "Brands");
  });
});

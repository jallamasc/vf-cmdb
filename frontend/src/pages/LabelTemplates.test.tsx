// Issue #60 — wiring tests for the Label Templates kernel page.
//
// The `lines` cell tests render the REAL EntityGrid (the mock below forwards
// to it when `useRealGrid.value` is true) with `ag-grid-react` stubbed to a
// props-capturing fake: a `lines` edit is driven the way AG Grid drives it
// (valueSetter → onCellValueChanged) and the test asserts on the actual PATCH
// payload — a JSONB column must never receive a scalar string.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import LabelTemplates from "./LabelTemplates";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let capturedProps: any = null;
// Set by the `lines` edit tests to forward the EntityGrid mock to the real
// component; cleared again in beforeEach so the other tests keep the stub.
const { useRealGrid } = vi.hoisted(() => ({ useRealGrid: { value: false } }));
let gridCaptured: any = null;

vi.mock("../components/EntityGrid", async (orig) => {
  const actual = await orig<typeof import("../components/EntityGrid")>();
  const RealEntityGrid = actual.default;
  return {
    ...actual,
    default: (props: any) => {
      capturedProps = props;
      if (!useRealGrid.value) {
        return (
          <div data-testid="entity-grid">
            {props.resource}
            {props.panel}
          </div>
        );
      }
      return <RealEntityGrid {...props} />;
    },
  };
});

// The real EntityGrid needs an AgGridReact; stub it to capture the props the
// grid would receive (columnDefs, onCellValueChanged, …) without booting the
// real grid in happy-dom.
vi.mock("ag-grid-react", () => ({
  AgGridReact: (props: any) => {
    gridCaptured = props;
    return <div data-testid="ag-grid-stub" />;
  },
}));

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([]),
      update: vi.fn().mockResolvedValue({}),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LabelTemplates />
    </QueryClientProvider>
  );
}

/** Drive one `lines` cell edit exactly the way AG Grid does. */
function editLines(col: any, row: any, typed: string) {
  act(() => {
    col.valueSetter({ data: row, newValue: typed, colDef: col });
    gridCaptured.onCellValueChanged({
      colDef: col,
      data: row,
      newValue: typed,
      oldValue: null,
    });
  });
}

describe("LabelTemplates — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
    gridCaptured = null;
    useRealGrid.value = false;
    (api.list as any).mockResolvedValue([]);
    (api.update as any).mockResolvedValue({});
  });

  it("renders an EntityGrid over the label-templates resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("label-templates");
    expect(api.list).toHaveBeenCalledWith("label-templates");
  });

  it("exposes media_code/object_kind as enum dropdowns and lines as a structured JSON-array column", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const byField = new Map<string, any>(
      capturedProps.columns.map((c: any) => [c.field, c])
    );
    const media = byField.get("media_code");
    expect(media.cellEditorParams.values).toEqual(
      expect.arrayContaining(["tze-18", "tze-fx-12", "dymo-25x54", "hse"])
    );
    const kind = byField.get("object_kind");
    expect(kind.cellEditorParams.values).toEqual(
      expect.arrayContaining(["device", "port", "cable", "asset"])
    );
    // `lines` is not a plain text field: it is a valueGetter/valueSetter
    // column keyed by colId (the customCol pattern), so a non-array can
    // never be PATCHed straight through.
    const byColId = new Map<string, any>(
      capturedProps.columns.map((c: any) => [c.colId, c])
    );
    expect(byColId.get("lines")).toMatchObject({ colId: "lines" });
    expect(byColId.get("lines").valueSetter).toBeTypeOf("function");
    expect(byField.get("qr_field")).toBeDefined();
  });

  it("requires media, object kind, name and lines on a new row", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(
      expect.arrayContaining(["media_code", "object_kind", "name", "lines"])
    );
  });

  it("pre-fills a new template on tze-18/device with a one-line token array", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const defaults = capturedProps.newRowDefaults;
    expect(defaults.media_code).toBe("tze-18");
    expect(defaults.object_kind).toBe("device");
    expect(defaults.lines).toEqual(["{short_name}"]);
  });

  it("shows the empty state when the table has no rows", async () => {
    wrap();
    await screen.findByText("No label templates defined yet");
  });

  describe("lines cell edits — a JSONB array column (fix round)", () => {
    it("saves an edited lines cell as an array, not a string", async () => {
      useRealGrid.value = true;
      (api.list as any).mockResolvedValue([
        { id: 1, lines: ["{short_name}"] },
      ]);
      (api.update as any).mockResolvedValue({ id: 1 });
      wrap();
      await waitFor(() => expect(gridCaptured).not.toBeNull());
      const col = gridCaptured.columnDefs.find((c: any) => c.colId === "lines");
      const row = { id: 1, lines: ["{short_name}"] };

      editLines(col, row, '["{port_name}","{short_name}"]');

      // The row now holds a real array and the PATCH payload is that array —
      // never the typed string that would corrupt the JSONB column.
      expect(row.lines).toEqual(["{port_name}", "{short_name}"]);
      await waitFor(() =>
        expect(api.update).toHaveBeenCalledWith("label-templates", 1, {
          lines: ["{port_name}", "{short_name}"],
        })
      );
    });

    it("shows an error and saves nothing when the edit is not a JSON array", async () => {
      useRealGrid.value = true;
      (api.list as any).mockResolvedValue([
        { id: 2, lines: ["{short_name}"] },
      ]);
      wrap();
      await waitFor(() => expect(gridCaptured).not.toBeNull());
      const col = gridCaptured.columnDefs.find((c: any) => c.colId === "lines");
      const row = { id: 2, lines: ["{short_name}"] };

      // The corruption the fix round caught: the typed text parses as a
      // JSON scalar *string* (the old code PATCHed it verbatim, storing
      // `"[\"{short_name}\"]"` text in the JSONB column).
      editLines(col, row, '"{short_name}"');

      expect(row.lines).toEqual(["{short_name}"]); // untouched
      expect(api.update).not.toHaveBeenCalled();
      expect(await screen.findByRole("alert")).toHaveTextContent(
        /must be a JSON array/i
      );
    });

    it("shows an error and saves nothing when the edit is invalid JSON", async () => {
      useRealGrid.value = true;
      (api.list as any).mockResolvedValue([
        { id: 3, lines: ["{short_name}"] },
      ]);
      wrap();
      await waitFor(() => expect(gridCaptured).not.toBeNull());
      const col = gridCaptured.columnDefs.find((c: any) => c.colId === "lines");
      const row = { id: 3, lines: ["{short_name}"] };

      editLines(col, row, '["{short_name}"'); // unbalanced bracket

      expect(row.lines).toEqual(["{short_name}"]);
      expect(api.update).not.toHaveBeenCalled();
      expect(await screen.findByRole("alert")).toHaveTextContent(
        /not valid JSON/i
      );
    });
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("LabelTemplates a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "LabelTemplates");
  });
});

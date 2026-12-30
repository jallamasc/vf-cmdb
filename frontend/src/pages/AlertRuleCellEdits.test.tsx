// Issue #75 — the alert-rules grid must not corrupt its structured columns.
//
// Regression guard for a defect of the same class as the one fixed for
// `label_templates.lines`: `entity_types`, `change_actions` and `channels` are
// JSONB *arrays* on `AlertRule`, and `enabled` is a real Boolean. Editing them
// through plain text columns PATCHed a scalar string — `channels` then tripped
// the DB CHECK `jsonb_array_length(channels) > 0` (HTTP 500) while
// `entity_types` / `change_actions` corrupted silently and made
// `alerting._rule_matches` stop matching, i.e. alerts quietly stopped firing.
//
// These tests render the REAL EntityGrid (the mock below forwards to it when
// `useRealGrid.value` is true) with `ag-grid-react` stubbed to a
// props-capturing fake, then drive an edit exactly the way AG Grid does
// (valueSetter → onCellValueChanged) and assert on the actual PATCH payload.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import SimpleGridPage from "./SimpleGridPage";
import { api } from "../api";

const { useRealGrid } = vi.hoisted(() => ({ useRealGrid: { value: false } }));
let gridCaptured: any = null;

vi.mock("../components/EntityGrid", async (orig) => {
  const actual = await orig<typeof import("../components/EntityGrid")>();
  const RealEntityGrid = actual.default;
  return {
    ...actual,
    default: (props: any) => {
      if (!useRealGrid.value) {
        return <div data-testid="entity-grid">{props.resource}</div>;
      }
      return <RealEntityGrid {...props} />;
    },
  };
});

// The real EntityGrid needs AgGridReact; capture the props the grid receives
// (columnDefs, onCellValueChanged, …) without booting the real grid.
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
      create: vi.fn().mockResolvedValue({}),
      remove: vi.fn().mockResolvedValue(undefined),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SimpleGridPage kind="alert-rules" />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const ROW = {
  id: 7,
  name: "Notify on device changes",
  entity_types: ["network-devices"],
  change_actions: ["create", "update"],
  channels: ["email"],
  enabled: true,
};

/** Drive one cell edit the way AG Grid does. */
function edit(col: any, row: any, typed: unknown) {
  act(() => {
    col.valueSetter?.({ data: row, newValue: typed, colDef: col });
    gridCaptured.onCellValueChanged({
      colDef: col,
      data: row,
      newValue: typed,
      oldValue: null,
    });
  });
}

async function mountGrid() {
  useRealGrid.value = true;
  (api.list as any).mockResolvedValue([{ ...ROW }]);
  (api.update as any).mockResolvedValue({});
  wrap();
  await waitFor(() => expect(gridCaptured).not.toBeNull());
}

function colFor(colId: string) {
  // A column with a `field` may carry no explicit colId (AG Grid derives it);
  // a structured column is keyed by colId alone.
  return gridCaptured.columnDefs.find(
    (c: any) => c.colId === colId || c.field === colId
  );
}

describe("Alert rules — structured cell edits (issue #75)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    gridCaptured = null;
    useRealGrid.value = false;
    (api.list as any).mockResolvedValue([]);
    (api.update as any).mockResolvedValue({});
  });

  it("uses a structured column for each list and a boolean editor for enabled", async () => {
    await mountGrid();
    for (const key of ["entity_types", "change_actions", "channels"]) {
      const col = colFor(key);
      expect(col, `${key} should be a structured column`).toBeDefined();
      expect(col.valueSetter).toBeTypeOf("function");
      // A plain text column would carry a `field` and no valueSetter — the
      // shape that PATCHed a scalar string into a JSONB column.
      expect(col.field).toBeUndefined();
    }
    const enabled = colFor("enabled");
    expect(enabled.cellEditorParams.values).toEqual([true, false]);
  });

  it("PATCHes a real array when a list is edited with valid JSON", async () => {
    await mountGrid();
    const row: any = { ...ROW };
    edit(colFor("entity_types"), row, '["network-devices","physical-servers"]');

    expect(row.entity_types).toEqual(["network-devices", "physical-servers"]);
    await waitFor(() =>
      expect(api.update).toHaveBeenCalledWith("alert-rules", 7, {
        entity_types: ["network-devices", "physical-servers"],
      })
    );
  });

  it("refuses a scalar and PATCHes nothing (the 500 / silent-corruption case)", async () => {
    await mountGrid();
    const row: any = { ...ROW };
    // The exact corruption the defect produced: the typed text parses as a
    // JSON scalar *string*, which the old text column PATCHed verbatim — the
    // DB CHECK on `channels` then answered 500, while `entity_types` /
    // `change_actions` stored it silently and alerts stopped matching.
    edit(colFor("channels"), row, '"email"');

    expect(row.channels).toEqual(["email"]); // untouched
    expect(api.update).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /must be a JSON array/i
    );
  });

  it("refuses a list that contains a non-string element", async () => {
    await mountGrid();
    const row: any = { ...ROW };
    edit(colFor("change_actions"), row, '["create",3]');

    expect(row.change_actions).toEqual(["create", "update"]); // untouched
    expect(api.update).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /array of strings/i
    );
  });

  it("PATCHes a real boolean when the enabled cell is toggled", async () => {
    await mountGrid();
    const row: any = { ...ROW };
    const col = colFor("enabled");
    act(() => {
      row.enabled = false; // what the boolean editor writes
      gridCaptured.onCellValueChanged({
        colDef: col,
        data: row,
        newValue: false,
        oldValue: true,
      });
    });

    await waitFor(() =>
      expect(api.update).toHaveBeenCalledWith("alert-rules", 7, {
        enabled: false,
      })
    );
  });
});

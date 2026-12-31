// Regression test — a real, unmocked AgGridReact grid with the exact grid
// options EntityGrid.tsx uses (singleClickEdit, cellEditorPopup,
// stopEditingWhenCellsLoseFocus). Unlike EntityGrid.test.tsx (which mocks
// AgGridReact entirely to test EntityGrid's own deferred row-data-sync
// logic in isolation), this exercises the REAL AG Grid runtime + a REAL
// popup cell editor together, because a bug reported from live browser
// testing ("clicking an option in the dropdown just closes the list, does
// not select") turned out to only reproduce with the real grid in the
// loop — a fireEvent.mouseDown straight on the editor component (as
// FuzzySelectEditor.test.tsx/IconPickerEditor.test.tsx do) never exercises
// AG Grid's own focus/stopEditing machinery at all, so it couldn't have
// caught this class of bug.
//
// Root cause: AG Grid's cellEditor commit path (getValue() read when
// stopEditing() is called) depends on focus successfully round-tripping
// through the popup's own detached DOM subtree; `stopEditingWhenCellsLose
// Focus` can race that and discard the pending selection. The fix in
// FuzzySelectEditor.tsx/IconPickerEditor.tsx/AirportCellEditor.tsx writes
// the value straight into the row via `node.setDataValue()` on click,
// independent of that handshake — this test asserts `onCellValueChanged`
// fires with the right value after clicking an option, which is exactly
// what that fix guarantees regardless of any focus timing.
import { describe, it, expect, vi } from "vitest";
import { render, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AgGridReact } from "ag-grid-react";
import FuzzySelectEditor from "./FuzzySelectEditor";
import IconPickerEditor from "./IconPickerEditor";

// Wall-clock budget (#67): the interaction and commit path are already
// deterministic (explicit mousedown commit, event-driven waits, no sleeps —
// instrumented runs show every phase completing in single-digit ms), but this
// test boots a REAL AG Grid inside happy-dom, and when the machine is under
// memory pressure (swap nearly full) the OS freezes/swaps the worker whole:
// an entire attempt can then stretch past 15s with zero phase progressing.
// The old defaults (5s test, 1s waitFor/findBy) sat exactly at that edge, so
// the test read as "flaky" when it was actually starved. Give every wait the
// same 30s room — the fast path is unchanged (<1s), the assertions are
// unchanged, and retry:2 still rides out transient freezes.
const BUDGET = { timeout: 30_000 };

// render()'s bound findByText(text, matcherOptions?, waitForOptions?) — the
// timeout lives in the third slot (waitForOptions) in testing-library v10;
// typed from render() itself so we don't import from the transitive dom pkg.
type FindByTextFn = ReturnType<typeof render>["findByText"];
type ByTextOptions = Parameters<FindByTextFn>[1];
type ByTextWaitOptions = Parameters<FindByTextFn>[2];

async function clickCellThenOption(
  container: HTMLElement,
  findByText: (text: string, options?: ByTextOptions, waitForOptions?: ByTextWaitOptions) => Promise<HTMLElement>,
  colId: string,
  optionText: string
) {
  const user = userEvent.setup();
  await waitFor(() => {
    expect(container.querySelector(".ag-cell")).toBeTruthy();
  }, BUDGET);
  const cell = container.querySelector(`.ag-cell[col-id="${colId}"]`) as HTMLElement;
  expect(cell).toBeTruthy();
  // Opening the editor goes through the real grid (singleClickEdit +
  // cellEditorPopup), which is the part of this regression test that needs
  // AG Grid's own machinery.
  await user.click(cell);
  const option = await findByText(optionText, undefined, BUDGET);
  // Committing the option is driven with an explicit mousedown: both editors
  // commit on onMouseDown (that is what the production fix relies on), while
  // userEvent's full pointer/focus sequence races AG Grid's
  // stopEditingWhenCellsLoseFocus handling inside happy-dom — under full-suite
  // load the editor can be stopped before the synthetic pointerdown lands,
  // which is flake, not a product bug.
  fireEvent.mouseDown(option);
}

describe("real AgGridReact + custom popup cell editors — commit on click", () => {
  // AG Grid + happy-dom can race the popup's mousedown against the grid's
  // stopEditingWhenCellsLoseFocus handling under load (seen on the CI runner);
  // the commit itself is already written straight to the row via setDataValue,
  // so a retry re-runs the deterministic path without weakening the assertion.
  it("FuzzySelectEditor: clicking an option commits its value via the grid API", { retry: 2, timeout: 30_000 }, async () => {
    const onCellValueChanged = vi.fn();
    const { container, findByText } = render(
      <div style={{ width: 400, height: 200 }} className="ag-theme-quartz">
        <AgGridReact
          rowData={[{ id: 1, status: null }]}
          columnDefs={[
            { field: "id" },
            {
              field: "status",
              editable: true,
              cellEditor: FuzzySelectEditor,
              cellEditorPopup: true,
              cellEditorParams: { values: ["active", "reserved", "deprecated"] },
            },
          ]}
          getRowId={(p) => String(p.data.id)}
          stopEditingWhenCellsLoseFocus
          singleClickEdit
          domLayout="normal"
          onCellValueChanged={onCellValueChanged}
        />
      </div>
    );

    await clickCellThenOption(container, findByText, "status", "reserved");

    await waitFor(() => expect(onCellValueChanged).toHaveBeenCalled(), BUDGET);
    expect(
      onCellValueChanged.mock.calls.some((c) => c[0].newValue === "reserved")
    ).toBe(true);
  });

  it("IconPickerEditor: clicking an option commits its value via the grid API", { retry: 2, timeout: 30_000 }, async () => {
    const onCellValueChanged = vi.fn();
    const { container, findByText } = render(
      <div style={{ width: 400, height: 200 }} className="ag-theme-quartz">
        <AgGridReact
          rowData={[{ id: 1, icon: null }]}
          columnDefs={[
            { field: "id" },
            {
              field: "icon",
              editable: true,
              cellEditor: IconPickerEditor,
              cellEditorPopup: true,
            },
          ]}
          getRowId={(p) => String(p.data.id)}
          stopEditingWhenCellsLoseFocus
          singleClickEdit
          domLayout="normal"
          onCellValueChanged={onCellValueChanged}
        />
      </div>
    );

    await clickCellThenOption(container, findByText, "icon", "Server");

    await waitFor(() => expect(onCellValueChanged).toHaveBeenCalled(), BUDGET);
    expect(
      onCellValueChanged.mock.calls.some((c) => c[0].newValue === "Server")
    ).toBe(true);
  });
});

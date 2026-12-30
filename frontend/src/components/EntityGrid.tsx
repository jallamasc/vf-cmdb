import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AgGridReact } from "ag-grid-react";
import type { ColDef, CellValueChangedEvent } from "ag-grid-community";
import "ag-grid-community/styles/ag-grid.css";
import "ag-grid-community/styles/ag-theme-quartz.css";
import { api, Row } from "../api";
import { fuzzyMatchesAny } from "../lib/fuzzy";
import { LoadError, TableSkeleton } from "./StatusStates";

/**
 * A column the backend declares ``nullable=False`` on. EntityGrid uses these
 * to (a) block an "Add row" that would blow up with a NOT NULL violation and
 * (b) explain, in plain language, what the user has to pick first.
 */
export interface RequiredField {
  /** Column / model field name, e.g. "site_id". */
  field: string;
  /** Human label shown in messages, e.g. "Site". */
  label: string;
  /** Optional hint on how to satisfy it, e.g. "create a Site first". */
  hint?: string;
}

/**
 * FEAT-7 — an alternative source of rows for the grid.
 *
 * Listing pages read the whole table through ``api.list(resource)``. A device
 * dashboard tab instead reads a server-side filtered slice
 * (``/devices/{type}/{id}/related/{relation}``) but must still *write* through
 * the normal CRUD routes for ``resource``, because that is where audit logging
 * and the naming generators live. Both caches are invalidated after a save so
 * the tab and the full listing page never drift apart.
 */
export interface GridDataSource {
  /** React Query key for the filtered slice. */
  queryKey: unknown[];
  /** Loader for the filtered slice. */
  fetch: () => Promise<unknown>;
  /**
   * Pull the grid rows out of whatever ``fetch`` resolves to. Defaults to the
   * identity, so a plain ``Row[]`` loader needs nothing extra. Supplying it
   * lets a page share one cache entry (and one request) between the grid and
   * an envelope of metadata around the rows.
   */
  select?: (data: unknown) => Row[];
}

interface Props {
  resource: string;
  title: string;
  columns: ColDef[];
  /**
   * Values pre-filled on a new row. Pass a function when a value must be
   * computed per click (e.g. a unique placeholder abbreviation).
   */
  newRowDefaults?: Row | (() => Row);
  description?: ReactNode;
  toolbarExtra?: ReactNode;
  /**
   * Rendered between the header and the grid. Used by pages that drive an
   * editor panel from the row the user selected (FEAT-1's tri-mode site code).
   */
  panel?: ReactNode;
  /** Fields the database requires (NOT NULL). Checked before POST. */
  requiredFields?: RequiredField[];
  /**
   * Called with the currently selected rows every time the selection changes,
   * so a page can render an editor for the highlighted record.
   */
  onSelectionChanged?: (rows: Row[]) => void;
  /** FEAT-7 — read a filtered slice instead of the whole table. */
  dataSource?: GridDataSource;
  /**
   * Issue #33 (scoping) + Issue #29 (export) — extra query params for the
   * default `api.list` fetch, e.g. `{ site_id: 2 }` to scope the listing to
   * one site. Ignored when a `dataSource` is supplied (that fetch brings its
   * own params); changes re-fetch and re-key the query. The same object is
   * forwarded to the export buttons, so a download matches the slice the
   * grid shows instead of the whole table.
   */
  listParams?: {
    site_id?: number;
    rack_id?: number;
    [key: string]: string | number | undefined;
  };
  /** FEAT-7 — hide "+ Add row" for relations this device cannot own. */
  allowAdd?: boolean;
  /** FEAT-7 — hide "Delete selected" for read-only relations. */
  allowDelete?: boolean;
  /** FEAT-7 — shrink the grid so several tabs fit without a page scroll. */
  minHeight?: number;
  /** FEAT-7 — replace the footer hint (or hide it with ``null``). */
  footerHint?: ReactNode;
  /**
   * Phase 5 Req 9.2 — an exact (non-fuzzy) predicate a caller can supply to
   * narrow the grid programmatically (e.g. clicking a country on
   * `RegionMap`). Combined with the fuzzy search box via AND: a row must
   * pass both to be shown. `fuzzyMatchesAny` is a subsequence match, too
   * permissive for driving from a short external trigger like a country
   * name, so this is a separate, precise mechanism rather than reusing the
   * search box.
   */
  externalFilter?: (row: Row) => boolean;
}

type ToastKind = "error" | "info";

interface Toast {
  kind: ToastKind;
  message: string;
}

// ---------------------------------------------------------------------------
// Error translation
// ---------------------------------------------------------------------------

/** Map a model field name to the header used in the grid (falls back to the field). */
function fieldLabel(
  field: string,
  columns: ColDef[],
  requiredFields: RequiredField[]
): string {
  const required = requiredFields.find((r) => r.field === field);
  if (required) return required.label;
  const col = columns.find((c) => c.field === field);
  if (col?.headerName) return col.headerName;
  return field;
}

/**
 * Turn a raw API/database error into a sentence a CMDB operator can act on.
 *
 * Handles the constraint violations the generic CRUD endpoint can surface:
 * NOT NULL, foreign key, unique/duplicate key and FastAPI 422 payloads. Any
 * unrecognised message is passed through unchanged so nothing is swallowed.
 */
export function friendlyError(
  raw: string,
  columns: ColDef[] = [],
  requiredFields: RequiredField[] = []
): string {
  const msg = String(raw ?? "");
  const label = (f: string) => fieldLabel(f, columns, requiredFields);

  // psycopg / asyncpg: null value in column "site_id" of relation "vlans"
  // violates not-null constraint
  const notNull =
    /null value in column "([^"]+)"[\s\S]*?violates not-null constraint/i.exec(
      msg
    ) ?? /column "([^"]+)"[\s\S]*?violates not-null/i.exec(msg);
  if (notNull) {
    return `“${label(notNull[1])}” is required — pick a value for it before saving this row.`;
  }

  // Foreign key violation: insert or update on table "vlans" violates foreign
  // key constraint "vlans_site_id_fkey"
  const fk = /violates foreign key constraint "?([\w]*?)_?([\w]+_id)_fkey"?/i.exec(
    msg
  );
  if (fk) {
    return `“${label(fk[2])}” points at a record that no longer exists — pick an existing value.`;
  }
  if (/violates foreign key constraint/i.test(msg)) {
    return "A referenced record no longer exists — refresh the page and pick an existing value.";
  }

  // Unique violation: duplicate key value violates unique constraint
  // "uq_vlan_site_vlanid" / DETAIL: Key (vlan_id)=(10) already exists.
  const dupKey = /Key \(([^)]+)\)=\(([^)]*)\) already exists/i.exec(msg);
  if (dupKey) {
    const fields = dupKey[1]
      .split(",")
      .map((f) => `“${label(f.trim())}”`)
      .join(" + ");
    return `${fields} value “${dupKey[2]}” is already in use — values must be unique.`;
  }
  if (/duplicate key value violates unique constraint/i.test(msg)) {
    return "That value is already in use — it must be unique.";
  }

  // CHECK constraint (abbreviation charset etc.)
  const check = /violates check constraint "([^"]+)"/i.exec(msg);
  if (check) {
    return `Value rejected by rule “${check[1]}” — only letters, digits and single hyphens are allowed in codes.`;
  }

  // FastAPI validation payload: [{"loc":["body","site_id"],"msg":"..."}]
  const loc = /"loc"\s*:\s*\[\s*"body"\s*,\s*"([^"]+)"/i.exec(msg);
  if (loc) {
    return `“${label(loc[1])}” is invalid — check the value and try again.`;
  }

  // Network failure (backend restarting / offline)
  if (/failed to fetch|networkerror|load failed/i.test(msg)) {
    return "Cannot reach the API — the backend may be restarting. Retry in a moment.";
  }

  // Strip the leading "500: " style status prefix for readability, but keep
  // the server's own message (409/422 responses are already human-friendly).
  return msg.replace(/^\d{3}:\s*/, "") || "Unknown error";
}

export default function EntityGrid({
  resource,
  title,
  columns,
  listParams,
  newRowDefaults = {},
  description,
  toolbarExtra,
  panel,
  requiredFields = [],
  onSelectionChanged,
  dataSource,
  allowAdd = true,
  allowDelete = true,
  minHeight = 480,
  footerHint,
  externalFilter,
}: Props) {
  const qc = useQueryClient();
  const gridRef = useRef<AgGridReact>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  // Req 6 — per-section fuzzy search, applied as an AG Grid external filter.
  const [search, setSearch] = useState("");

  const notify = (kind: ToastKind, message: string) =>
    setToast({ kind, message });

  const fail = (e: unknown) =>
    notify(
      "error",
      friendlyError(
        (e as Error)?.message ?? String(e),
        columns,
        requiredFields
      )
    );

  // Auto-dismiss info toasts; errors stay until the next action so the user
  // can read (and copy) them.
  useEffect(() => {
    if (toast?.kind !== "info") return;
    const t = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const selectRows = dataSource?.select;
  // The cache key for this grid's row source. It must be computed ONCE and
  // reused everywhere (useQuery, setQueryData, invalidateQueries) —
  // `useQuery` keys the list as `[resource, listParams]`, so an optimistic
  // patch written under the bare `[resource]` key is invisible to the grid
  // (issue #33 fix round: inline saves stopped showing up until a refetch).
  const rowsQueryKey: unknown[] = dataSource
    ? dataSource.queryKey
    : [resource, listParams];
  const { data, isLoading, isError, error: queryError, refetch } = useQuery({
    queryKey: rowsQueryKey,
    queryFn: dataSource
      ? dataSource.fetch
      : () => api.list(resource, listParams),
    select: useMemo(
      () => selectRows ?? ((d: unknown) => d as Row[]),
      [selectRows]
    ),
  });

  /**
   * Req 1 — the rows actually handed to AG-Grid's `rowData` prop.
   *
   * A query refetch always produces brand-new row objects. Handing those
   * straight to `rowData` while ANY cell in the grid is being edited makes
   * AG-Grid discard that in-progress edit — it treats the arriving row data
   * as new data superseding the edit, even on an unrelated cell of the same
   * row. So `gridRowData` only catches up to the latest `data` when nothing
   * is being edited; otherwise the sync is deferred until editing stops
   * (`flushPendingRowDataSync`, wired to `onCellEditingStopped` below), so an
   * unrelated save landing elsewhere in the row/grid never wipes out
   * whatever the user is still typing.
   */
  const [gridRowData, setGridRowData] = useState<Row[] | undefined>(data);
  const pendingSyncRef = useRef(false);
  // Bug fix — "adding a new entity creates a row under a white space, is
  // this normal?" It WAS: a freshly-created row was never selected, so on
  // a page that drives a detail/config panel off the grid's selection
  // (Sites.tsx's tri-mode panel, EntityTypeBuilder's capabilities+fields
  // panel, ...) the panel kept showing its empty "select a row" placeholder
  // right above the grid — visually reading as a blank gap the new row
  // appeared "under". Track the id of a row this grid itself just created
  // so it can be auto-selected once it actually lands in `rowData`.
  const pendingSelectIdRef = useRef<number | null>(null);

  useEffect(() => {
    const editing = (gridRef.current?.api?.getEditingCells()?.length ?? 0) > 0;
    if (editing) {
      pendingSyncRef.current = true;
      return;
    }
    setGridRowData(data);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  // Runs once `gridRowData` (and therefore AG Grid's own row model) actually
  // contains the row just created, then selects it — firing AG Grid's own
  // `onSelectionChanged` (already wired to `publishSelection` below), so any
  // page-level panel driven by selection opens immediately instead of
  // requiring a manual click on the new row.
  useEffect(() => {
    if (pendingSelectIdRef.current == null) return;
    const node = gridRef.current?.api?.getRowNode(String(pendingSelectIdRef.current));
    if (node) {
      node.setSelected(true, true);
      pendingSelectIdRef.current = null;
    }
  }, [gridRowData]);

  const flushPendingRowDataSync = () => {
    if (pendingSyncRef.current) {
      pendingSyncRef.current = false;
      setGridRowData(data);
    }
  };

  /**
   * Refresh both the rows on screen and the full table cache. When a device
   * tab is showing a filtered slice, the listing page for the same resource is
   * now stale too — invalidating both keeps them consistent.
   */
  const refresh = () => {
    qc.invalidateQueries({ queryKey: [resource] });
    if (dataSource) qc.invalidateQueries({ queryKey: dataSource.queryKey });
  };

  const updateMut = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Row }) =>
      api.update(resource, id, payload),
    onSuccess: (_res, { id, payload }) => {
      if (dataSource) {
        // A filtered slice can have an arbitrary `select` shape layered over
        // the raw response — safest to refetch rather than guess its shape.
        refresh();
        return;
      }
      // Req 1.1 — patch just the saved row instead of invalidating (and
      // refetching) the whole table. Same key as useQuery above, otherwise
      // the optimistic patch lands in an orphan cache entry.
      qc.setQueryData<Row[]>(rowsQueryKey, (old) =>
        old?.map((r) => (r.id === id ? { ...r, ...payload } : r))
      );
    },
    onError: (e: Error) => {
      fail(e);
      // Roll the cell back to the persisted value.
      refresh();
    },
  });

  const createMut = useMutation({
    mutationFn: (payload: Row) => api.create(resource, payload),
    onSuccess: (created) => {
      if (created?.id != null) pendingSelectIdRef.current = created.id as number;
      refresh();
    },
    onError: (e: Error) => fail(e),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.remove(resource, id),
    onSuccess: refresh,
    onError: (e: Error) => fail(e),
  });

  /**
   * UX-1 — nothing in a cell may be clipped.
   *
   * ``wrapText`` + ``autoHeight`` let a long value flow onto extra lines and
   * grow the row instead of being cut off with an ellipsis; the header gets the
   * same treatment. A tooltip carries the full value for quick hover reads, and
   * no ``maxWidth`` is set anywhere so "Auto-fit columns" can grow a column as
   * wide as its widest value.
   */
  const defaultColDef = useMemo<ColDef>(
    () => ({
      sortable: true,
      filter: true,
      resizable: true,
      minWidth: 110,
      wrapText: true,
      autoHeight: true,
      wrapHeaderText: true,
      autoHeaderHeight: true,
      tooltipValueGetter: (p) => {
        const v = p.valueFormatted ?? p.value;
        return v == null || v === "" ? null : String(v);
      },
    }),
    []
  );

  /**
   * UX-1 — resize every column to the width of its widest rendered value.
   * ``autoSizeAllColumns`` only measures the rows currently rendered, which is
   * exactly what the user sees, and it ignores ``minWidth``-only constraints.
   */
  const handleAutoFit = () => {
    const api = gridRef.current?.api;
    if (!api) return;
    api.autoSizeAllColumns(false);
  };

  /**
   * Re-publish the selection to the parent page. Called both by AG Grid's own
   * event and after a refetch, because the refreshed row object is a new
   * reference and an open editor panel must not keep showing stale values.
   */
  const publishSelection = () => {
    if (!onSelectionChanged) return;
    onSelectionChanged(gridRef.current?.api?.getSelectedRows() ?? []);
  };

  useEffect(() => {
    if (!onSelectionChanged) return;
    publishSelection();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  // Req 6.2/6.3/9.2 — re-run the external filter whenever the fuzzy query or
  // the externally-supplied predicate changes.
  useEffect(() => {
    gridRef.current?.api?.onFilterChanged();
  }, [search, externalFilter]);

  const onCellValueChanged = (e: CellValueChangedEvent) => {
    setToast(null);
    const field = e.colDef.field;
    let payload: Row;
    if (!field) {
      // A structured column without a `field` — the `customCol` /
      // `jsonArrayCol` pattern in lib/columns.tsx: its valueSetter has
      // already mutated `e.data`, and `colId` names what to persist.
      //
      // A valueSetter that could not parse its input (e.g. Lines edited to
      // text that is not a JSON array) stashes the reason on
      // `e.data.__cellEditError` and writes nothing: show the operator the
      // error inline and save nothing, so a corrupt scalar can never be
      // PATCHed into a JSONB column.
      const editError = e.data.__cellEditError;
      if (editError) {
        delete e.data.__cellEditError;
        notify("error", String(editError));
        return;
      }
      const colId = String(e.colDef.colId ?? "");
      if (colId === "custom_fields" || colId.startsWith("cf_")) {
        // User-defined column backed by the custom_fields JSON object — the
        // valueSetter wrote e.data.custom_fields[key]; persist the whole
        // object.
        payload = { custom_fields: e.data.custom_fields ?? {} };
      } else {
        // Any other fieldless column manages the top-level row key its
        // colId names (e.g. `lines`).
        payload = { [colId]: e.data[colId] };
      }
    } else if (field.includes(".")) {
      // Nested field path (e.g. "custom_fields.foo"): persist the root object.
      const root = field.split(".")[0];
      payload = { [root]: e.data[root] };
    } else {
      const value = e.newValue === "" ? null : e.newValue;
      // Never clear a NOT NULL column — the API would answer with a raw
      // constraint error; explain it locally instead.
      const required = requiredFields.find((r) => r.field === field);
      if (required && value == null) {
        notify(
          "error",
          `“${required.label}” is required and cannot be cleared.` +
            (required.hint ? ` ${required.hint}` : "")
        );
        refresh();
        return;
      }
      payload = { [field]: value };
    }
    updateMut.mutate({ id: e.data.id, payload });
  };

  const handleAdd = () => {
    setToast(null);
    const defaults =
      typeof newRowDefaults === "function" ? newRowDefaults() : newRowDefaults;
    const payload: Row = { ...defaults };

    const missing = requiredFields.filter(
      (r) => payload[r.field] == null || payload[r.field] === ""
    );
    if (missing.length > 0) {
      const names = missing.map((m) => `“${m.label}”`).join(", ");
      const hints = missing
        .map((m) => m.hint)
        .filter(Boolean)
        .join(" ");
      notify(
        "error",
        `Cannot add a row: ${names} ${
          missing.length === 1 ? "is" : "are"
        } required by the database.${hints ? ` ${hints}` : ""}`
      );
      return;
    }

    // Tell the user which values were pre-filled so a wrong default is never
    // saved silently.
    const prefilled = requiredFields
      .filter((r) => payload[r.field] != null)
      .map((r) => r.label);
    if (prefilled.length > 0) {
      notify(
        "info",
        `New row added with a default ${prefilled.join(", ")} — change it in the row if that is not right.`
      );
    }
    createMut.mutate(payload);
  };

  const handleDelete = () => {
    const selected = gridRef.current?.api.getSelectedRows() ?? [];
    if (selected.length === 0) {
      notify("error", "Select a row to delete first.");
      return;
    }
    if (!confirm(`Delete ${selected.length} row(s)? This is logged in the changelog.`))
      return;
    setToast(null);
    selected.forEach((r) => deleteMut.mutate(r.id));
  };

  // Issue #64 — one control family for every grid toolbar: same radius,
  // height and focus ring from the design tokens. The shared strings live in
  // one constant per variant so the buttons cannot drift apart again.
  const BTN = "px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm hover:bg-surface-raised";
  const BTN_PRIMARY = "px-3 py-1.5 bg-primary-600 text-white rounded-md text-sm hover:bg-primary-700";
  /* bg-error-strong, not bg-error: white on #ef4444 is 3.76:1 (below AA);
     white on the #dc2626 token is 4.83:1. Hover darkens to #b91c1c (6.47:1) —
     opacity-based hovers composite toward the page background and drop AA. */
  const BTN_DANGER =
    "px-3 py-1.5 bg-error-strong text-white rounded-md text-sm hover:bg-error-strong-hover";

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">{title}</h1>
          {description && <p className="text-sm text-text-secondary">{description}</p>}
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Fuzzy search…"
            aria-label="Fuzzy search this table"
            className="px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm w-48 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
          />
          {toolbarExtra}
          {/* Issue #29 — inventory export from the listing toolbar. The export
              carries the grid's active filters so the downloaded file matches
              what is on screen: `q` is the current search text (the backend
              applies it as a substring, close but not identical to the grid's
              subsequence-fuzzy match), and site/rack scoping comes from
              `listParams` when a page supplies it. Issue #55 — grids driven by
              a `dataSource` (device-dashboard relation tabs) show a filtered
              slice the export endpoint cannot express, so the buttons are
              disabled there instead of silently downloading the whole table. */}
          <div role="group" aria-label="Export this table" className="flex gap-2">
            <button
              onClick={() =>
                api.downloadExport(resource, "csv", { q: search, ...listParams })
              }
              disabled={dataSource != null}
              title={
                dataSource != null
                  ? "Export is not available on this filtered tab: it would download the whole table, not the slice shown. Whole-table exports live on the entity's own listing page."
                  : undefined
              }
              className={`${BTN} disabled:opacity-40 disabled:cursor-not-allowed`}
            >
              Export CSV
            </button>
            <button
              onClick={() =>
                api.downloadExport(resource, "xlsx", { q: search, ...listParams })
              }
              disabled={dataSource != null}
              title={
                dataSource != null
                  ? "Export is not available on this filtered tab: it would download the whole table, not the slice shown. Whole-table exports live on the entity's own listing page."
                  : undefined
              }
              className={`${BTN} disabled:opacity-40 disabled:cursor-not-allowed`}
            >
              Export XLSX
            </button>
            {/* Issue #70 — PDF joins CSV/XLSX; same params, same disabled-on-
                dataSource rule as the other two buttons. */}
            <button
              onClick={() =>
                api.downloadExport(resource, "pdf", { q: search, ...listParams })
              }
              disabled={dataSource != null}
              title={
                dataSource != null
                  ? "Export is not available on this filtered tab: it would download the whole table, not the slice shown. Whole-table exports live on the entity's own listing page."
                  : undefined
              }
              className="px-3 py-1.5 border border-slate-300 bg-white text-slate-700 rounded text-sm hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-blue-400 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              Export PDF
            </button>
          </div>
          <button
            onClick={handleAutoFit}
            title="Resize every column to fit its widest value"
            className={BTN}
          >
            Auto-fit columns
          </button>
          {allowAdd && (
            <button
              onClick={handleAdd}
              className={BTN_PRIMARY}
            >
              + Add row
            </button>
          )}
          {allowDelete && (
            <button
              onClick={handleDelete}
              className={BTN_DANGER}
            >
              Delete selected
            </button>
          )}
        </div>
      </div>

      {toast && (
        <div
          role="alert"
          className={`mb-2 px-3 py-2 rounded-md text-sm flex items-start gap-2 ${
            toast.kind === "error"
              ? "bg-error-subtle text-error-text"
              : "bg-info-subtle text-info"
          }`}
        >
          <span className="flex-1">{toast.message}</span>
          <button
            onClick={() => setToast(null)}
            className="text-xs opacity-60 hover:opacity-100"
            aria-label="Dismiss"
          >
            ✕
          </button>
        </div>
      )}

      {panel}

      {/* Only useful when the user can actually create rows here. */}
      {allowAdd && requiredFields.length > 0 && (
        <p className="text-xs text-text-muted mb-1">
          Required by the database:{" "}
          {requiredFields.map((r) => r.label).join(", ")}.
        </p>
      )}

      {isLoading && <TableSkeleton label={`Loading ${title}`} rows={6} columns={4} />}
      {isError && (
        <LoadError
          what={title.toLowerCase()}
          message={friendlyError((queryError as Error)?.message ?? "", columns, requiredFields)}
          onRetry={() => refetch()}
        />
      )}

      {!isLoading && !isError && (
        <div className="ag-theme-quartz flex-1" style={{ minHeight }}>
          <AgGridReact
            ref={gridRef}
            rowData={gridRowData}
            columnDefs={columns}
            defaultColDef={defaultColDef}
            onCellValueChanged={onCellValueChanged}
            onCellEditingStopped={flushPendingRowDataSync}
            onSelectionChanged={publishSelection}
            // Stable ids keep the selection (and any editor panel bound to it)
            // alive across the refetch that follows every save.
            getRowId={(p) => String(p.data.id)}
            rowSelection="multiple"
            stopEditingWhenCellsLoseFocus
            // Req 5.1 — a dropdown cell opens its picker on the first click.
            singleClickEdit
            animateRows
            pagination
            paginationPageSize={50}
            tooltipShowDelay={400}
            // Req 6.2/6.3 — fuzzy search across every column value, ANDed
            // with the exact `externalFilter` predicate when one is supplied
            // (Req 9.2).
            isExternalFilterPresent={() => search.trim() !== "" || externalFilter != null}
            doesExternalFilterPass={(node) =>
              fuzzyMatchesAny(search, Object.values(node.data ?? {})) &&
              (externalFilter ? externalFilter(node.data as Row) : true)
            }
          />
        </div>
      )}
      {footerHint !== undefined ? (
        footerHint && <p className="text-xs text-text-muted mt-2">{footerHint}</p>
      ) : (
        <p className="text-xs text-text-muted mt-2">
          Click a cell to edit · Enter to save · Esc to cancel · cells marked
          with ▼ open a dropdown · long values wrap instead of being cut off,
          and “Auto-fit columns” widens every column to its content. Every
          change is written to the changelog; computed name columns are
          read-only.
        </p>
      )}
    </div>
  );
}

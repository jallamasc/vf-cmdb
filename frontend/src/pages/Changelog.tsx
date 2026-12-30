import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, Row } from "../api";
import PageHeader from "../components/PageHeader";

/**
 * Issue #28 part C — the changelog as an audit trail: who/what/when first,
 * a diffable old → new cell per row, labelled filters, and real
 * loading / empty / error states. Every create, update and delete is
 * recorded automatically, including changes pushed in by Ansible fact
 * collection (change_source tells you which side made the change).
 */

function ChangeSkeleton() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading changelog"
      className="bg-surface rounded-lg border border-border overflow-hidden"
    >
      <div className="bg-neutral-100 h-10 border-b border-border" />
      <div className="divide-y divide-border">
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} className="flex gap-4 px-3 py-2.5 items-center">
            <span className="h-3.5 w-40 rounded bg-neutral-200" />
            <span className="h-3.5 w-36 rounded bg-neutral-100" />
            <span className="h-3.5 flex-1 rounded bg-neutral-200" style={{ opacity: 1 - i * 0.08 }} />
          </div>
        ))}
      </div>
      <p className="sr-only">Loading changelog entries…</p>
    </div>
  );
}

// A field's old/new value renders in monospace so diffs line up; ∅ marks a
// value that didn't exist before (create) or after (delete / cleared).
function DiffValue({ value, kind }: { value: unknown; kind: "old" | "new" }) {
  const isBlank = value == null || value === "";
  return (
    <span
      className={`inline-block max-w-[16rem] truncate align-middle font-mono text-xs px-1.5 py-0.5 rounded ${
        kind === "old" ? "bg-neutral-100 text-neutral-800" : "bg-success-subtle text-neutral-800"
      }`}
      title={isBlank ? "No value" : String(value)}
    >
      {isBlank ? "∅" : String(value)}
    </span>
  );
}

export default function Changelog() {
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["changelog-full"],
    queryFn: () => api.changelog("?limit=1000"),
  });
  const [table, setTable] = useState("");
  const [source, setSource] = useState("");

  const rows: Row[] = data ?? [];
  const tables = useMemo(
    () => Array.from(new Set(rows.map((r) => r.table_name))).sort(),
    [rows]
  );
  const sources = useMemo(
    () => Array.from(new Set(rows.map((r) => r.change_source))).sort(),
    [rows]
  );

  const filtered = rows.filter(
    (r) =>
      (!table || r.table_name === table) &&
      (!source || r.change_source === source)
  );
  const filtersActive = table !== "" || source !== "";

  return (
    <div className="flex flex-col h-full">
      <PageHeader title="Changelog" />
      <p className="text-sm text-text-secondary mb-3">
        Every create, update and delete is recorded automatically, including
        changes pushed in by Ansible fact collection.{" "}
        <span className="text-text-muted">
          The <span className="font-medium">Source</span> column tells you who
          made the change.
        </span>
      </p>

      <div className="flex flex-wrap items-end gap-3 mb-3">
        <div className="flex flex-col gap-0.5">
          <label htmlFor="changelog-table" className="text-xs font-medium text-text-secondary">
            Table
          </label>
          <select
            id="changelog-table"
            value={table}
            onChange={(e) => setTable(e.target.value)}
            className="border border-border rounded px-2 py-1 text-sm bg-surface"
          >
            <option value="">All tables</option>
            {tables.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-0.5">
          <label htmlFor="changelog-source" className="text-xs font-medium text-text-secondary">
            Source
          </label>
          <select
            id="changelog-source"
            value={source}
            onChange={(e) => setSource(e.target.value)}
            className="border border-border rounded px-2 py-1 text-sm bg-surface"
          >
            <option value="">All sources</option>
            {sources.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        {filtersActive && (
          <button
            type="button"
            onClick={() => {
              setTable("");
              setSource("");
            }}
            className="text-sm text-primary-700 hover:text-primary-800 underline underline-offset-2 px-1 py-1"
          >
            Clear filters
          </button>
        )}
        <p className="text-sm text-text-muted ml-auto" aria-live="polite">
          {isLoading
            ? "Loading…"
            : `${filtered.length} entr${filtered.length === 1 ? "y" : "ies"}`}
        </p>
      </div>

      {isError && (
        <div
          role="alert"
          className="mb-3 px-3 py-2.5 rounded border border-error bg-error-subtle flex items-center justify-between gap-3"
        >
          <p className="text-sm text-text">
            Couldn't load the changelog: {(error as Error).message}
          </p>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="shrink-0 px-2.5 py-1 text-sm rounded border border-border bg-surface hover:bg-surface-raised disabled:opacity-50"
          >
            {isFetching ? "Retrying…" : "Retry"}
          </button>
        </div>
      )}

      {isLoading && <ChangeSkeleton />}

      {!isLoading && !isError && filtered.length === 0 && (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center max-w-md py-10">
            <p className="text-sm font-medium">No changes match these filters.</p>
            {filtersActive ? (
              <p className="text-sm text-text-muted mt-1">
                Widen the filters — or{" "}
                <button
                  type="button"
                  onClick={() => {
                    setTable("");
                    setSource("");
                  }}
                  className="underline underline-offset-2 text-primary-700 hover:text-primary-800"
                >
                  clear them
                </button>{" "}
                — to see recorded changes.
              </p>
            ) : (
              <p className="text-sm text-text-muted mt-1">
                Once records are created or edited anywhere in the CMDB, every
                field-level change shows up here.
              </p>
            )}
          </div>
        </div>
      )}

      {!isLoading && !isError && filtered.length > 0 && (
        <div className="bg-surface rounded-lg border border-border overflow-auto flex-1">
          <table className="w-full text-sm">
            <caption className="sr-only">
              Field-level audit trail: when, where, which field, and what
              changed.
            </caption>
            <thead className="bg-neutral-100 text-text-secondary sticky top-0">
              <tr>
                <th scope="col" className="text-left px-3 py-2 font-medium">When</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Record</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Field</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Old → New</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Source</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((c) => (
                <tr key={c.id} className="border-t border-border align-top">
                  <td className="px-3 py-2 whitespace-nowrap text-text-secondary">
                    <time dateTime={String(c.changed_at)}>
                      {new Date(c.changed_at).toLocaleString()}
                    </time>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span className="font-mono text-xs">{c.table_name}</span>{" "}
                    <span className="text-text-muted font-mono text-xs">
                      #{c.record_id}
                    </span>
                  </td>
                  <td className="px-3 py-2">{c.field_name}</td>
                  <td className="px-3 py-2">
                    <span className="inline-flex items-center gap-1.5 flex-wrap">
                      <DiffValue value={c.old_value} kind="old" />
                      <span aria-hidden="true" className="text-text-muted">→</span>
                      <DiffValue value={c.new_value} kind="new" />
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <span className="px-2 py-0.5 rounded bg-neutral-100 text-xs text-text-secondary">
                      {c.change_source}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

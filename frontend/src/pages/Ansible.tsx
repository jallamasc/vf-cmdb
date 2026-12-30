import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import PageHeader from "../components/PageHeader";

/**
 * Issue #28 part C — the dynamic inventory reads as an operator's tool:
 * host counts per group up top (the part you actually scan), the raw JSON
 * behind a disclosure for copying into playbooks/debugging, and real
 * loading / empty / error states. aria-live announces group + host totals
 * when the inventory refreshes.
 */

function InventorySkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading inventory" className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {Array.from({ length: 5 }).map((_, i) => (
          <span key={i} className="h-6 rounded-full bg-neutral-200" style={{ width: 90 + i * 14 }} />
        ))}
      </div>
      <div className="rounded-lg bg-neutral-900 p-4 space-y-2">
        {Array.from({ length: 10 }).map((_, i) => (
          <div
            key={i}
            className="h-3 rounded bg-neutral-700/60"
            style={{ width: `${40 + ((i * 37) % 55)}%` }}
          />
        ))}
      </div>
      <p className="sr-only">Loading Ansible inventory…</p>
    </div>
  );
}

export default function Ansible() {
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["ansible-inventory"],
    queryFn: () => api.ansibleInventory(),
  });
  const [showRaw, setShowRaw] = useState(false);

  const groups = useMemo(() => {
    if (!data || typeof data !== "object") return [] as { name: string; hosts: string[] }[];
    return Object.keys(data as Record<string, unknown>)
      .filter((k) => k !== "_meta")
      .map((k) => ({
        name: k,
        hosts: ((data as Record<string, any>)[k]?.hosts as string[] | undefined) ?? [],
      }));
  }, [data]);

  const totalHosts = groups.reduce((n, g) => n + g.hosts.length, 0);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <PageHeader title="Ansible Dynamic Inventory" />
          <p className="text-sm text-text-secondary">
            Live inventory in Ansible's JSON format, grouped by role, site, OS
            and type. The <code className="font-mono text-xs bg-neutral-100 px-1 rounded">cmdb_inventory.py</code>{" "}
            script serves this same data to <code className="font-mono text-xs bg-neutral-100 px-1 rounded">ansible-playbook</code>.
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          disabled={isFetching}
          aria-busy={isFetching}
          className="shrink-0 px-3 py-1.5 bg-primary-600 text-white rounded text-sm hover:bg-primary-700 disabled:opacity-60"
        >
          {isFetching ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {isError && (
        <div
          role="alert"
          className="mb-3 px-3 py-2.5 rounded border border-error bg-error-subtle flex items-center justify-between gap-3"
        >
          <p className="text-sm text-text">
            Failed to load the inventory: {(error as Error).message}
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

      {isLoading && <InventorySkeleton />}

      {!isLoading && !isError && (
        <>
          {/* Totals are announced to screen readers when they change. */}
          <p className="sr-only" aria-live="polite">
            {groups.length} group{groups.length === 1 ? "" : "s"}, {totalHosts}{" "}
            host{totalHosts === 1 ? "" : "s"}.
          </p>

          {groups.length === 0 ? (
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center max-w-md py-10">
                <p className="text-sm font-medium">No hosts in the inventory yet.</p>
                <p className="text-sm text-text-muted mt-1">
                  Devices appear here once their facts have been collected —
                  check that Ansible fact collection has run against at least
                  one site.
                </p>
              </div>
            </div>
          ) : (
            <>
              <ul className="flex flex-wrap gap-2 mb-3" aria-label="Inventory groups">
                {groups.map((g) => (
                  <li
                    key={g.name}
                    className="px-2 py-0.5 bg-neutral-100 border border-border rounded text-xs font-mono text-text-secondary"
                  >
                    {g.name}{" "}
                    <span className="text-text-muted">({g.hosts.length})</span>
                  </li>
                ))}
              </ul>

              <details
                className="flex-1 min-h-0 flex flex-col rounded-lg border border-border bg-surface"
                open={showRaw}
                onToggle={(e) => setShowRaw((e.target as HTMLDetailsElement).open)}
              >
                <summary className="px-3 py-2 text-sm font-medium cursor-pointer hover:bg-surface-raised rounded-lg select-none">
                  Raw JSON inventory ({totalHosts} hosts)
                </summary>
                <pre
                  tabIndex={0}
                  aria-label="Raw inventory JSON"
                  className="flex-1 m-0 mt-1 bg-neutral-900 text-emerald-300 text-xs rounded-b-lg p-4 overflow-auto"
                >
                  {JSON.stringify(data, null, 2)}
                </pre>
              </details>
            </>
          )}
        </>
      )}
    </div>
  );
}

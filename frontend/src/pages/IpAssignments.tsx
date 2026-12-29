import { useCallback, useMemo, useState } from "react";
import { useMutation, useQueryClient, useQueries } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import { api, Row } from "../api";
import {
  textCol,
  roCol,
  numCol,
  fkCol,
  ipCol,
  selectCol,
} from "../lib/columns";

/**
 * Post-Phase-6 QA (round 3) — "IP assignments are completely manual... I
 * should see all available IPs on a dropdown from IPv4 and IPv6."
 *
 * There is no endpoint that enumerates EVERY free address in a subnet (and
 * a literal dropdown of, say, a /16's ~65,000 free hosts wouldn't be
 * usable anyway) — the backend only ever computes ONE next-free address at
 * a time (`/ipam/subnets/{id}/next-ip` for IPv4, gap-aware and
 * range_from/range_to-respecting; `/next-reserved?family=ipv6` for IPv6,
 * same gap-aware walk honoring the subnet's reservation anchor). This
 * panel — shown once a row is selected, mirroring the `SuggestAbbreviation`/
 * `StencilPanel` idiom already used elsewhere in this app — offers a
 * one-click "Suggest next free IP" for whichever subnet that row already
 * has picked, instead of requiring the operator to look one up by hand and
 * type it in. There is also NO IPv4-to-IPv6 correspondence table anywhere
 * in this schema (only `IpAssignment` carrying both address columns on the
 * SAME row) — suggesting one address never touches or assumes anything
 * about the other.
 */

// ---------------------------------------------------------------------------
// Async-state primitives (loading / error) — Issue #28 part B.
// ---------------------------------------------------------------------------

/** Shimmering placeholder rows announced politely to screen readers. */
function TableSkeleton({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-md border p-4 space-y-2.5"
      style={{ borderColor: "var(--color-border)", background: "var(--color-surface)" }}
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: 6 }).map((_, i) => (
        <div
          key={i}
          className="h-4 rounded animate-pulse"
          aria-hidden="true"
          style={{
            width: `${94 - (i % 4) * 14}%`,
            background: "var(--color-neutral-200)",
            opacity: 1 - i * 0.12,
          }}
        />
      ))}
    </div>
  );
}

/** Error state with a working retry; text carries the meaning, colour accents. */
function LoadError({
  what,
  message,
  onRetry,
}: {
  what: string;
  message?: string;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="rounded-md border p-4"
      style={{
        borderColor: "var(--color-error)",
        background: "var(--color-error-subtle)",
        color: "var(--color-text)",
      }}
    >
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-2.5 w-2.5 rounded-full"
          style={{ background: "var(--color-error)" }}
        />
        <p className="text-sm font-semibold">Couldn&apos;t load {what}</p>
      </div>
      <p className="mt-1 text-sm" style={{ color: "var(--color-text-secondary)" }}>
        {message ?? "The backend didn't respond. Check your connection and try again."}
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-3 rounded px-3 py-1.5 text-sm font-medium hover:opacity-90"
        style={{ background: "var(--color-error)", color: "#ffffff" }}
      >
        Try again
      </button>
    </div>
  );
}

/**
 * Same lookup batch as `useLookups`, but this page also needs the error +
 * retry half of the async contract (that hook only exposes isLoading).
 */
function useIpAssignLookups(slugs: string[]) {
  const qc = useQueryClient();
  const results = useQueries({
    queries: slugs.map((s) => ({ queryKey: [s], queryFn: () => api.list(s) })),
  });
  const map: Record<string, Row[]> = {};
  slugs.forEach((s, i) => (map[s] = (results[i].data as Row[]) ?? []));
  const isLoading = results.some((r) => r.isLoading);
  const isError = results.some((r) => r.isError);
  const retry = useCallback(() => {
    slugs.forEach((s) => qc.invalidateQueries({ queryKey: [s] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slugs.join("|"), qc]);
  return { map, isLoading, isError, retry };
}

// ---------------------------------------------------------------------------

function SuggestIpPanel({
  row,
  onChanged,
}: {
  row: Row;
  onChanged: () => void;
}) {
  const [status, setStatus] = useState<string | null>(null);
  const isErrorStatus = status != null && /error|fail|no free/i.test(status);

  const suggestV4 = useMutation({
    mutationFn: async () => {
      const result = await api.nextIp(Number(row.subnet_ipv4_id));
      await api.update("ip-assignments", row.id, { ipv4_address: result.next_ip });
      return result.next_ip as string;
    },
    onSuccess: (ip) => {
      setStatus(`IPv4 set to ${ip}.`);
      onChanged();
    },
    onError: (e: unknown) => setStatus(e instanceof Error ? e.message : "No free IPv4 address"),
  });

  const suggestV6 = useMutation({
    mutationFn: async () => {
      const result = await api.nextReserved(Number(row.subnet_ipv6_id), "ipv6");
      await api.update("ip-assignments", row.id, { ipv6_address: result.ip });
      return result.ip as string;
    },
    onSuccess: (ip) => {
      setStatus(`IPv6 set to ${ip}.`);
      onChanged();
    },
    onError: (e: unknown) => setStatus(e instanceof Error ? e.message : "No free IPv6 address"),
  });

  return (
    <div
      className="px-3 py-2 rounded flex items-center gap-2 flex-wrap"
      style={{ border: "1px solid var(--color-border)", background: "var(--color-surface-raised)" }}
    >
      <button
        type="button"
        onClick={() => {
          setStatus(null);
          suggestV4.mutate();
        }}
        disabled={suggestV4.isPending || !row.subnet_ipv4_id}
        className="px-2.5 py-1 text-sm rounded disabled:opacity-50"
        style={{
          border: "1px solid var(--color-border)",
          background: "var(--color-surface)",
          color: "var(--color-text)",
        }}
        title={row.subnet_ipv4_id ? undefined : "Pick an IPv4 Subnet on this row first"}
      >
        {suggestV4.isPending ? "Looking up…" : "Suggest next free IPv4"}
      </button>
      <button
        type="button"
        onClick={() => {
          setStatus(null);
          suggestV6.mutate();
        }}
        disabled={suggestV6.isPending || !row.subnet_ipv6_id}
        className="px-2.5 py-1 text-sm rounded disabled:opacity-50"
        style={{
          border: "1px solid var(--color-border)",
          background: "var(--color-surface)",
          color: "var(--color-text)",
        }}
        title={row.subnet_ipv6_id ? undefined : "Pick an IPv6 Subnet on this row first"}
      >
        {suggestV6.isPending ? "Looking up…" : "Suggest next free IPv6"}
      </button>
      <span
        className="text-xs"
        role="status"
        aria-live="polite"
        style={{ color: isErrorStatus ? "var(--color-error)" : "var(--color-text-secondary)" }}
      >
        {status}
      </span>
    </div>
  );
}

export default function IpAssignments() {
  const qc = useQueryClient();
  const { map, isLoading, isError, retry } = useIpAssignLookups([
    "subnets-ipv4",
    "subnets-ipv6",
  ]);
  const [selected, setSelected] = useState<Row | null>(null);
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );

  const subnetOpts = (map["subnets-ipv4"] ?? []).map((s) => ({
    id: s.id,
    abbreviation: s.network_cidr,
  }));
  const subnet6Opts = (map["subnets-ipv6"] ?? []).map((s) => ({
    id: s.id,
    abbreviation: s.network_cidr,
  }));

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      fkCol("subnet_ipv4_id", "IPv4 Subnet", subnetOpts),
      ipCol("ipv4_address", "IPv4", "lan"),
      fkCol("subnet_ipv6_id", "IPv6 Subnet", subnet6Opts),
      ipCol("ipv6_address", "IPv6", "lan"),
      textCol("assigned_to_type", "Assigned Type", 150),
      numCol("assigned_to_id", "Assigned ID"),
      textCol("interface_name", "Interface"),
      textCol("dns_name", "DNS Name", 200),
      selectCol("is_primary", "Primary", [true, false], { width: 120 }),
      selectCol("status", "Status", ["active", "reserved", "deprecated"], {
        width: 140,
      }),
      textCol("notes", "Notes"),
    ],
    [map]
  );
  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">IP Assignments</h1>
        <LoadError what="IP assignments" onRetry={retry} />
      </div>
    );
  if (isLoading)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">IP Assignments</h1>
        <TableSkeleton label="Loading IP assignments" />
      </div>
    );
  return (
    <EntityGrid
      resource="ip-assignments"
      title="IP Assignments"
      description="Individual IP address bindings to devices, VMs and interfaces. Pick a Subnet first, then select the row below to suggest its next free address instead of typing one by hand."
      columns={columns}
      newRowDefaults={{ status: "active", is_primary: false }}
      onSelectionChanged={handleSelection}
      panel={
        selected ? (
          <SuggestIpPanel
            row={selected}
            onChanged={() => qc.invalidateQueries({ queryKey: ["ip-assignments"] })}
          />
        ) : (
          <div
            className="px-3 py-2 rounded text-sm border border-dashed"
            style={{ borderColor: "var(--color-border)", color: "var(--color-text-muted)" }}
          >
            Select a row below to suggest its next free IPv4/IPv6 address.
          </div>
        )
      }
    />
  );
}

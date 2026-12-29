import { useMemo, useState, useCallback } from "react";
import { useMutation, useQueryClient, useQueries } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import { api } from "../api";
import {
  textCol,
  roCol,
  numCol,
  fkCol,
  selectCol,
} from "../lib/columns";

interface DeviceOpt {
  id: number;
  abbreviation: string;
}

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
function usePortLookups(slugs: string[]) {
  const qc = useQueryClient();
  const results = useQueries({
    queries: slugs.map((s) => ({ queryKey: [s], queryFn: () => api.list(s) })),
  });
  const map: Record<string, any[]> = {};
  slugs.forEach((s, i) => (map[s] = (results[i].data as any[]) ?? []));
  const isLoading = results.some((r) => r.isLoading);
  const isError = results.some((r) => r.isError);
  const retry = useCallback(() => {
    slugs.forEach((s) => qc.invalidateQueries({ queryKey: [s] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slugs.join("|"), qc]);
  return { map, isLoading, isError, retry };
}

/**
 * Post-Phase-6 QA (round 3) — "the devices should have a section to add
 * the number of ports"/bulk port creation. Creating one `DeviceInterface`
 * row at a time was the only option before; this generates a whole range
 * (`startPort`..`startPort+count-1`) for one device in a single action.
 * There is no bulk-create endpoint on the backend, so this loops
 * `api.create` sequentially (one POST per port) — small counts (a switch
 * rarely has more than a few dozen ports) make that entirely fine, and
 * sequential (not parallel) keeps each port's own changelog entry ordered
 * and avoids hammering the same device row's naming/validation logic with
 * concurrent writes.
 */
function BulkPortCreator({
  deviceOpts,
  defaultDeviceId,
  onCreated,
}: {
  deviceOpts: DeviceOpt[];
  defaultDeviceId: number | "";
  onCreated: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [deviceId, setDeviceId] = useState<number | "">(defaultDeviceId);
  const [startPort, setStartPort] = useState("1");
  const [count, setCount] = useState("24");
  const [mode, setMode] = useState("access");
  const [progress, setProgress] = useState<string | null>(null);
  const progressIsError = progress != null && /fail|error/i.test(progress);

  const generate = useMutation({
    mutationFn: async () => {
      const start = Number(startPort) || 1;
      const n = Math.max(0, Math.min(500, Number(count) || 0));
      for (let i = 0; i < n; i++) {
        setProgress(`Creating port ${i + 1} of ${n}…`);
        await api.create("device-interfaces", {
          network_device_id: deviceId,
          port_number: start + i,
          port_mode: mode,
          admin_status: "up",
        });
      }
      return n;
    },
    onSuccess: (n) => {
      setProgress(`Created ${n} port(s).`);
      onCreated();
    },
    onError: (e: unknown) => setProgress(e instanceof Error ? e.message : "Failed to generate ports"),
  });

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-expanded={false}
        className="px-2.5 py-1 text-sm rounded hover:opacity-90"
        style={{ background: "var(--color-primary-600)", color: "#ffffff" }}
      >
        + Generate ports
      </button>
    );
  }

  const fieldStyle = {
    border: "1px solid var(--color-border)",
    background: "var(--color-surface)",
    color: "var(--color-text)",
  } as const;

  return (
    <div
      className="rounded-md p-3 flex items-end gap-3 flex-wrap"
      style={{
        border: "1px solid var(--color-primary-300)",
        background: "var(--color-info-subtle)",
      }}
    >
      <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
        Device
        <select
          value={deviceId}
          onChange={(e) => setDeviceId(e.target.value === "" ? "" : Number(e.target.value))}
          className="rounded px-2 py-1 text-sm"
          style={fieldStyle}
        >
          <option value="">— select device —</option>
          {deviceOpts.map((d) => (
            <option key={d.id} value={d.id}>
              {d.abbreviation}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
        Start port
        <input
          type="number"
          min={1}
          value={startPort}
          onChange={(e) => setStartPort(e.target.value)}
          className="rounded px-2 py-1 text-sm w-24"
          style={fieldStyle}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
        Count
        <input
          type="number"
          min={1}
          max={500}
          value={count}
          onChange={(e) => setCount(e.target.value)}
          className="rounded px-2 py-1 text-sm w-24"
          style={fieldStyle}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
        Mode
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value)}
          className="rounded px-2 py-1 text-sm"
          style={fieldStyle}
        >
          <option value="access">access</option>
          <option value="trunk">trunk</option>
          <option value="aggregation">aggregation</option>
          <option value="disabled">disabled</option>
        </select>
      </label>
      <button
        type="button"
        onClick={() => {
          setProgress(null);
          generate.mutate();
        }}
        disabled={generate.isPending || !deviceId || !count}
        className="px-3 py-1.5 text-sm rounded disabled:opacity-50"
        style={{ background: "var(--color-success)", color: "#0b3b2a" }}
      >
        {generate.isPending ? "Generating…" : "Generate"}
      </button>
      <button
        type="button"
        onClick={() => setOpen(false)}
        aria-expanded={true}
        className="px-2.5 py-1.5 text-sm rounded"
        style={{
          border: "1px solid var(--color-border)",
          background: "var(--color-surface)",
          color: "var(--color-text)",
        }}
      >
        Close
      </button>
      <span
        className="text-xs basis-full"
        role="status"
        aria-live="polite"
        style={{ color: progressIsError ? "var(--color-error)" : "var(--color-text-secondary)" }}
      >
        {progress}
      </span>
    </div>
  );
}

export default function PortConfig() {
  const qc = useQueryClient();
  const { map, isLoading, isError, retry } = usePortLookups([
    "network-devices",
    "vlans",
  ]);

  const deviceOpts = (map["network-devices"] ?? []).map((d) => ({
    id: d.id,
    abbreviation: d.vf_friendly_name || d.vf_long_name || `dev-${d.id}`,
  }));
  const vlanOpts = (map["vlans"] ?? []).map((v) => ({
    id: v.id,
    abbreviation: `${v.vlan_id ?? ""} ${v.name ?? ""}`.trim() || `vlan-${v.id}`,
  }));

  // Post-Phase-6 QA (round 3) — "The device port config should be grouped
  // by Device, this is a very unmanageable list." AG Grid Community (this
  // app's edition — see tech.md) has no row-grouping feature (that's an
  // Enterprise-only module), so this mirrors the SAME "filter by X"
  // idiom `Vlans.tsx` already uses for the identical problem (too many
  // unrelated rows in one flat grid): a device picker that narrows the
  // grid down to one device's ports, plus a default sort on the Device
  // column so even the unfiltered "All devices" view visually clusters
  // each device's ports together instead of interleaving them.
  const [deviceFilter, setDeviceFilter] = useState<number | "">("");

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      // `sort: "asc"` gives every device's ports a default visual grouping
      // even when "All devices" is selected below. `network_device_id` is
      // now nullable (models.py's own comment: "relaxed to nullable so a
      // data port can be owned by any device class") — the legacy/default
      // path for a network device's own ports, still shown first.
      fkCol("network_device_id", "Device", deviceOpts, { sort: "asc" }),
      // Bug fix (round 4 follow-up) — the polymorphic owner pair
      // (`owner_device_type`/`owner_device_id`) was completely absent from
      // this grid, so a port belonging to a physical server, workstation
      // or generic entity (not a network device) could never be created
      // or edited here at all — `ports.py`'s `interface_owner()` already
      // resolves this pair (winning over `network_device_id` when both
      // are set), the UI just never exposed it. Plain type+id columns,
      // mirroring the SAME polymorphic-reference idiom
      // `IpAssignments.tsx`'s `assigned_to_type`/`assigned_to_id` already
      // uses, rather than a dynamic per-row FK dropdown.
      selectCol(
        "owner_device_type",
        "Owner Type",
        [null, "network-devices", "physical-servers", "workstations", "generic-entities"],
        { width: 170 }
      ),
      numCol("owner_device_id", "Owner ID"),
      numCol("port_number", "Port"),
      selectCol(
        "port_mode",
        "Mode",
        ["access", "trunk", "aggregation", "disabled"],
        { width: 150 }
      ),
      textCol("portgroup", "Port Group"),
      textCol("aggregation_id", "Agg ID"),
      fkCol("pvid_vlan_id", "PVID VLAN", vlanOpts),
      textCol("objective", "Objective", 150),
      textCol("speed", "Speed"),
      textCol("connected_device_type", "Conn Type"),
      numCol("connected_device_id", "Conn ID"),
      textCol("connected_port", "Conn Port"),
      selectCol("admin_status", "Admin", ["up", "down"], { width: 120 }),
      textCol("description", "Description", 180),
      textCol("notes", "Notes"),
    ],
    [map]
  );
  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">Device Port Configuration</h1>
        <LoadError what="ports" onRetry={retry} />
      </div>
    );
  if (isLoading)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">Device Port Configuration</h1>
        <TableSkeleton label="Loading ports" />
      </div>
    );
  return (
    <EntityGrid
      resource="device-interfaces"
      title="Device Port Configuration"
      description="Switch/router interface configuration, grouped by Device. Pick a device below to focus on just its ports, or leave it on “All devices” — the Device column stays sorted so each device's ports still cluster together. A port on a physical server, workstation or generic entity (not a network device) uses Owner Type + Owner ID instead of Device."
      columns={columns}
      newRowDefaults={() => ({
        admin_status: "up",
        port_mode: "access",
        network_device_id: deviceFilter || deviceOpts[0]?.id || null,
      })}
      externalFilter={deviceFilter === "" ? undefined : (row) => row.network_device_id === deviceFilter}
      toolbarExtra={
        <div className="flex items-center gap-3 flex-wrap">
          <label
            className="text-sm flex items-center gap-1.5"
            style={{ color: "var(--color-text-secondary)" }}
          >
            Device:
            <select
              aria-label="Filter by device"
              value={deviceFilter}
              onChange={(e) => setDeviceFilter(e.target.value === "" ? "" : Number(e.target.value))}
              className="rounded px-2 py-1 text-sm"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            >
              <option value="">All devices</option>
              {deviceOpts.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.abbreviation}
                </option>
              ))}
            </select>
          </label>
          <BulkPortCreator
            deviceOpts={deviceOpts}
            defaultDeviceId={deviceFilter}
            onCreated={() => qc.invalidateQueries({ queryKey: ["device-interfaces"] })}
          />
        </div>
      }
    />
  );
}

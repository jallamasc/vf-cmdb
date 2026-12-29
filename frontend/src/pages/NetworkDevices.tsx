import { useCallback, useMemo, useState } from "react";
import { useMutation, useQueryClient, useQueries } from "@tanstack/react-query";
import type { ICellRendererParams } from "ag-grid-community";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import SequenceGapHelper from "../components/SequenceGapHelper";
import ThemeNamePicker, { ThemeSelection } from "../components/ThemeNamePicker";
import DevicePhotoPanel from "../components/DevicePhotoPanel";
import { api, Row } from "../api";
import {
  useFieldVisibility,
  filterHiddenColumns,
  textCol,
  roCol,
  numCol,
  fkCol,
  ipCol,
  deviceLinkCol,
  deviceTypeIconCol,
  withThemeDisplay,
} from "../lib/columns";

const LK = [
  "sites",
  "racks",
  "network-device-types",
  "network-subtypes",
  "brands",
];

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
function useDeviceLookups(slugs: string[]) {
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

export default function NetworkDevices() {
  const { map, isLoading, isError, retry } = useDeviceLookups(LK);
  const qc = useQueryClient();
  // Phase 4 Req 10 — themed "Simple Name" picker, opened per row.
  const [pickerRow, setPickerRow] = useState<Row | null>(null);
  // Phase 5 Task 23 (Req 19.1) — photo manager for the selected device.
  const [selected, setSelected] = useState<Row | null>(null);
  // Issue #33 — site scoping for this listing.
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );
  const applyTheme = useMutation({
    mutationFn: ({ id, selection }: { id: number; selection: ThemeSelection }) =>
      api.update("network-devices", id, {
        alternative_name: selection.name,
        theme_name: selection.name,
        theme_category: selection.category,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["network-devices"] });
      setPickerRow(null);
    },
  });
  const createMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api.create("network-devices", payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["network-devices"] }),
  });
  // Phase 5 Task 24 (Req 20.2) — respect any administrator-hidden columns
  // for this grid (managed in Reference Data's Field Visibility panel).
  const hiddenFields = useFieldVisibility("network-devices");
  const columns = useMemo(
    () =>
      filterHiddenColumns(
        [
          roCol("id", "ID", 70),
          // Phase 5 Req 6.2/7.1: device-type icon, pulsing when recently
          // active (last_fact_sync_at within 24h).
          deviceTypeIconCol(
            "device_type_id",
            "",
            map["network-device-types"],
            "last_fact_sync_at"
          ),
          // Bug fix (post-Phase-6 QA, round 3) — column-order convention:
          // ID -> Fantastic Name (editable) -> VF Long Name -> VF Short
          // Name -> rest. "Simple Name" (`alternative_name`, still a
          // free-text cell — manual entry always works) plus its themed-
          // picker button fill the Fantastic Name slot, moved up front.
          textCol("alternative_name", "Fantastic Name", 140),
          {
            headerName: "Theme",
            width: 90,
            editable: false,
            cellRenderer: (p: ICellRendererParams) => (
              <button
                type="button"
                onClick={() => setPickerRow(p.data)}
                title="Pick a networking-themed simple name"
                aria-label={`Pick a networking-themed simple name for row ${p.data?.id ?? ""}`}
                className="px-2 py-0.5 text-xs rounded"
                style={{
                  border: "1px solid var(--color-border)",
                  background: "var(--color-surface)",
                  color: "var(--color-text)",
                }}
              >
                🎭 Pick
              </button>
            ),
          },
          // FEAT-7: the long name opens the device detail dashboard.
          deviceLinkCol("vf_long_name", "VF Long Name", "network_devices", 240),
          // Bug fix (round 5 QA) — same "combine the real code with the
          // theme name" fix as Sites.tsx's Site Code column: this is the
          // device's own identity field, so it should read
          // "FANTASTICNAME-vf_friendly_name" whenever a theme name is set,
          // not just the raw value.
          withThemeDisplay(textCol("vf_friendly_name", "VF Short Name", 150), "vf_friendly_name"),
          fkCol("site_id", "Site", map["sites"]),
          fkCol("rack_id", "Rack", map["racks"]),
          numCol("rack_unit", "U"),
          fkCol("device_type_id", "Type", map["network-device-types"]),
          fkCol("subtype_id", "Subtype", map["network-subtypes"]),
          fkCol("brand_id", "Brand", map["brands"]),
          numCol("consecutive", "Seq"),
          textCol("model", "Model"),
          textCol("serial_number", "Serial"),
          textCol("os_version", "OS Version"),
          ipCol("management_ipv4", "Mgmt IPv4", "management"),
          ipCol("management_ipv6", "Mgmt IPv6", "management"),
          textCol("management_fqdn", "Mgmt FQDN", 200),
          textCol("default_ip", "Default IP"),
          textCol("bitwarden_collection_ref", "Bitwarden Ref"),
          textCol("description", "Description", 200),
          textCol("notes", "Notes"),
        ],
        hiddenFields
      ),
    [map, hiddenFields]
  );
  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">Network Devices</h1>
        <LoadError what="network devices" onRetry={retry} />
      </div>
    );
  if (isLoading)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">Network Devices</h1>
        <TableSkeleton label="Loading network devices" />
      </div>
    );
  return (
    <div className="flex flex-col h-full">
      <SequenceGapHelper
        onPick={(prefix, sequence) =>
          createMut.mutate({ name_prefix: prefix, sequence_number: sequence })
        }
      />
      <div className="flex-1">
        <EntityGrid
          resource="network-devices"
          title="Network Devices"
          description="Switches, routers, firewalls and access points. Long name auto-generates from type, brand and sequence. Click a long name to open that device’s dashboard. “Simple Name” can be typed freely or picked from the networking theme."
          columns={columns}
          panel={<DevicePhotoPanel resource="network-devices" selected={selected} />}
          onSelectionChanged={handleSelection}
          toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
          listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
        />
      </div>
      <ThemeNamePicker
        open={pickerRow != null}
        initialCategory="networking"
        selectedName={pickerRow?.theme_name ?? null}
        onSelect={(selection) => {
          if (pickerRow) applyTheme.mutate({ id: pickerRow.id, selection });
        }}
        onClose={() => setPickerRow(null)}
      />
    </div>
  );
}

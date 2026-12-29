import { useCallback, useMemo, useState } from "react";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import DevicePhotoPanel from "../components/DevicePhotoPanel";
import {
  useLookups,
  textCol,
  roCol,
  numCol,
  fkCol,
  ipCol,
  deviceLinkCol,
  generatedCol,
  withThemeDisplay,
} from "../lib/columns";
import { useThemePicker } from "../lib/useThemePicker";
import { Row } from "../api";

const LK = [
  "sites",
  "compute-device-types",
  "brands",
  "device-roles",
  "os-families",
  "os-versions",
];

export default function Workstations() {
  const { map, isLoading } = useLookups(LK);
  // Phase 5 Task 23 (Req 19.1) — photo manager for the selected workstation.
  const [selected, setSelected] = useState<Row | null>(null);
  // Issue #33 — site scoping for this listing.
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );
  // Round 6 QA — a real catalogue-backed `theme_name` + one-click picker.
  // `alternative_name` below is now just a plain free-text alias ("Alt
  // Name") since `theme_name` is the real catalogue-picked field.
  const theme = useThemePicker("workstations");
  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("alternative_name", "Alt Name", 140),
      textCol("theme_name", "Fantastic Name", 150),
      theme.column,
      // FEAT-7: the long name opens the device detail dashboard.
      deviceLinkCol("vf_long_name", "VF Long Name", "workstations", 240),
      withThemeDisplay(generatedCol("vf_short_name", "VF Short Name", 130), "vf_short_name"),
      fkCol("site_id", "Site", map["sites"]),
      fkCol("device_type_id", "Device Type", map["compute-device-types"]),
      fkCol("brand_id", "Brand", map["brands"]),
      fkCol("role_id", "Role", map["device-roles"]),
      fkCol("os_family_id", "OS Family", map["os-families"]),
      fkCol("os_version_id", "OS Version", map["os-versions"]),
      numCol("consecutive", "Seq"),
      textCol("serial_number", "Serial"),
      ipCol("management_ipv4", "Mgmt IPv4", "lan"),
      textCol("management_fqdn", "Mgmt FQDN", 200),
      textCol("bitwarden_collection_ref", "Bitwarden Ref"),
      textCol("notes", "Notes"),
    ],
    [map, theme.column]
  );
  // Issue #28 part C — skeleton shaped like the grid that replaces it.
  if (isLoading)
    return (
      <div role="status" aria-busy="true" aria-label="Loading workstations" className="space-y-3 py-2">
        <div className="h-9 w-64 rounded bg-neutral-200" />
        <div className="rounded border border-border overflow-hidden">
          <div className="h-10 bg-neutral-100 border-b border-border" />
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="flex gap-3 px-3 py-3 border-b border-border last:border-b-0">
              <span className="h-3.5 w-12 rounded bg-neutral-100" />
              <span className="h-3.5 w-40 rounded bg-neutral-200" />
              <span className="h-3.5 flex-1 rounded bg-neutral-100" style={{ opacity: 1 - i * 0.1 }} />
            </div>
          ))}
        </div>
        <p className="sr-only">Loading workstations…</p>
      </div>
    );
  return (
    <>
      <EntityGrid
        resource="workstations"
        title="Workstations"
        description="End-user workstations, laptops and thin clients. The 🎭 button picks a Fantastic Name from the themed catalogue; click a long name to open that workstation's dashboard."
        columns={columns}
        panel={<DevicePhotoPanel resource="workstations" selected={selected} />}
        onSelectionChanged={handleSelection}
        toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
        listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
      />
      {theme.picker}
    </>
  );
}

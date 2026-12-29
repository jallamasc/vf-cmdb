import { useMemo, useState } from "react";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import {
  useLookups,
  textCol,
  roCol,
  numCol,
  fkCol,
  ipCol,
  deviceLinkCol,
} from "../lib/columns";
import { useThemePicker } from "../lib/useThemePicker";

const LK = [
  "physical-servers",
  "sites",
  "cluster-types",
  "os-families",
  "os-versions",
  "device-roles",
];

export default function VirtualMachines() {
  const { map, isLoading } = useLookups(LK);
  // Issue #33 — site scoping for this listing.
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  // Round 6 QA — a real catalogue-backed `theme_name` + one-click picker.
  // `friendly_name` below is now just a plain free-text alias ("Alt
  // Name") since `theme_name` is the real catalogue-picked field.
  const theme = useThemePicker("virtual-machines");
  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("friendly_name", "Alt Name", 140),
      textCol("theme_name", "Fantastic Name", 150),
      theme.column,
      // FEAT-7: the short name opens the device detail dashboard.
      deviceLinkCol("vf_short_name", "VF Short Name", "virtual_machines", 170),
      fkCol("host_server_id", "Host Server", map["physical-servers"]),
      fkCol("site_id", "Site", map["sites"]),
      fkCol("cluster_type_id", "Cluster", map["cluster-types"]),
      fkCol("role_id", "Role", map["device-roles"]),
      fkCol("os_family_id", "OS Family", map["os-families"]),
      fkCol("os_version_id", "OS Version", map["os-versions"]),
      numCol("consecutive", "Seq"),
      ipCol("management_ipv4", "Mgmt IPv4", "servers"),
      ipCol("management_ipv6", "Mgmt IPv6", "servers"),
      textCol("management_fqdn", "Mgmt FQDN", 200),
      textCol("description", "Description", 200),
      textCol("notes", "Notes"),
    ],
    [map, theme.column]
  );
  // Issue #28 part C — skeleton shaped like the grid that replaces it.
  if (isLoading)
    return (
      <div role="status" aria-busy="true" aria-label="Loading virtual machines" className="space-y-3 py-2">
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
        <p className="sr-only">Loading virtual machines…</p>
      </div>
    );
  return (
    <>
      <EntityGrid
        resource="virtual-machines"
        title="Virtual Machines"
        description="Guest VMs hosted on physical servers. The short name auto-generates from role, OS and sequence; the 🎭 button picks a Fantastic Name from the themed catalogue. Click a short name to open that VM's dashboard."
        columns={columns}
        toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
        listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
      />
      {theme.picker}
    </>
  );
}

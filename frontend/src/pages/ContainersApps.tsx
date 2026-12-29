import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import { StencilPanel } from "../components/StencilField";
import {
  useLookups,
  textCol,
  roCol,
  numCol,
  fkCol,
  ipCol,
  selectCol,
  generatedCol,
  withThemeDisplay,
} from "../lib/columns";
import { useThemePicker } from "../lib/useThemePicker";
import { Row } from "../api";

const LK = [
  "virtual-machines",
  "physical-servers",
  "sites",
  "app-types",
  "device-roles",
];

export default function ContainersApps() {
  const qc = useQueryClient();
  const { map, isLoading } = useLookups(LK);
  // Phase 6 Task 27 (Req 10.2-10.4) — ContainerApp has no dedicated per-id
  // detail page (unlike physical-servers/virtual-machines/etc's
  // DeviceDashboard route), so its own grid's selection panel is the entry
  // point for the stencil override this page's model now carries (Task 26).
  const [selected, setSelected] = useState<Row | null>(null);
  // Issue #33 — site scoping for this listing.
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );
  // Round 6 QA — a real catalogue-backed `theme_name` + one-click picker.
  // `friendly_name` below is now just a plain free-text alias ("Alt
  // Name") since `theme_name` is the real catalogue-picked field.
  const theme = useThemePicker("containers-apps");
  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("friendly_name", "Alt Name", 140),
      textCol("theme_name", "Fantastic Name", 150),
      theme.column,
      withThemeDisplay(generatedCol("vf_short_name", "VF Short Name", 130), "vf_short_name"),
      selectCol("container_type", "Type", ["cn", "ap"], { width: 120 }),
      fkCol("host_vm_id", "Host VM", map["virtual-machines"]),
      fkCol("host_server_id", "Host Server", map["physical-servers"]),
      fkCol("site_id", "Site", map["sites"]),
      fkCol("app_type_id", "App Type", map["app-types"]),
      fkCol("role_id", "Role", map["device-roles"]),
      textCol("version", "Version"),
      numCol("consecutive", "Seq"),
      ipCol("ipv4_address", "IPv4", "services"),
      ipCol("ipv6_address", "IPv6", "services"),
      textCol("description", "Description", 200),
      textCol("notes", "Notes"),
    ],
    [map, theme.column]
  );
  if (isLoading) return <div className="text-slate-500">Loading…</div>;
  return (
    <>
      <EntityGrid
        resource="containers-apps"
        title="Containers & Applications"
        description="Containerised workloads and applications running on VMs or servers. Pick a Fantastic Name from the themed catalogue with the 🎭 button."
        columns={columns}
        newRowDefaults={{ container_type: "cn" }}
        toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
        listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
        panel={
          <StencilPanel
            resource="containers-apps"
            label="container/app"
            selected={selected}
            onChanged={() => qc.invalidateQueries({ queryKey: ["containers-apps"] })}
          />
        }
        onSelectionChanged={handleSelection}
      />
      {theme.picker}
    </>
  );
}

// Issue #60 — UI surface for the ADR-002 kernel resource `ports` (ADR-002 §3):
// the polymorphic port table. `owner_type` is a registry slug ("network-devices",
// "generic-entities", "patch-panels", …) and `owner_id` the owning row — no FK
// is possible on a polymorphic owner, so integrity stays at the CRUD layer
// (the owner must exist). Port names copy the panel silkscreen (ETH14, HDMI1…).
//
// Chosen as a standalone page rather than wiring into the existing per-device
// port surfaces (PortConfig / PortConfigView): those pages are typed to the
// legacy `device_interfaces`/`patch_panel_ports` tables and a kernel-wide,
// owner-polymorphic listing reads best as its own surface — a port here can
// belong to ANY registry resource, not just one device type.
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import { textCol, roCol, selectCol, numCol } from "../lib/columns";
import { api } from "../api";

const RESOURCE = "ports";

const PORT_KIND_VALUES = ["rj45", "sfp", "hdmi", "dp", "usbc", "tb", "power", "other"];

const REQUIRED_FIELDS: RequiredField[] = [
  { field: "owner_type", label: "Owner Type", hint: "A registry slug, e.g. network-devices, patch-panels, generic-entities." },
  { field: "owner_id", label: "Owner ID", hint: "The id of the owning row in that resource." },
  { field: "port_name", label: "Port Name", hint: "Copies the silkscreen, e.g. ETH14 — unique per owner." },
  { field: "port_kind", label: "Port Kind" },
];

export default function Ports() {
  // Shared with EntityGrid's own query (same key) — one fetch backs both.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("owner_type", "Owner Type", 170),
      numCol("owner_id", "Owner ID"),
      textCol("port_name", "Port Name", 130),
      selectCol("port_kind", "Port Kind", [...PORT_KIND_VALUES]),
      textCol("label", "Label", 200),
      textCol("notes", "Notes"),
    ],
    []
  );

  const empty = (rows?.length ?? 0) === 0;

  return (
    <EntityGrid
      resource={RESOURCE}
      title="Ports (kernel)"
      description="The polymorphic port table (ADR-002): every physical port in the estate — data, video, USB and power — owned by any registry resource via Owner Type + Owner ID. Port names copy the silkscreen and are unique per owner; cables reference these rows by id going forward."
      columns={columns}
      newRowDefaults={{
        owner_type: "network-devices",
        owner_id: 1,
        port_name: "ETH1",
        port_kind: "rj45",
      }}
      requiredFields={REQUIRED_FIELDS}
      panel={
        empty ? (
          <EmptyState
            title="No kernel ports recorded yet"
            description="Add one with “+ Add row” — point Owner Type at a registry slug (e.g. network-devices) and Owner ID at that row's id, then name the port as printed on the device."
          />
        ) : undefined
      }
    />
  );
}

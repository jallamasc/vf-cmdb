import { useCallback, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import DevicePhotoPanel from "../components/DevicePhotoPanel";
import { StencilPanel } from "../components/StencilField";
import {
  useLookups,
  textCol,
  roCol,
  numCol,
  fkCol,
  selectCol,
  boolCol,
  jsonArrayCol,
  namingComputedCol,
  modeToggleCol,
  withThemeDisplay,
} from "../lib/columns";
import { useThemePicker } from "../lib/useThemePicker";
import { NAMING_MODE_VALUES } from "../lib/namingMode";
import { api, Row } from "../api";
import type { ColDef, ICellRendererParams } from "ag-grid-community";

type Kind =
  | "patch-panels"
  | "power"
  | "cables"
  | "racks"
  | // Issue #61 — the two generic-CRUD network relations that had no surface.
  "subnet-role-assignments"
  | "interface-vlan-memberships"
  | "alert-rules"
  | "alert-deliveries";

interface Config {
  resource: string;
  title: string;
  description: string;
  lookups: string[];
  build: (l: Record<string, any[]>, themeCol?: ColDef) => ColDef[];
  defaults: Record<string, any>;
  /** Phase 5 Task 23 (Req 19.1) — PowerDevice/PatchPanel support an
   * uploaded photo; Cable/Rack rows don't. */
  photoPanel?: boolean;
  /** Phase 6 Task 27 (Req 10.2-10.4) — PowerDevice/PatchPanel/Rack now also
   * carry their own per-record Stencil_Override (Task 26); Cable doesn't
   * (it isn't a stencil-rendered device). */
  stencilPanel?: boolean;
  /** Round 6 QA — this resource has a real theme_name/theme_category pair
   * with a catalogue-backed picker (Cable is the one Kind here that
   * doesn't — see naming.py/models.py comments for why). */
  themeName?: boolean;
  /** Issue #33 — rows are site-scoped: show the shared SiteFilter and
   * pass the selection to the server as a `site_id` query param. */
  siteFilter?: boolean;
  /** Issue #28 part C — alerting reads as rules → deliveries: each page
   * cross-links its other half. */
  alertLink?: { to: string; label: string };
  /** Issue #63 — per-row "Send test" button (POST …/test-dispatch) with
   * the outcome surfaced inline in an aria-live region. */
  testDispatch?: boolean;
}

const CONFIGS: Record<Kind, Config> = {
  "patch-panels": {
    resource: "patch-panels",
    title: "Patch Panels",
    description:
      "Structured cabling patch panels mounted in racks. Panel ID is auto-generated from the parent rack and a per-rack sequence.",
    lookups: ["racks"],
    build: (l, themeCol) => [
      roCol("id", "ID", 70),
      fkCol("rack_id", "Rack", l.racks),
      numCol("rack_unit", "Rack U"),
      numCol("port_count", "Ports"),
      withThemeDisplay(namingComputedCol("panel_id_label", "Panel ID", 160), "panel_id_label"),
      // Round 6 QA — PatchPanel had no nickname field at all before; a
      // real catalogue-backed one now coexists with the auto-generated
      // Panel ID above (never overwrites it — see naming.py's
      // generate_patch_panel, which only ever writes panel_id_label).
      ...(themeCol ? [textCol("theme_name", "Fantastic Name", 150), themeCol] : []),
      // Phase 5 Task 28 (Req 23.1) — switch to "manual" to type a Panel ID
      // directly.
      modeToggleCol("naming_mode", "Naming Mode", [...NAMING_MODE_VALUES]),
      selectCol("side", "Side", ["front", "rear", "both"]),
      textCol("notes", "Notes"),
    ],
    defaults: { port_count: 24, side: "front" },
    photoPanel: true,
    stencilPanel: true,
    themeName: true,
  },
  power: {
    resource: "power-devices",
    title: "Power Devices",
    description:
      "UPS units and PDUs supplying rack power. VF Long Name is auto-generated from the parent site/rack, device type, and a sequence number.",
    lookups: ["sites", "racks"],
    build: (l, themeCol) => [
      roCol("id", "ID", 70),
      fkCol("site_id", "Site", l.sites),
      fkCol("rack_id", "Rack", l.racks),
      selectCol("device_type", "Type", ["ups", "pdu"]),
      numCol("device_number", "No."),
      textCol("brand", "Brand"),
      textCol("model", "Model"),
      textCol("serial_number", "Serial"),
      withThemeDisplay(namingComputedCol("vf_long_name", "VF Long Name", 200), "vf_long_name"),
      // Round 6 QA — PowerDevice had no nickname field at all before.
      ...(themeCol ? [textCol("theme_name", "Fantastic Name", 150), themeCol] : []),
      // Phase 5 Task 28 (Req 23.1) — switch to "manual" to type a VF Long
      // Name directly.
      modeToggleCol("naming_mode", "Naming Mode", [...NAMING_MODE_VALUES]),
      textCol("notes", "Notes"),
    ],
    defaults: { device_type: "pdu" },
    siteFilter: true,
    photoPanel: true,
    stencilPanel: true,
    themeName: true,
  },
  cables: {
    resource: "cables",
    title: "Cables",
    description: "Structured cabling and patch cords between ports.",
    lookups: [],
    build: () => [
      roCol("id", "ID", 70),
      selectCol("cable_type", "Type", ["structured", "patchcord"]),
      textCol("port_a_type", "A Type"),
      numCol("port_a_id", "A ID"),
      textCol("label_a", "A Label"),
      textCol("port_b_type", "B Type"),
      numCol("port_b_id", "B ID"),
      textCol("label_b", "B Label"),
      textCol("media_type", "Media"),
      numCol("length_meters", "Length (m)"),
      textCol("notes", "Notes"),
    ],
    defaults: { cable_type: "patchcord" },
  },
  // UX-3: racks carry simple_name + the auto-generated vf_long_name but had no
  // tabular view — the Rack View page only draws the elevation diagram.
  racks: {
    resource: "racks",
    title: "Racks",
    description:
      "Rack inventory. VF Long Name is auto-generated from the parent site and the rack's grid coordinates; use the Rack View page for the elevation diagram.",
    lookups: ["sites", "datacenter-floors", "rooms", "sections", "rack-types"],
    build: (l, themeCol) => [
      roCol("id", "ID", 70),
      withThemeDisplay(textCol("simple_name", "Simple Name", 170), "simple_name"),
      textCol("code", "Code", 120),
      // Round 6 QA — a real catalogue-backed nickname alongside
      // `simple_name` (never overwritten by naming.generate_rack, which
      // only ever writes vf_long_name).
      ...(themeCol ? [textCol("theme_name", "Fantastic Name", 150), themeCol] : []),
      namingComputedCol("vf_long_name", "VF Long Name", 220),
      // Phase 5 Task 28 (Req 23.1) — switch to "manual" to type a VF Long
      // Name directly.
      modeToggleCol("naming_mode", "Naming Mode", [...NAMING_MODE_VALUES]),
      fkCol("site_id", "Site", l.sites),
      fkCol("datacenter_floor_id", "Floor", l["datacenter-floors"]),
      fkCol("room_id", "Room", l.rooms),
      fkCol("section_id", "Section", l.sections),
      fkCol("rack_type_id", "Rack Type", l["rack-types"]),
      textCol("grid_coordinates", "Grid Coords", 130),
      numCol("total_units", "Total U"),
      textCol("description", "Description", 220),
      textCol("notes", "Notes"),
    ],
    defaults: { total_units: 42 },
    siteFilter: true,
    stencilPanel: true,
    themeName: true,
  },
  // Issue #61 — slim listings for the two generic-CRUD network relations
  // that had no page and no DeviceDashboard tab (the dashboard tab list is
  // backend-driven and these aren't device relations, so a listing is the
  // smaller honest change than wiring backend relation plumbing).
  "subnet-role-assignments": {
    resource: "subnet-role-assignments",
    title: "Subnet Role Assignments",
    description:
      "Reserved roles inside a subnet: gateways, HSRP/VRRP VIPs, static reservations. A row pins a role — optionally a slot number and an address — to one subnet; locked rows (the gateway, typically) are protected from deletion.",
    lookups: ["subnets-ipv4", "subnets-ipv6"],
    build: (l) => [
      roCol("id", "ID", 70),
      fkCol("subnet_ipv4_id", "IPv4 Subnet", l["subnets-ipv4"]),
      fkCol("subnet_ipv6_id", "IPv6 Subnet", l["subnets-ipv6"]),
      textCol("role", "Role", 140),
      numCol("slot_number", "Slot No."),
      textCol("ipv4_address", "IPv4 Address", 160),
      textCol("ipv6_address", "IPv6 Address", 200),
      textCol("label", "Label"),
      boolCol("is_locked", "Locked"),
      textCol("notes", "Notes"),
    ],
    defaults: { role: "reserved" },
  },
  "interface-vlan-memberships": {
    resource: "interface-vlan-memberships",
    title: "Interface VLAN Memberships",
    description:
      "Which VLANs each device interface carries — one row per (interface, VLAN) pair. Tagged=false marks the interface's untagged/native VLAN. The same pairs are editable inline on the switch port panels.",
    lookups: ["device-interfaces", "vlans"],
    build: (l) => [
      roCol("id", "ID", 70),
      fkCol("interface_id", "Interface", l["device-interfaces"], { width: 240 }),
      fkCol("vlan_id", "VLAN", l.vlans),
      boolCol("tagged", "Tagged"),
    ],
    defaults: { tagged: true },
  },
  "alert-rules": {
    resource: "alert-rules",
    title: "Alert Rules",
    description:
      "What gets announced, and where. A rule watches chosen entity types for create/update/delete actions and fans the notification out to one or more channels. Every attempt is recorded on the delivery log.",
    lookups: [],
    build: () => [
      roCol("id", "ID", 70),
      textCol("name", "Name", 150),
      textCol("description", "Description"),
      jsonArrayCol("entity_types", "Entity Types", 200, {
        hint: '["network-devices"]',
        requireStrings: true,
      }),
      jsonArrayCol("change_actions", "Actions", 120, {
        hint: '["create","update"]',
        requireStrings: true,
      }),
      jsonArrayCol("channels", "Channels", 120, {
        hint: '["email"]',
        requireStrings: true,
      }),
      boolCol("enabled", "Enabled"),
      roCol("created_at", "Created At", 180),
      roCol("updated_at", "Updated At", 180),
    ],
    defaults: { enabled: true },
    alertLink: { to: "/alert-deliveries", label: "Delivery log →" },
    // Issue #63 — the last API-only endpoint outside the machine-facing
    // ones gets its one-click caller here.
    testDispatch: true,
  },
  "alert-deliveries": {
    resource: "alert-deliveries",
    title: "Alert Deliveries",
    description:
      "What actually went out. One row per notification attempt: which rule fired, when, over which channel, and whether it succeeded. Read-only — outcomes come from the delivery run, rules are managed on the Alert Rules page.",
    lookups: [],
    build: () => [
      roCol("id", "ID", 70),
      roCol("rule_id", "Rule ID", 80),
      roCol("change_log_id", "Change Log ID", 120),
      roCol("triggered_at", "Triggered At", 180),
      roCol("channel", "Channel", 100),
      roCol("success", "Success"),
      roCol("error_summary", "Error Summary"),
    ],
    defaults: {},
    alertLink: { to: "/alert-rules", label: "← Alert Rules" },
  },
};

/** Issue #28 part C — skeleton for the lookup dependency, matching the grid
 * toolbar + table shape that replaces it so nothing jumps when data lands. */
function GridSkeleton({ label }: { label: string }) {
  return (
    <div role="status" aria-busy="true" aria-label={`Loading ${label}`} className="space-y-3 py-2">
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
      <p className="sr-only">Loading {label}…</p>
    </div>
  );
}

export default function SimpleGridPage({ kind }: { kind: Kind }) {
  const cfg = CONFIGS[kind];
  const qc = useQueryClient();
  const { map, isLoading } = useLookups(cfg.lookups);
  // Round 6 QA — always called (hooks can't be conditional), only actually
  // wired into `columns`/rendered below for kinds that have `themeName`.
  const theme = useThemePicker(cfg.resource);
  const columns = useMemo(
    () => cfg.build(map, cfg.themeName ? theme.column : undefined),
    [cfg, map, theme.column]
  );
  // Phase 5 Task 23 (Req 19.1) — photo manager for the selected row, only on
  // the kinds whose model actually has a photo_url column. Phase 6 Task 27
  // (Req 10.2-10.4) — same selection drives the stencil-override panel too.
  const needsSelection = cfg.photoPanel || cfg.stencilPanel;
  const [selected, setSelected] = useState<Row | null>(null);
  // Issue #33 — site scoping (racks + power only).
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  // Issue #63 — outcome of the last "Send test" click on the alert-rules
  // grid, announced through the toolbar's aria-live region.
  const [testState, setTestState] = useState<{
    ruleId: number;
    kind: "sending" | "ok" | "error";
    message: string;
  } | null>(null);
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );
  // Issue #63 — POST …/alert-rules/{id}/test-dispatch. The backend answers
  // 202 {message, change_log_id} once the dispatch is ACCEPTED and then
  // delivers asynchronously, so the success copy points at the delivery
  // log instead of claiming a delivery happened.
  const runTest = useCallback(async (ruleId: number, ruleName: string) => {
    setTestState({
      ruleId,
      kind: "sending",
      message: `Sending test dispatch for “${ruleName}”…`,
    });
    try {
      const res = await api.testDispatch(ruleId);
      setTestState({
        ruleId,
        kind: "ok",
        message:
          `Test accepted for “${ruleName}”: ${res.message} ` +
          `(change log #${res.change_log_id}). The delivery outcome appears ` +
          `on the delivery log shortly.`,
      });
    } catch (err) {
      setTestState({
        ruleId,
        kind: "error",
        message:
          `Test dispatch FAILED for “${ruleName}”: ` +
          `${err instanceof Error ? err.message : String(err)}. ` +
          `Nothing was sent; check the backend logs and retry.`,
      });
    }
  }, []);
  // Issue #63 — a field-less action column (skipped by field-visibility
  // filtering, like the other cellRenderer-only columns) so each rule row
  // carries its own one-click "Send test".
  const sendTestColumn = useMemo(
    (): ColDef => ({
      colId: "send-test",
      headerName: "Test",
      editable: false,
      sortable: false,
      filter: false,
      resizable: false,
      width: 110,
      cellRenderer: (p: ICellRendererParams) => {
        const id = p.data?.id;
        if (id == null) return null;
        const busy =
          testState != null &&
          testState.ruleId === id &&
          testState.kind === "sending";
        return (
          <button
            type="button"
            disabled={busy}
            onClick={() => runTest(id, p.data?.name || `rule #${id}`)}
            className="rounded border border-border bg-surface px-2 py-0.5 text-xs font-medium text-primary-700 hover:bg-surface-raised hover:text-primary-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 disabled:opacity-50 disabled:cursor-wait"
            aria-label={`Send test dispatch for rule ${p.data?.name || id}`}
          >
            {busy ? "Sending…" : "Send test"}
          </button>
        );
      },
    }),
    [runTest, testState]
  );
  if (isLoading && cfg.lookups.length)
    return <GridSkeleton label={cfg.title.toLowerCase()} />;
  return (
    <>
      <EntityGrid
        resource={cfg.resource}
        title={cfg.title}
        description={cfg.description}
        columns={cfg.testDispatch ? [...columns, sendTestColumn] : columns}
        newRowDefaults={cfg.defaults}
        panel={
          needsSelection ? (
            <div className="space-y-3">
              {cfg.stencilPanel && (
                <StencilPanel
                  resource={cfg.resource}
                  label={cfg.title.toLowerCase()}
                  selected={selected}
                  onChanged={() => qc.invalidateQueries({ queryKey: [cfg.resource] })}
                />
              )}
              {cfg.photoPanel && (
                <DevicePhotoPanel resource={cfg.resource} selected={selected} />
              )}
            </div>
          ) : undefined
        }
        toolbarExtra={
          <>
            {cfg.siteFilter && <SiteFilter value={siteFilter} onChange={setSiteFilter} />}
            {cfg.alertLink && (
              <Link
                to={cfg.alertLink.to}
                className="text-sm text-primary-700 hover:text-primary-800 underline underline-offset-2 whitespace-nowrap"
              >
                {cfg.alertLink.label}
              </Link>
            )}
            {cfg.testDispatch && (
              // Issue #63 — the region exists before the first click so a
              // screen reader is already subscribed when the message lands.
              <div
                aria-live="polite"
                role="status"
                className={
                  "text-sm max-w-md whitespace-normal " +
                  (testState?.kind === "error"
                    ? "text-red-700"
                    : "text-text-secondary")
                }
              >
                {testState?.message}
              </div>
            )}
          </>
        }
        listParams={cfg.siteFilter && siteFilter !== "" ? { site_id: siteFilter } : undefined}
        onSelectionChanged={needsSelection ? handleSelection : undefined}
      />
      {cfg.themeName && theme.picker}
    </>
  );
}

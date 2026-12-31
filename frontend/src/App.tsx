import { lazy, Suspense } from "react";
import { Routes, Route } from "react-router-dom";
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import PlaceholderPage from "./pages/PlaceholderPage";
import { TableSkeleton } from "./components/StatusStates";
import { Database, FileText } from "lucide-react";

/*
 * Issue #85 — route-level code splitting.
 *
 * Every route except the landing page (`Dashboard`) and the tiny
 * `PlaceholderPage` is loaded on demand, so a first visit only downloads the
 * chunk(s) for the route it actually renders — previously the single entry
 * bundle shipped every page (and ag-grid, react-simple-maps, world-atlas)
 * to everyone.
 *
 * The fallback reuses the shared `TableSkeleton` primitive from
 * StatusStates.tsx (issue #64): `role="status"`, `aria-busy`, the label
 * announced to screen readers via an sr-only span, decorative shimmer bars —
 * the same loading state every page already shows while its data loads.
 */
const RouteFallback = (
  <TableSkeleton label="Loading page…" rows={8} columns={5} />
);

// Grid-heavy listings and views.
const Sites = lazy(() => import("./pages/Sites"));
const Hierarchy = lazy(() => import("./pages/Hierarchy"));
const RackView = lazy(() => import("./pages/RackView"));
const PatchPanelView = lazy(() => import("./pages/PatchPanelView"));
const PowerDeviceView = lazy(() => import("./pages/PowerDeviceView"));
const PowerOutlets = lazy(() => import("./pages/PowerOutlets"));
const PortConfigView = lazy(() => import("./pages/PortConfigView"));
const PhysicalServers = lazy(() => import("./pages/PhysicalServers"));
const VirtualMachines = lazy(() => import("./pages/VirtualMachines"));
const ContainersApps = lazy(() => import("./pages/ContainersApps"));
const Workstations = lazy(() => import("./pages/Workstations"));
const Vlans = lazy(() => import("./pages/Vlans"));
const Subnets = lazy(() => import("./pages/Subnets"));
const IPAM = lazy(() => import("./pages/IPAM"));
const IpAssignments = lazy(() => import("./pages/IpAssignments"));
const NetworkDevices = lazy(() => import("./pages/NetworkDevices"));
const PortConfig = lazy(() => import("./pages/PortConfig"));
const Naming = lazy(() => import("./pages/Naming"));
const ReferenceData = lazy(() => import("./pages/ReferenceData"));
// Issue #78 — the curated brand list gets its own management surface.
const Brands = lazy(() => import("./pages/Brands"));
// Issue #60 — ADR-002 kernel resources get first-class UI surfaces.
const Domains = lazy(() => import("./pages/Domains"));
const NamingRules = lazy(() => import("./pages/NamingRules"));
const LabelTemplates = lazy(() => import("./pages/LabelTemplates"));
const UniqueClaims = lazy(() => import("./pages/UniqueClaims"));
const Ports = lazy(() => import("./pages/Ports"));
const EntityTypeBuilder = lazy(() => import("./pages/EntityTypeBuilder"));
const GenericEntityView = lazy(() => import("./pages/GenericEntityView"));
const Ansible = lazy(() => import("./pages/Ansible"));
// Issue #24 slice D — the provisioning surface (claim a MAC, run history).
const Provisioning = lazy(() => import("./pages/Provisioning"));
const Changelog = lazy(() => import("./pages/Changelog"));
const DeviceDashboard = lazy(() => import("./pages/DeviceDashboard"));
const CablesViewer = lazy(() => import("./pages/CablesViewer"));
const SimpleGridPage = lazy(() => import("./pages/SimpleGridPage"));
const RegionDetail = lazy(() => import("./pages/RegionDetail"));
const Topology = lazy(() => import("./pages/Topology"));
const ImportWizard = lazy(() => import("./pages/ImportWizard"));

export default function App() {
  return (
    // One boundary above the route tree: any navigation to a lazy route
    // shows the page-shaped skeleton while its chunk is fetched.
    <Suspense fallback={RouteFallback}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="sites" element={<Sites />} />
          <Route path="hierarchy" element={<Hierarchy />} />
          <Route path="racks" element={<RackView />} />
          <Route path="racks-list" element={<SimpleGridPage kind="racks" />} />
          <Route path="patch-panel-view" element={<PatchPanelView />} />
          <Route path="patch-panels" element={<SimpleGridPage kind="patch-panels" />} />
          <Route path="power-device-view" element={<PowerDeviceView />} />
          <Route path="power" element={<SimpleGridPage kind="power" />} />
          <Route path="power-outlets" element={<PowerOutlets />} />
          <Route path="cables" element={<CablesViewer />} />
          <Route path="physical-servers" element={<PhysicalServers />} />
          <Route path="virtual-machines" element={<VirtualMachines />} />
          <Route path="containers-apps" element={<ContainersApps />} />
          <Route path="workstations" element={<Workstations />} />
          <Route path="vlans" element={<Vlans />} />
          <Route path="subnets" element={<Subnets />} />
          <Route path="ipam" element={<IPAM />} />
          <Route path="ip-assignments" element={<IpAssignments />} />
          {/* Issue #61 — the two generic-CRUD network relations that had no
              surface anywhere: slim listings on the established grid page. */}
          <Route
            path="subnet-role-assignments"
            element={<SimpleGridPage kind="subnet-role-assignments" />}
          />
          <Route
            path="interface-vlan-memberships"
            element={<SimpleGridPage kind="interface-vlan-memberships" />}
          />
          <Route path="network-devices" element={<NetworkDevices />} />
          <Route path="port-config-view" element={<PortConfigView />} />
          <Route path="port-config" element={<PortConfig />} />
          <Route path="topology" element={<Topology />} />
          <Route path="naming" element={<Naming />} />
          <Route path="reference-data" element={<ReferenceData />} />
          <Route path="brands" element={<Brands />} />
          {/* Issue #60 — ADR-002 kernel resources, next to the reference-data
              surfaces they extend (every route has a nav entry in Layout). */}
          <Route path="domains" element={<Domains />} />
          <Route path="naming-rules" element={<NamingRules />} />
          <Route path="label-templates" element={<LabelTemplates />} />
          <Route path="unique-claims" element={<UniqueClaims />} />
          <Route path="ports" element={<Ports />} />
          <Route path="entity-types" element={<EntityTypeBuilder />} />
          <Route path="entities/:typeSlug" element={<GenericEntityView />} />
          <Route path="ansible" element={<Ansible />} />
          {/* Issue #24 — ADR-003 provisioning, next to the other deploy
              surfaces (Ansible above; nav entry in Layout's Automation group). */}
          <Route path="provisioning" element={<Provisioning />} />
          <Route path="changelog" element={<Changelog />} />
          <Route path="import" element={<ImportWizard />} />
          <Route path="alert-rules" element={<SimpleGridPage kind="alert-rules" />} />
          <Route path="alert-deliveries" element={<SimpleGridPage kind="alert-deliveries" />} />
          {/* FEAT-7: single-device dashboard, linked from every device grid. */}
          <Route path="devices/:type/:id" element={<DeviceDashboard />} />
          {/* Naming-convention modifications (item 4): per-region detail page,
              linked from the Regions grid in Naming Conventions. */}
          <Route path="regions/:id" element={<RegionDetail />} />
          {/* Issue #61 — the stale `/region-map`, `/stencil-library` and
              `/hardware-spec-detail` placeholders were removed rather than
              re-pointed: their real capability (`RegionMap`,
              `StencilLibraryPicker`, `HardwareSpecPanel`) is an inline panel
              that needs a selected device model / region / spec row as
              context, so there is no meaningful standalone surface to route
              to. The nav entries that led here are removed too (Layout.tsx). */}
          <Route path="external-data-seeding" element={<PlaceholderPage title="External Data Seeding" icon={Database} />} />
          <Route path="audit-log" element={<PlaceholderPage title="Audit Log" icon={FileText} />} />
        </Route>
      </Routes>
    </Suspense>
  );
}

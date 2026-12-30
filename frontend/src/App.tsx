import { Routes, Route } from "react-router-dom";
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import Sites from "./pages/Sites";
import Hierarchy from "./pages/Hierarchy";
import RackView from "./pages/RackView";
import PatchPanelView from "./pages/PatchPanelView";
import PowerDeviceView from "./pages/PowerDeviceView";
import PowerOutlets from "./pages/PowerOutlets";
import PortConfigView from "./pages/PortConfigView";
import PhysicalServers from "./pages/PhysicalServers";
import VirtualMachines from "./pages/VirtualMachines";
import ContainersApps from "./pages/ContainersApps";
import Workstations from "./pages/Workstations";
import Vlans from "./pages/Vlans";
import Subnets from "./pages/Subnets";
import IPAM from "./pages/IPAM";
import IpAssignments from "./pages/IpAssignments";
import NetworkDevices from "./pages/NetworkDevices";
import PortConfig from "./pages/PortConfig";
import Naming from "./pages/Naming";
import ReferenceData from "./pages/ReferenceData";
// Issue #78 — the curated brand list gets its own management surface.
import Brands from "./pages/Brands";
// Issue #60 — ADR-002 kernel resources get first-class UI surfaces.
import Domains from "./pages/Domains";
import NamingRules from "./pages/NamingRules";
import LabelTemplates from "./pages/LabelTemplates";
import UniqueClaims from "./pages/UniqueClaims";
import Ports from "./pages/Ports";
import EntityTypeBuilder from "./pages/EntityTypeBuilder";
import GenericEntityView from "./pages/GenericEntityView";
import Ansible from "./pages/Ansible";
import Changelog from "./pages/Changelog";
import DeviceDashboard from "./pages/DeviceDashboard";
import CablesViewer from "./pages/CablesViewer";
import SimpleGridPage from "./pages/SimpleGridPage";
import RegionDetail from "./pages/RegionDetail";
import Topology from "./pages/Topology";
import PlaceholderPage from "./pages/PlaceholderPage";
import ImportWizard from "./pages/ImportWizard";
import { Database, FileText } from "lucide-react";

export default function App() {
  return (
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
  );
}

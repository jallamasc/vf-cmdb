import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useState } from "react";
import VersionFooter from "./VersionFooter";
import {
  Tag,
  Database,
  Workflow,
  History,
  LayoutDashboard,
  MapPin,
  Building2,
  Server,
  Rows3,
  Cable,
  Grid3x3,
  Zap,
  Plug,
  Boxes,
  Container,
  Monitor,
  Network,
  Route,
  MapPinned,
  Hash,
  Router,
  Settings2,
  Settings,
  Layers,
  FolderTree,
  Cpu,
  Library,
  Map,
  FileText,
  Search,
  ChevronLeft,
  ChevronRight,
  Home,
  type LucideIcon,
} from "lucide-react";

// Navigation groups as per spec domains
const NAV_GROUPS: {
  section: string;
  icon: LucideIcon;
  items: { to: string; label: string; icon: LucideIcon }[];
}[] = [
  {
    section: "Inventory",
    icon: Building2,
    items: [
      { to: "/sites", label: "Sites", icon: MapPin },
      { to: "/hierarchy", label: "Physical Hierarchy", icon: FolderTree },
      { to: "/racks", label: "Rack View", icon: Server },
      { to: "/racks-list", label: "Racks (list)", icon: Rows3 },
      { to: "/patch-panel-view", label: "Patch Panel View", icon: Grid3x3 },
      { to: "/patch-panels", label: "Patch Panels (list)", icon: Rows3 },
      { to: "/power-device-view", label: "Power Device View", icon: Zap },
      { to: "/power", label: "Power (list)", icon: Plug },
      { to: "/power-outlets", label: "Power Outlets", icon: Plug },
      { to: "/physical-servers", label: "Physical Servers", icon: Server },
      { to: "/virtual-machines", label: "Virtual Machines", icon: Boxes },
      { to: "/containers-apps", label: "Containers & Apps", icon: Container },
      { to: "/workstations", label: "Workstations", icon: Monitor },
    ],
  },
  {
    section: "Network & IPAM",
    icon: Network,
    items: [
      { to: "/vlans", label: "VLANs", icon: Network },
      { to: "/subnets", label: "Subnets (IPAM)", icon: Route },
      { to: "/ipam", label: "IPAM by Site", icon: MapPinned },
      { to: "/ip-assignments", label: "IP Assignments", icon: Hash },
      { to: "/network-devices", label: "Network Devices", icon: Router },
      { to: "/port-config-view", label: "Port Configuration View", icon: Settings2 },
      { to: "/port-config", label: "Device Port Config (list)", icon: Settings },
    ],
  },
  {
    section: "Racks & Cabling",
    icon: Cable,
    items: [
      { to: "/racks", label: "Rack View", icon: Server },
      { to: "/patch-panel-view", label: "Patch Panel View", icon: Grid3x3 },
      { to: "/power-device-view", label: "Power Device View", icon: Zap },
      { to: "/cables", label: "Cables", icon: Cable },
    ],
  },
  {
    section: "Automation",
    icon: Workflow,
    items: [
      { to: "/ansible", label: "Ansible Inventory", icon: Workflow },
    ],
  },
  {
    section: "Reference / Admin",
    icon: Database,
    items: [
      { to: "/naming", label: "Naming Conventions", icon: Tag },
      { to: "/reference-data", label: "Reference Data", icon: Database },
      { to: "/entity-types", label: "Entity Type Builder", icon: Layers },
      { to: "/region-map", label: "Region Map", icon: Map },
      { to: "/stencil-library", label: "Stencil Library", icon: Library },
      { to: "/hardware-spec-detail", label: "Hardware Spec Detail", icon: Cpu },
      { to: "/external-data-seeding", label: "External Data Seeding", icon: Database },
    ],
  },
  {
    section: "Audit",
    icon: FileText,
    items: [
      { to: "/changelog", label: "Changelog", icon: History },
      { to: "/audit-log", label: "Audit Log", icon: FileText },
    ],
  },
];

// Dashboard route is separate
const DASHBOARD_ROUTE = { to: "/", label: "Dashboard", icon: LayoutDashboard };

export default function Layout() {
  const location = useLocation();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  const toggleSidebar = () => setSidebarCollapsed(!sidebarCollapsed);

  // Breadcrumbs derived from path
  const pathSegments = location.pathname.split("/").filter(Boolean);
  const breadcrumbs = pathSegments.map((segment, index) => ({
    label: segment.charAt(0).toUpperCase() + segment.slice(1).replace(/-/g, " "),
    path: "/" + pathSegments.slice(0, index + 1).join("/"),
  }));

  return (
    <div className="flex h-full min-h-screen bg-background text-text">
      {/* Sidebar */}
      <aside
        className={`flex flex-col shrink-0 overflow-y-auto border-r border-border transition-all duration-300 ${
          sidebarCollapsed ? "w-16" : "w-64"
        }`}
      >
        {/* Logo */}
        <div className="p-4 border-b border-border flex items-center justify-between">
          {!sidebarCollapsed ? (
            <div>
              <div className="text-xl font-bold text-primary-600">Virtualfactor</div>
              <div className="text-xs text-text-muted">IT CMDB</div>
            </div>
          ) : (
            <div className="text-xl font-bold text-primary-600 mx-auto">V</div>
          )}
          <button
            onClick={toggleSidebar}
            className="p-1 rounded-md hover:bg-surface-raised text-text-secondary"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {sidebarCollapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
          </button>
        </div>

        {/* Dashboard link */}
        <nav className="p-2">
          <NavLink
            to={DASHBOARD_ROUTE.to}
            end
            className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium transition-colors ${
                isActive
                  ? "bg-primary-600 text-white"
                  : "text-text-secondary hover:bg-surface-raised hover:text-text"
              }`
            }
          >
            <LayoutDashboard size={18} className="shrink-0" />
            {!sidebarCollapsed && <span>{DASHBOARD_ROUTE.label}</span>}
          </NavLink>
        </nav>

        {/* Navigation groups */}
        <div className="flex-1 overflow-y-auto py-2">
          {NAV_GROUPS.map((group) => {
            const GroupIcon = group.icon;
            return (
              <div key={group.section} className="mb-4">
                {!sidebarCollapsed && (
                  <div className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-text-muted flex items-center gap-2">
                    <GroupIcon size={12} />
                    {group.section}
                  </div>
                )}
                {group.items.map((item) => {
                  const ItemIcon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.to === "/"}
                      className={({ isActive }) =>
                        `flex items-center gap-3 px-4 py-2 text-sm transition-colors ${
                          isActive
                            ? "bg-primary-600 text-white"
                            : "text-text-secondary hover:bg-surface-raised hover:text-text"
                        }`
                      }
                    >
                      <ItemIcon size={16} className="shrink-0" />
                      {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                    </NavLink>
                  );
                })}
              </div>
            );
          })}
        </div>

        {/* Version footer */}
        <VersionFooter />
      </aside>

      {/* Main content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Top bar */}
        <header className="sticky top-0 z-10 border-b border-border bg-surface shadow-sm">
          <div className="px-6 py-3 flex items-center justify-between">
            <div className="flex items-center gap-4">
              {/* Breadcrumbs */}
              <nav className="flex items-center gap-2 text-sm">
                <NavLink to="/" className="text-text-secondary hover:text-text">
                  <Home size={16} />
                </NavLink>
                {breadcrumbs.map((crumb, idx) => (
                  <span key={crumb.path} className="flex items-center gap-2">
                    <span className="text-text-muted">/</span>
                    <NavLink
                      to={crumb.path}
                      className="text-text-secondary hover:text-text truncate max-w-xs"
                    >
                      {crumb.label}
                    </NavLink>
                  </span>
                ))}
              </nav>
            </div>
            <div className="flex items-center gap-4">
              {/* Global search placeholder */}
              <div className="relative">
                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-text-muted" size={16} />
                <input
                  type="search"
                  placeholder="Search… (placeholder)"
                  className="pl-9 pr-3 py-1.5 w-64 rounded-md border border-border bg-surface-raised text-sm placeholder-text-muted focus:outline-none focus:ring-2 focus:ring-primary-500 focus:border-transparent"
                  disabled
                />
              </div>
              {/* Theme toggle placeholder */}
              <button
                className="p-1.5 rounded-md hover:bg-surface-raised text-text-secondary"
                aria-label="Toggle theme"
                disabled
              >
                <span className="text-xs">🌙</span>
              </button>
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
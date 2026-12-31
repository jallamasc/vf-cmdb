import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useLayoutEffect, useState } from "react";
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
  Map,
  FileText,
  FileSpreadsheet,
  Bell,
  Moon,
  Sun,
  ChevronLeft,
  ChevronRight,
  Home,
  HardDriveDownload,
  type LucideIcon,
} from "lucide-react";

// Issue #76 — the shell's theme toggle actually drives the theme now. It sets
// `data-theme` on <html>, which is the selector tokens.css ([data-theme="dark"]
// / [data-theme="light"], lines 253/307) and index.css (AG Grid dark blocks)
// already key off. Persisted in localStorage; falls back to the OS preference
// (prefers-color-scheme) until the user picks a theme explicitly.
const THEME_STORAGE_KEY = "vf-cmdb.theme";
type Theme = "dark" | "light";

function readStoredTheme(): Theme {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "dark" || stored === "light") return stored;
  } catch {
    // localStorage unavailable (private mode, storage disabled) — fall through.
  }
  return typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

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
      { to: "/racks-list", label: "Racks (list)", icon: Rows3 },
      { to: "/patch-panels", label: "Patch Panels (list)", icon: Rows3 },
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
      // Issue #61 — the two generic-CRUD relations that had no surface
      // anywhere; slim listings next to the other IPAM tables.
      { to: "/subnet-role-assignments", label: "Subnet Role Assignments", icon: Hash },
      { to: "/interface-vlan-memberships", label: "Interface VLAN Members", icon: Network },
      { to: "/network-devices", label: "Network Devices", icon: Router },
      { to: "/port-config-view", label: "Port Configuration View", icon: Settings2 },
      { to: "/port-config", label: "Device Port Config (list)", icon: Settings },
      { to: "/topology", label: "Topology Diagram", icon: Map },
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
      // Issue #24 — the provisioning surface: claim a MAC, run history.
      { to: "/provisioning", label: "Provisioning", icon: HardDriveDownload },
    ],
  },
  {
    section: "Reference / Admin",
    icon: Database,
    items: [
      { to: "/naming", label: "Naming Conventions", icon: Tag },
      { to: "/reference-data", label: "Reference Data", icon: Database },
      // Issue #78 — management surface for the curated brands list.
      { to: "/brands", label: "Brands", icon: Tag },
      { to: "/entity-types", label: "Entity Type Builder", icon: Layers },
      // Issue #61 — the stale Region Map / Stencil Library / Hardware Spec
      // Detail entries were removed: those capabilities are inline panels
      // (RegionMap in RegionDetail, StencilLibraryPicker / HardwareSpecPanel
      // on device-type rows) with no standalone page to link to.
      { to: "/external-data-seeding", label: "External Data Seeding", icon: Database },
      { to: "/import", label: "Bulk Import", icon: FileSpreadsheet },
    ],
  },
  {
    // Issue #60 — the ADR-002 kernel resources (schema owned by code, edited
    // as data), grouped next to the Reference/Admin naming surfaces.
    section: "Kernel Resources",
    icon: Database,
    items: [
      { to: "/domains", label: "Domains", icon: Database },
      { to: "/naming-rules", label: "Naming Rules", icon: Tag },
      { to: "/label-templates", label: "Label Templates", icon: Layers },
      { to: "/unique-claims", label: "Unique Claims", icon: Hash },
      { to: "/ports", label: "Ports (kernel)", icon: Plug },
    ],
  },
  {
    section: "Audit",
    icon: FileText,
    items: [
      { to: "/changelog", label: "Changelog", icon: History },
      { to: "/audit-log", label: "Audit Log", icon: FileText },
      { to: "/alert-rules", label: "Alert Rules", icon: Bell },
    ],
  },
];

// Dashboard route is separate
const DASHBOARD_ROUTE = { to: "/", label: "Dashboard", icon: LayoutDashboard };

export default function Layout() {
  const location = useLocation();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  // Initialised from the persisted choice, with prefers-color-scheme as the
  // fallback, and applied to <html data-theme> (useLayoutEffect so the theme
  // lands before first paint — no light-flash on a dark preference).
  const [theme, setTheme] = useState<Theme>(readStoredTheme);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const toggleTheme = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Storage unavailable — the toggle still works for this session.
    }
  };

  const toggleSidebar = () => setSidebarCollapsed(!sidebarCollapsed);

  // Breadcrumbs derived from path
  const pathSegments = location.pathname.split("/").filter(Boolean);
  const breadcrumbs = pathSegments.map((segment, index) => ({
    label: segment.charAt(0).toUpperCase() + segment.slice(1).replace(/-/g, " "),
    path: "/" + pathSegments.slice(0, index + 1).join("/"),
  }));

  return (
    <div className="flex h-full min-h-screen bg-background text-text">
      <a
        href="#main"
        className="sr-only focus-visible:not-sr-only focus-visible:absolute focus-visible:left-2 focus-visible:top-2 focus-visible:z-50 focus-visible:rounded-md focus-visible:bg-primary-600 focus-visible:px-3 focus-visible:py-2 focus-visible:text-sm focus-visible:font-medium focus-visible:text-white focus-visible:ring-2 focus-visible:ring-primary-400"
      >
        Skip to main content
      </a>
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
            className="p-1 rounded-md hover:bg-surface-raised text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {sidebarCollapsed ? (
              <ChevronRight size={18} aria-hidden="true" />
            ) : (
              <ChevronLeft size={18} aria-hidden="true" />
            )}
          </button>
        </div>

        {/* Dashboard link */}
        <nav className="p-2">
          <NavLink
            to={DASHBOARD_ROUTE.to}
            end
            aria-label={DASHBOARD_ROUTE.label}
            className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
                isActive
                  ? "bg-primary-600 text-white"
                  : "text-text-secondary hover:bg-surface-raised hover:text-text"
              }`
            }
          >
            <LayoutDashboard size={18} className="shrink-0" aria-hidden="true" />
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
                    <GroupIcon size={12} aria-hidden="true" />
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
                      aria-label={item.label}
                      className={({ isActive }) =>
                        `flex items-center gap-3 px-4 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
                          isActive
                            ? "bg-primary-600 text-white"
                            : "text-text-secondary hover:bg-surface-raised hover:text-text"
                        }`
                      }
                    >
                      <ItemIcon size={16} className="shrink-0" aria-hidden="true" />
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
              <nav className="flex items-center gap-2 text-sm" aria-label="Breadcrumb">
                <NavLink
                  to="/"
                  aria-label="Home"
                  className="text-text-secondary hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 rounded"
                >
                  <Home size={16} aria-hidden="true" />
                </NavLink>
                {breadcrumbs.map((crumb, idx) => (
                  <span key={crumb.path} className="flex items-center gap-2">
                    <span className="text-text-muted" aria-hidden="true">
                      /
                    </span>
                    <NavLink
                      to={crumb.path}
                      className="text-text-secondary hover:text-text truncate max-w-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 rounded"
                    >
                      {crumb.label}
                    </NavLink>
                  </span>
                ))}
              </nav>
            </div>
            <div className="flex items-center gap-4">
              {/* Issue #76 — the old global-search placeholder is gone: the
                  only real search in the app lives per grid (EntityGrid), and
                  a shell-level box with no destination was a dead control.
                  A global search can come back once it has somewhere to go. */}
              {/* Theme toggle — sets data-theme on <html>, persisted in
                  localStorage (see readStoredTheme above). */}
              <button
                onClick={toggleTheme}
                className="p-1.5 rounded-md hover:bg-surface-raised text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
                aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
                aria-pressed={theme === "dark"}
                title={theme === "dark" ? "Dark mode (click for light)" : "Light mode (click for dark)"}
              >
                {theme === "dark" ? (
                  <Moon size={16} aria-hidden="true" />
                ) : (
                  <Sun size={16} aria-hidden="true" />
                )}
              </button>
            </div>
          </div>
        </header>

        {/* Page content */}
        <main id="main" className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
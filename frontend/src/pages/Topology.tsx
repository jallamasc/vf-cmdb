import { useState, useEffect, useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api, TopologyGraph, TopologyNode } from "../api";
import { TYPE_HEX } from "../components/RackDiagramSVG";
import { Filter, Search, Loader2, ZoomIn, ZoomOut, Maximize } from "lucide-react";

// Map edge kind to stroke color
const EDGE_KIND_COLORS: Record<string, string> = {
  cable: "#6b7280", // gray
  interface: "#3b82f6", // blue
  vm_host: "#10b981", // green
  vlan: "#8b5cf6", // violet
};

// Default edge kinds to include
const DEFAULT_EDGE_KINDS = ["cable", "interface", "vm_host", "vlan"];

// Map device slug to TYPE_HEX category
const SLUG_TO_CATEGORY: Record<string, keyof typeof TYPE_HEX> = {
  "network-devices": "switch",
  "physical-servers": "server",
  "virtual-machines": "server",
  "containers-apps": "generic",
  "workstations": "server",
  "power-devices": "pdu",
  "patch-panels": "patchpanel",
  "generic-entities": "generic",
};

const DEFAULT_VIEW = { x: 0, y: 0, width: 1000, height: 800 };

export default function Topology() {
  const navigate = useNavigate();
  const [loading, setLoading] = useState(true);
  const [graph, setGraph] = useState<TopologyGraph | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [siteId, setSiteId] = useState<number | "">("");
  const [rackId, setRackId] = useState<number | "">("");
  const [deviceType, setDeviceType] = useState<string>("");
  const [edgeKinds, setEdgeKinds] = useState<string[]>(DEFAULT_EDGE_KINDS);

  // Zoom/pan state
  const [viewBox, setViewBox] = useState(DEFAULT_VIEW);
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const svgContainerRef = useRef<SVGSVGElement>(null);

  const fetchTopology = async () => {
    setLoading(true);
    setError(null);
    try {
      const params: any = {};
      if (siteId !== "") params.site_id = siteId;
      if (rackId !== "") params.rack_id = rackId;
      if (deviceType) params.device_type = deviceType;
      if (edgeKinds.length) params.edge_kind = edgeKinds;
      const data = await api.topology(params);
      setGraph(data);
    } catch (err: any) {
      setError(err.message || "Failed to load topology");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTopology();
  }, [siteId, rackId, deviceType, edgeKinds]); // refetch when filters change

  // Compute node positions (naive grid layout)
  const nodePositions = useMemo(() => {
    if (!graph) return {};
    const positions: Record<string, { x: number; y: number }> = {};
    const cols = Math.ceil(Math.sqrt(graph.nodes.length));
    graph.nodes.forEach((node, idx) => {
      const row = Math.floor(idx / cols);
      const col = idx % cols;
      positions[node.id] = { x: col * 120 + 50, y: row * 120 + 50 };
    });
    return positions;
  }, [graph]);

  // Handle node click: navigate to device dashboard
  const handleNodeClick = (node: TopologyNode) => {
    // node.id is like "network-devices-123"
    const lastHyphenIndex = node.id.lastIndexOf("-");
    const typeSlug = node.id.slice(0, lastHyphenIndex);
    const id = node.id.slice(lastHyphenIndex + 1);
    // Convert kebab-case to underscore for route (as used in DeviceDashboard)
    const routeType = typeSlug.replace(/-/g, "_");
    navigate(`/devices/${routeType}/${id}`);
  };

  // Toggle edge kind
  const toggleEdgeKind = (kind: string) => {
    if (edgeKinds.includes(kind)) {
      setEdgeKinds(edgeKinds.filter(k => k !== kind));
    } else {
      setEdgeKinds([...edgeKinds, kind]);
    }
  };

  // Reset filters
  const resetFilters = () => {
    setSiteId("");
    setRackId("");
    setDeviceType("");
    setEdgeKinds(DEFAULT_EDGE_KINDS);
  };

  // Zoom/pan handlers
  const handleWheel = (e: React.WheelEvent<SVGSVGElement>) => {
    e.preventDefault();
    const delta = e.deltaY > 0 ? 1.1 : 0.9; // zoom out if scrolling down
    const svg = svgContainerRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    const svgX = viewBox.x + (mouseX / rect.width) * viewBox.width;
    const svgY = viewBox.y + (mouseY / rect.height) * viewBox.height;
    const newWidth = viewBox.width * delta;
    const newHeight = viewBox.height * delta;
    const newX = svgX - (mouseX / rect.width) * newWidth;
    const newY = svgY - (mouseY / rect.height) * newHeight;
    setViewBox({ x: newX, y: newY, width: newWidth, height: newHeight });
  };

  const handleMouseDown = (e: React.MouseEvent<SVGSVGElement>) => {
    if (e.button !== 0) return; // left click only
    e.preventDefault();
    setIsDragging(true);
    setDragStart({ x: e.clientX, y: e.clientY });
  };

  const handleMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!isDragging) return;
    e.preventDefault();
    const dx = e.clientX - dragStart.x;
    const dy = e.clientY - dragStart.y;
    const scaleX = viewBox.width / (svgContainerRef.current?.getBoundingClientRect().width || 1000);
    const scaleY = viewBox.height / (svgContainerRef.current?.getBoundingClientRect().height || 800);
    setViewBox(prev => ({
      ...prev,
      x: prev.x - dx * scaleX,
      y: prev.y - dy * scaleY,
    }));
    setDragStart({ x: e.clientX, y: e.clientY });
  };

  const handleMouseUp = () => {
    setIsDragging(false);
  };

  const handleMouseLeave = () => {
    setIsDragging(false);
  };

  const resetView = () => {
    setViewBox(DEFAULT_VIEW);
  };

  // Keyboard-reachable zoom: pan-free, centred on the current view.
  const zoomBy = (factor: number) => {
    setViewBox(prev => {
      const w = prev.width * factor;
      const h = prev.height * factor;
      return { x: prev.x + (prev.width - w) / 2, y: prev.y + (prev.height - h) / 2, width: w, height: h };
    });
  };

  if (error) {
    return (
      <div className="p-8">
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
            <h2 className="font-semibold">Error loading topology</h2>
          </div>
          <p className="mt-1 text-sm">{error}</p>
          <button
            onClick={fetchTopology}
            className="mt-3 rounded px-3 py-1.5 text-sm font-medium hover:opacity-90"
            style={{ background: "var(--color-error)", color: "#ffffff" }}
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 md:p-6">
      <div className="mb-6">
        <h1 className="text-2xl font-bold" style={{ color: "var(--color-text)" }}>Topology Diagram</h1>
        <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
          Visual map of connections derived from cables, interfaces, VM‑host relationships and VLAN membership.
        </p>
      </div>

      {/* Filters toolbar */}
      <div
        className="mb-6 flex flex-wrap items-center gap-4 rounded-lg p-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface-raised)" }}
      >
        <div className="flex items-center gap-2">
          <Filter size={16} aria-hidden="true" style={{ color: "var(--color-text-secondary)" }} />
          <span className="text-sm font-medium" style={{ color: "var(--color-text)" }}>Filters</span>
        </div>
        <div className="flex flex-wrap gap-3">
          <label className="flex items-center gap-1.5 text-sm" style={{ color: "var(--color-text-secondary)" }}>
            Site ID:
            <input
              type="number"
              placeholder="All"
              value={siteId}
              onChange={(e) => setSiteId(e.target.value === "" ? "" : Number(e.target.value))}
              className="w-24 rounded px-2 py-1 text-sm"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
          </label>
          <label className="flex items-center gap-1.5 text-sm" style={{ color: "var(--color-text-secondary)" }}>
            Rack ID:
            <input
              type="number"
              placeholder="All"
              value={rackId}
              onChange={(e) => setRackId(e.target.value === "" ? "" : Number(e.target.value))}
              className="w-24 rounded px-2 py-1 text-sm"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
          </label>
          <label className="flex items-center gap-1.5 text-sm" style={{ color: "var(--color-text-secondary)" }}>
            Device type:
            <select
              value={deviceType}
              onChange={(e) => setDeviceType(e.target.value)}
              className="rounded px-2 py-1 text-sm"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            >
              <option value="">All</option>
              <option value="network-devices">Network Devices</option>
              <option value="physical-servers">Physical Servers</option>
              <option value="virtual-machines">Virtual Machines</option>
              <option value="workstations">Workstations</option>
              <option value="power-devices">Power Devices</option>
              <option value="patch-panels">Patch Panels</option>
              <option value="generic-entities">Generic Entities</option>
            </select>
          </label>
          <div className="flex items-center gap-2" role="group" aria-label="Edge kinds shown">
            <span className="text-sm" style={{ color: "var(--color-text)" }}>Edge kinds:</span>
            {Object.keys(EDGE_KIND_COLORS).map(kind => (
              <label key={kind} className="flex items-center gap-1 text-sm" style={{ color: "var(--color-text-secondary)" }}>
                <input
                  type="checkbox"
                  checked={edgeKinds.includes(kind)}
                  onChange={() => toggleEdgeKind(kind)}
                  className="rounded"
                />
                <span>{kind}</span>
              </label>
            ))}
          </div>
          <button
            onClick={resetFilters}
            className="rounded px-3 py-1 text-sm"
            style={{
              border: "1px solid var(--color-border)",
              background: "var(--color-surface)",
              color: "var(--color-text)",
            }}
          >
            Reset
          </button>
          <button
            onClick={fetchTopology}
            disabled={loading}
            className="flex items-center gap-1 rounded px-3 py-1 text-sm disabled:opacity-50"
            style={{ background: "var(--color-primary-600)", color: "#ffffff" }}
          >
            {loading ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Search size={14} aria-hidden="true" />}
            Refresh
          </button>
        </div>
      </div>

      {/* Main graph area */}
      <div
        className="rounded-lg p-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)", boxShadow: "var(--shadow-sm)" }}
      >
        {loading && !graph ? (
          <div className="flex h-96 items-center justify-center" role="status" aria-live="polite">
            <Loader2 size={32} className="animate-spin" aria-hidden="true" style={{ color: "var(--color-text-muted)" }} />
            <span className="ml-3" style={{ color: "var(--color-text-secondary)" }}>Loading topology…</span>
          </div>
        ) : graph && graph.nodes.length === 0 ? (
          <div className="flex h-96 flex-col items-center justify-center" style={{ color: "var(--color-text-secondary)" }}>
            <p className="mb-2 font-medium">No nodes found.</p>
            <p className="text-sm">Try adjusting filters or adding devices and cables.</p>
          </div>
        ) : graph ? (
          <>
            <div className="mb-4 flex items-center justify-between flex-wrap gap-2">
              <div className="text-sm" role="status" aria-live="polite" style={{ color: "var(--color-text-secondary)" }}>
                Showing {graph.nodes.length} nodes, {graph.edges.length} edges.
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm" style={{ color: "var(--color-text-muted)" }}>
                  Click a node to go to its device dashboard.
                </span>
                {/* Zoom/pan control surface — every control keyboard-reachable
                    with a text label, mirroring the wheel/drag gestures. */}
                <div
                  role="group"
                  aria-label="Zoom controls"
                  className="flex items-center gap-1"
                >
                  <button
                    type="button"
                    onClick={() => zoomBy(0.9)}
                    className="flex items-center gap-1 rounded px-2 py-1 text-xs"
                    style={{
                      border: "1px solid var(--color-border)",
                      background: "var(--color-surface)",
                      color: "var(--color-text)",
                    }}
                  >
                    <ZoomIn size={14} aria-hidden="true" /> Zoom in
                  </button>
                  <button
                    type="button"
                    onClick={() => zoomBy(1.1)}
                    className="flex items-center gap-1 rounded px-2 py-1 text-xs"
                    style={{
                      border: "1px solid var(--color-border)",
                      background: "var(--color-surface)",
                      color: "var(--color-text)",
                    }}
                  >
                    <ZoomOut size={14} aria-hidden="true" /> Zoom out
                  </button>
                  <button
                    type="button"
                    onClick={resetView}
                    className="flex items-center gap-1 rounded px-2 py-1 text-xs"
                    style={{
                      border: "1px solid var(--color-border)",
                      background: "var(--color-surface)",
                      color: "var(--color-text)",
                    }}
                  >
                    <Maximize size={14} aria-hidden="true" /> Fit view
                  </button>
                </div>
              </div>
            </div>

            <svg
              ref={svgContainerRef}
              width="100%"
              height="600"
              viewBox={`${viewBox.x} ${viewBox.y} ${viewBox.width} ${viewBox.height}`}
              className="rounded"
              onWheel={handleWheel}
              onMouseDown={handleMouseDown}
              onMouseMove={handleMouseMove}
              onMouseUp={handleMouseUp}
              onMouseLeave={handleMouseLeave}
              style={{
                cursor: isDragging ? 'grabbing' : 'default',
                border: "1px solid var(--color-border)",
                background: "var(--color-surface-raised)",
                borderRadius: "var(--radius-md)",
              }}
              data-testid="topology-svg"
            >
              {/* Edges first (under nodes) */}
              {graph.edges.map(edge => {
                const src = nodePositions[edge.source];
                const tgt = nodePositions[edge.target];
                if (!src || !tgt) return null;
                return (
                  <line
                    key={edge.id}
                    x1={src.x}
                    y1={src.y}
                    x2={tgt.x}
                    y2={tgt.y}
                    stroke={EDGE_KIND_COLORS[edge.kind] || "#94a3b8"}
                    strokeWidth={2}
                    strokeDasharray={edge.kind === "vlan" ? "4,4" : "none"}
                    opacity={0.7}
                  />
                );
              })}

              {/* Nodes */}
              {graph.nodes.map(node => {
                const pos = nodePositions[node.id];
                if (!pos) return null;
                const category = SLUG_TO_CATEGORY[node.device_type] || "generic";
                const color = TYPE_HEX[category]?.fill || "#9ca3af";
                return (
                  <g
                    key={node.id}
                    transform={`translate(${pos.x},${pos.y})`}
                    className="cursor-pointer hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-blue-600"
                    role="link"
                    tabIndex={0}
                    aria-label={`${node.type}: ${node.label}`}
                    onClick={() => handleNodeClick(node)}
                    onKeyDown={(e) => {
                      // Keyboard equivalent of the click: Enter/Space opens the
                      // same device detail route (WCAG 2.2 AA keyboard access).
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        handleNodeClick(node);
                      }
                    }}
                    data-testid={`node-${node.id}`}
                  >
                    <circle
                      r={20}
                      fill={color}
                      stroke="#1f2937"
                      strokeWidth={1.5}
                    />
                    <text
                      textAnchor="middle"
                      dy="0.3em"
                      fontSize={10}
                      fontWeight="bold"
                      fill="white"
                    >
                      {node.label.substring(0, 3).toUpperCase()}
                    </text>
                    <title>{node.label} ({node.device_type})</title>
                  </g>
                );
              })}
            </svg>
          </>
        ) : null}
      </div>

      {/* Legend — one legend for the whole page: node fill (dots) and edge
          kind (line samples), each swatch labelled in text. */}
      <div
        className="mt-6 rounded-lg p-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)" }}
      >
        <h3 className="mb-3 text-sm font-semibold" style={{ color: "var(--color-text)" }}>Legend</h3>
        <div className="flex flex-wrap gap-6">
          <div>
            <h4 className="mb-2 text-xs font-medium" style={{ color: "var(--color-text-secondary)" }}>Node colors</h4>
            <div className="flex flex-wrap gap-2">
              {Object.entries(TYPE_HEX).map(([type, { fill }]) => (
                <div key={type} className="flex items-center gap-1.5 text-xs" style={{ color: "var(--color-text-secondary)" }}>
                  <div
                    aria-hidden="true"
                    className="h-3 w-3 rounded-full"
                    style={{ backgroundColor: fill, border: "1px solid var(--color-border)" }}
                  />
                  <span>{type.replace("-", " ")}</span>
                </div>
              ))}
            </div>
          </div>
          <div>
            <h4 className="mb-2 text-xs font-medium" style={{ color: "var(--color-text-secondary)" }}>Edge colors</h4>
            <div className="flex flex-wrap gap-2">
              {Object.entries(EDGE_KIND_COLORS).map(([kind, color]) => (
                <div key={kind} className="flex items-center gap-1.5 text-xs" style={{ color: "var(--color-text-secondary)" }}>
                  <svg width="16" height="8" aria-hidden="true">
                    <line
                      x1="1"
                      y1="4"
                      x2="15"
                      y2="4"
                      stroke={color}
                      strokeWidth={2}
                      strokeDasharray={kind === "vlan" ? "3,3" : "none"}
                    />
                  </svg>
                  <span>{kind}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

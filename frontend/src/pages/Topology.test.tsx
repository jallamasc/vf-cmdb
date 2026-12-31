import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Topology from "./Topology";
import { api } from "../api";



import { expectNoCriticalA11yViolations } from "../test/a11y";
// Mock lucide-react icons we use, preserve other exports
vi.mock("lucide-react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("lucide-react")>();
  return {
    ...actual,
    Filter: () => <span data-testid="filter-icon">Filter</span>,
    Search: () => <span data-testid="search-icon">Search</span>,
    Loader2: () => <span data-testid="loader-icon">Loader</span>,
  };
});

// Mock api module
vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      topology: vi.fn(),
    },
  };
});

// Mock useNavigate
const mockNavigate = vi.fn();
vi.mock("react-router-dom", async (orig) => {
  const actual = await orig<typeof import("react-router-dom")>();
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

describe("Topology page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.topology as any).mockResolvedValue({
      nodes: [],
      edges: [],
    });
  });

  it("shows loading initially", async () => {
    (api.topology as any).mockImplementation(() => new Promise(() => {})); // never resolves
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    expect(screen.getByText(/loading topology/i)).toBeTruthy();
  });

  it("shows empty state when no nodes", async () => {
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.topology).toHaveBeenCalledTimes(1));
    expect(screen.getByText(/no nodes found/i)).toBeTruthy();
  });

  it("renders nodes and edges", async () => {
    (api.topology as any).mockResolvedValue({
      nodes: [
        { id: "network-devices-1", type: "network-devices", label: "Switch 1", site_id: 1, rack_id: 1, rack_unit: 10, device_type: "network-devices" },
        { id: "physical-servers-2", type: "physical-servers", label: "Server 2", site_id: 1, rack_id: 1, rack_unit: 20, device_type: "physical-servers" },
      ],
      edges: [
        { id: "cable-1", kind: "cable", source: "network-devices-1", target: "physical-servers-2", label: "eth0" },
      ],
    });
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByTestId('node-network-devices-1')).toBeTruthy());
    expect(screen.getByTestId('node-physical-servers-2')).toBeTruthy();
    const svg = screen.getByTestId("topology-svg");
    expect(svg).toBeTruthy();
  });

  it("filters by site ID", async () => {
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.topology).toHaveBeenCalledTimes(1));
    const siteInput = screen.getByLabelText(/Site ID:/);
    fireEvent.change(siteInput, { target: { value: "5" } });
    await waitFor(() => expect(api.topology).toHaveBeenCalledTimes(2));
    expect((api.topology as any).mock.calls[1][0]).toEqual({ site_id: 5, edge_kind: ["cable", "interface", "vm_host", "vlan"] });
  });

  it("toggles edge kind", async () => {
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.topology).toHaveBeenCalledTimes(1));
    const cableCheckbox = screen.getByLabelText(/cable/);
    fireEvent.click(cableCheckbox);
    await waitFor(() => expect(api.topology).toHaveBeenCalledTimes(2));
    expect((api.topology as any).mock.calls[1][0]).toEqual({ edge_kind: ["interface", "vm_host", "vlan"] });
  });

  it("navigates on node click", async () => {
    (api.topology as any).mockResolvedValue({
      nodes: [
        { id: "network-devices-123", type: "network-devices", label: "Switch", site_id: 1, rack_id: 1, rack_unit: 10, device_type: "network-devices" },
      ],
      edges: [],
    });
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => screen.getByTestId('node-network-devices-123'));
    const nodeGroup = screen.getByTestId('node-network-devices-123').closest("g");
    fireEvent.click(nodeGroup!);
    expect(mockNavigate).toHaveBeenCalledWith("/devices/network_devices/123");
  });

  it("navigates on Enter/Space from the keyboard (WCAG 2.2 AA)", async () => {
    (api.topology as any).mockResolvedValue({
      nodes: [
        { id: "network-devices-456", type: "network-devices", label: "Switch", site_id: 1, rack_id: 1, rack_unit: 10, device_type: "network-devices" },
      ],
      edges: [],
    });
    render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    const nodeGroup = (await waitFor(() => screen.getByTestId('node-network-devices-456'))).closest("g")!;
    expect(nodeGroup.getAttribute("tabindex")).toBe("0");

    fireEvent.keyDown(nodeGroup, { key: "Enter" });
    expect(mockNavigate).toHaveBeenCalledWith("/devices/network_devices/456");

    mockNavigate.mockClear();
    fireEvent.keyDown(nodeGroup, { key: " " });
    expect(mockNavigate).toHaveBeenCalledWith("/devices/network_devices/456");
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("Topology a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    (api.topology as any).mockResolvedValue({ nodes: [], edges: [] });
    const { container } = render(
      <MemoryRouter>
        <Topology />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.queryByTestId("loader-icon")).toBeNull());
    await expectNoCriticalA11yViolations(container, "Topology");
  });
});

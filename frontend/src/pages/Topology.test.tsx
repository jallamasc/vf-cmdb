import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Topology from "./Topology";
import { api } from "../api";

// Mock react-zoom-pan-pinch
vi.mock("react-zoom-pan-pinch", () => ({
  TransformWrapper: ({ children }: any) => {
    if (typeof children === 'function') {
      const utils = { zoomIn: vi.fn(), zoomOut: vi.fn(), resetTransform: vi.fn() };
      return children(utils);
    }
    return <div data-testid="transform-wrapper">{children}</div>;
  },
  TransformComponent: ({ children }: any) => <div data-testid="transform-component">{children}</div>,
}));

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
    await waitFor(() => expect(screen.getByTitle(/Switch 1/)).toBeTruthy());
    expect(screen.getByTitle(/Server 2/)).toBeTruthy();
    const svg = screen.getByTestId("transform-component").querySelector("svg");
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
    expect((api.topology as any).mock.calls[1][0]).toEqual({ site_id: 5 });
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
    await waitFor(() => screen.getByTitle(/Switch/));
    const nodeGroup = screen.getByTitle(/Switch/).closest("g");
    fireEvent.click(nodeGroup!);
    expect(mockNavigate).toHaveBeenCalledWith("/devices/network_devices/123");
  });
});
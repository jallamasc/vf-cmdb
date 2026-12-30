// Phase 5 Task 26/27 — RackView must resolve a rack's floor/breadcrumb via
// Room or Section when it has no direct datacenter_floor_id (Req 21.1/22.1).
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import RackView from "./RackView";

import { expectNoCriticalA11yViolations } from "../test/a11y";
const FIXTURES: Record<string, any[]> = {
  sites: [{ id: 1, simple_name: "Site1" }],
  datacenters: [{ id: 1, site_id: 1, vf_long_name: "DC1" }],
  "datacenter-floors": [{ id: 1, datacenter_id: 1, name: "Floor1" }],
  rooms: [{ id: 1, datacenter_floor_id: 1, name: "Room1" }],
  sections: [{ id: 1, room_id: 1, name: "Section1" }],
  racks: [
    // Direct floor placement (the pre-existing case).
    { id: 1, datacenter_floor_id: 1, site_id: 1, vf_long_name: "RACK-FLOOR", total_units: 42 },
    // Room placement, no direct floor — must resolve via Room -> Floor.
    { id: 2, room_id: 1, vf_long_name: "RACK-ROOM", total_units: 42 },
    // Section placement, no direct floor/room — must resolve via
    // Section -> Room -> Floor.
    { id: 3, section_id: 1, vf_long_name: "RACK-SECTION", total_units: 42 },
  ],
  "rack-units": [],
  "device-interfaces": [],
  "power-outlets": [],
  "network-devices": [],
  "physical-servers": [],
  workstations: [],
  "power-devices": [],
  "network-device-types": [],
  "compute-device-types": [],
  "power-device-types": [],
  cables: [],
  "generic-entities": [],
};

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn((resource: string) => Promise.resolve(FIXTURES[resource] ?? [])),
    },
  };
});

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("RackView — Room/Section-aware breadcrumb resolution (Req 21.1/22.1)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("resolves the full Site/DC/Floor/Room breadcrumb for a room-parented rack", async () => {
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-ROOM").length).toBeGreaterThan(0));
    // Phase 6 Task 15 (Req 6.4) — Room now appears in the breadcrumb too.
    expect(screen.getAllByText("Site1 / DC1 / Floor1 / Room1").length).toBeGreaterThan(0);
  });

  it("resolves the full Site/DC/Floor/Room breadcrumb for a section-parented rack", async () => {
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-SECTION").length).toBeGreaterThan(0));
    expect(screen.getAllByText("Site1 / DC1 / Floor1 / Room1").length).toBeGreaterThan(0);
  });

  it("still resolves a directly floor-parented rack (no regression, no Room appended)", async () => {
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-FLOOR").length).toBeGreaterThan(0));
    // Only the direct-floor rack (no room/section) has the bare, un-suffixed
    // breadcrumb — the other two now also show "/ Room1".
    expect(screen.getAllByText("Site1 / DC1 / Floor1").length).toBe(1);
  });

  // Phase 6 Task 26/27 (Req 10.2) — a device's own Stencil_Override wins
  // over its type's stencil when both are set.
  it("prefers a mounted device's own stencil_url over its device-type's stencil_url", async () => {
    const withOverride: Record<string, any[]> = {
      ...FIXTURES,
      "rack-units": [
        {
          id: 500,
          rack_id: 1,
          unit_number: 1,
          device_type: "switch",
          device_id: 99,
          device_table: "network-devices",
          height_units: 1,
        },
      ],
      "network-devices": [
        { id: 99, device_type_id: 1, stencil_url: "https://override.example/nd.svg" },
      ],
      "network-device-types": [{ id: 1, stencil_url: "https://type.example/ndt.svg" }],
    };
    (await import("../api")).api.list = vi.fn((resource: string) =>
      Promise.resolve(withOverride[resource] ?? [])
    ) as any;
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-FLOOR").length).toBeGreaterThan(0));
    await waitFor(() => {
      const image = document.querySelector('image[href*="network-devices-99"]');
      expect(image).toBeTruthy();
    });
    expect(document.querySelector('image[href*="network-device-types-1"]')).toBeNull();
  });

  it("falls back to the device-type's stencil_url when the device has no override of its own", async () => {
    const withTypeOnly: Record<string, any[]> = {
      ...FIXTURES,
      "rack-units": [
        {
          id: 501,
          rack_id: 1,
          unit_number: 1,
          device_type: "switch",
          device_id: 98,
          device_table: "network-devices",
          height_units: 1,
        },
      ],
      "network-devices": [{ id: 98, device_type_id: 1, stencil_url: null }],
      "network-device-types": [{ id: 1, stencil_url: "https://type.example/ndt.svg" }],
    };
    (await import("../api")).api.list = vi.fn((resource: string) =>
      Promise.resolve(withTypeOnly[resource] ?? [])
    ) as any;
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-FLOOR").length).toBeGreaterThan(0));
    await waitFor(() => {
      const image = document.querySelector('image[href*="network-device-types-1"]');
      expect(image).toBeTruthy();
    });
  });

  it("Phase 6 Task 15 (Req 6.4): combines Floor+Section generated codes into one tag", async () => {
    const withCodes: Record<string, any[]> = {
      ...FIXTURES,
      "datacenter-floors": [{ id: 1, datacenter_id: 1, name: "Floor1", code: "DC1-F1" }],
      sections: [{ id: 1, room_id: 1, name: "Section1", code: "S1" }],
    };
    (await import("../api")).api.list = vi.fn((resource: string) =>
      Promise.resolve(withCodes[resource] ?? [])
    ) as any;
    wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-SECTION").length).toBeGreaterThan(0));
    expect(
      screen.getAllByText("Site1 / DC1 / Floor1 / Room1 (DC1-F1 S1)").length
    ).toBeGreaterThan(0);
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("RackView a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap(<RackView />);
    await waitFor(() => expect(screen.getAllByText("RACK-FLOOR").length).toBeGreaterThan(0));
    await expectNoCriticalA11yViolations(container, "RackView");
  });
});

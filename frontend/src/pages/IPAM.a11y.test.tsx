// Issue #84 — a11y gate for the redesigned IPAM page (no suite existed).
// One IPv4 subnet row exercises the segment table; everything else renders
// the real empty states.
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import IPAM from "./IPAM";
import { api } from "../api";
import { expectNoCriticalA11yViolations } from "../test/a11y";

const SUBNET_V4 = [
  {
    id: 3,
    network_cidr: "10.0.0.0/24",
    name: "mgmt",
    vlan_id: null,
    site_id: null,
    description: "management",
  },
];

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn((resource: string) =>
        resource === "subnets-ipv4" ? Promise.resolve(SUBNET_V4) : Promise.resolve([])
      ),
      reservations: vi.fn(() => Promise.resolve([])),
      utilization: vi.fn(() => Promise.resolve({ used: 2, total: 254 })),
      nextReserved: vi.fn(),
      createReservation: vi.fn(),
      deleteReservation: vi.fn(),
      create: vi.fn(),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <IPAM />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe("IPAM a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    // Settle: the subnet row only exists once api.list("subnets-ipv4") resolved.
    await waitFor(() =>
      expect(container.textContent).toContain("10.0.0.0/24")
    );
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "IPAM");
  });
});

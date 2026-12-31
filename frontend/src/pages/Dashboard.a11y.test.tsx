// Issue #84 — a11y gate for the redesigned dashboard page. Dashboard.test.ts
// only covers the route resolvers; this renders the page itself (mocked API)
// and runs axe over it.
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Dashboard from "./Dashboard";
import { api } from "../api";
import { expectNoCriticalA11yViolations } from "../test/a11y";

const DASHBOARD = {
  counts: {
    sites: 3,
    racks: 7,
    network_devices: 12,
    physical_servers: 5,
    virtual_machines: 9,
    containers_apps: 2,
    workstations: 4,
    vlans: 11,
    subnets_ipv4: 6,
    subnets_ipv6: 1,
    ip_assignments: 30,
  },
  recent_changes: [
    {
      id: 1,
      table_name: "vlans",
      record_id: 9,
      field_name: "name",
      old_value: "old",
      new_value: "new",
      changed_at: "2026-12-30T10:00:00Z",
      change_source: "manual",
    },
    {
      id: 2,
      table_name: "physical_servers",
      record_id: 4,
      field_name: "hostname",
      old_value: null,
      new_value: "srv4",
      changed_at: "2026-12-30T11:00:00Z",
      change_source: "ansible",
    },
  ],
};

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      dashboard: vi.fn(() => Promise.resolve(DASHBOARD)),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <Dashboard />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe("Dashboard a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    // Settle: the count cards (Links) only exist once api.dashboard resolved.
    await waitFor(() =>
      expect(container.querySelector('a[href="/vlans"]')).toBeTruthy()
    );
    await expectNoCriticalA11yViolations(container, "Dashboard");
  });
});

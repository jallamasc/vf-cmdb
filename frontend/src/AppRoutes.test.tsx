// Issue #61 — routing coverage: the two generic-CRUD network relations get
// real listings, and the three stale placeholder routes are gone (route AND
// nav entry), so navigating to them resolves to nothing.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";

vi.mock("./components/EntityGrid", () => ({
  default: ({ resource }: { resource: string }) => (
    <div data-testid={`entity-grid-${resource}`}>mock entity grid: {resource}</div>
  ),
}));

vi.mock("./api", async (orig) => {
  const actual = await orig<typeof import("./api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([]),
      metaVersion: vi.fn().mockResolvedValue({ version: "test" }),
      backupStatus: vi.fn().mockResolvedValue(null),
    },
  };
});

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("App routes — issue #61", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it.each([
    "/subnet-role-assignments",
    "/interface-vlan-memberships",
  ] as const)("resolves %s to a real listing grid", async (path) => {
    renderAt(path);
    // The listing loads its lookups first; the grid appears once those land.
    expect(
      await screen.findByTestId(`entity-grid-${path.slice(1)}`)
    ).toBeInTheDocument();
    // Nothing is left pointing at the placeholder for this route.
    expect(screen.queryByText(/placeholder/i)).not.toBeInTheDocument();
  });

  it.each([
    "/region-map",
    "/stencil-library",
    "/hardware-spec-detail",
  ] as const)("no longer routes %s to a stale placeholder", (path) => {
    renderAt(path);
    // The route (and its nav entry) was removed: nothing matches, so no
    // placeholder page and no listing grid is rendered — not a dead end
    // pretending to be a page.
    expect(screen.queryByText(/This page is a placeholder/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/mock entity grid/i)).not.toBeInTheDocument();
  });
});

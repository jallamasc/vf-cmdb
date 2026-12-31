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
      // Issue #24 slice D — the provisioning endpoints (slice B's) answer
      // empty; the page must render its honest empty states, not error.
      provisionConfigs: vi.fn().mockResolvedValue([]),
      provisionRuns: vi.fn().mockResolvedValue([]),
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

// Issue #85 — route-level code splitting: every route except the dashboard
// and placeholder pages is React.lazy'd. These tests prove a lazy boundary
// cannot break routing: the route still resolves to its real page content
// (the shared TableSkeleton fallback shows while the chunk loads).
describe("App routes — issue #85 (lazy routes)", () => {
  it("renders a lazily-loaded route's content after its chunk resolves", async () => {
    renderAt("/import");
    // The route suspends on first render: the shared skeleton fallback
    // (role="status" table shape from StatusStates) is what's on screen.
    expect(document.querySelector(".vf-skeleton-table")).not.toBeNull();
    // Once the chunk resolves the real page replaces it.
    expect(
      await screen.findByRole("heading", { name: "Bulk Import" })
    ).toBeInTheDocument();
    expect(document.querySelector(".vf-skeleton-table")).toBeNull();
  });
});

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
    // Issue #85: the page itself is now lazy, so this also waits for the
    // route chunk to load — give the default 1s findBy timeout more room.
    expect(
      await screen.findByTestId(`entity-grid-${path.slice(1)}`, undefined, {
        timeout: 5000,
      })
    ).toBeInTheDocument();
    // Nothing is left pointing at the placeholder for this route.
    expect(screen.queryByText(/placeholder/i)).not.toBeInTheDocument();
  });

  // Issue #24 slice D — the provisioning surface resolves like every other
  // lazy route, straight to its real content.
  it("resolves /provisioning to the Provisioning page", async () => {
    renderAt("/provisioning");
    expect(
      await screen.findByRole("heading", { name: "Provisioning" }, { timeout: 5000 })
    ).toBeInTheDocument();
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

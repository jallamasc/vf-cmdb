// Issue #84 — a11y gate for the redesigned changelog page (no suite existed).
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Changelog from "./Changelog";
import { api } from "../api";
import { expectNoCriticalA11yViolations } from "../test/a11y";

const ROWS = [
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
    table_name: "racks",
    record_id: 2,
    field_name: "notes",
    old_value: null,
    new_value: "reworked",
    changed_at: "2026-12-29T08:00:00Z",
    change_source: "ansible",
  },
];

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      changelog: vi.fn(() => Promise.resolve(ROWS)),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <Changelog />
    </QueryClientProvider>
  );
}

describe("Changelog a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    // Settle: rows only exist once api.changelog resolved.
    await waitFor(() => expect(screen.getAllByText("vlans").length).toBeGreaterThan(0));
    await expectNoCriticalA11yViolations(container, "Changelog");
  });
});

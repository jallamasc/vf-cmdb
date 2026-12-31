// Issue #84 — a11y gate for the patch panel view page (no suite existed).
// All resources resolve empty, so the page renders its real empty/selection
// states — exactly what a keyboard/screen-reader user first lands on.
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import PatchPanelView from "./PatchPanelView";
import { api } from "../api";
import { expectNoCriticalA11yViolations } from "../test/a11y";

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn(() => Promise.resolve([])),
      stencilUrl: vi.fn(() => ""),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <PatchPanelView />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe("PatchPanelView a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    // Settle: every RESOURCES query has been kicked off and resolved.
    await waitFor(() =>
      expect(
        (api.list as any).mock.calls.filter(
          (c: any[]) => c[0] === "patch-panel-ports"
        ).length
      ).toBeGreaterThan(0)
    );
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "PatchPanelView");
  });
});

// Issue #60 — wiring tests for the Naming Rules kernel page, including the
// dry-run flow over GET /naming-rules/{id}/dry-run (via api.dryRunNamingRule).
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import NamingRules from "./NamingRules";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";
let capturedProps: any = null;

vi.mock("../components/EntityGrid", () => ({
  default: (props: any) => {
    capturedProps = props;
    return (
      <div data-testid="entity-grid">
        {props.resource}
        {props.panel}
      </div>
    );
  },
}));

// vi.mock factories are hoisted — the fixtures must be created via
// vi.hoisted so the factory body can reference them.
const { RULE, DRY_RUN } = vi.hoisted(() => ({
  RULE: {
  id: 7,
  entity_type: "cables",
  rule_kind: "short_name",
  template: "{name}-{sequence}",
  separator: "",
    max_length: 20,
    enabled: true,
  },
  DRY_RUN: {
    id: 7,
    entity_type: "cables",
    rule_kind: "short_name",
    template: "{name}-{sequence}",
    separator: "",
    max_length: 20,
    enabled: true,
    rendered_example: "vfhm-A01-1",
    placeholders_used: ["class", "brand", "sequence", "domain", "site", "rack", "unit"],
  },
}));

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([RULE]),
      dryRunNamingRule: vi.fn().mockResolvedValue(DRY_RUN),
    },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <NamingRules />
    </QueryClientProvider>
  );
}

describe("NamingRules — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
  });

  it("renders an EntityGrid over the naming-rules resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("naming-rules");
    expect(api.list).toHaveBeenCalledWith("naming-rules");
  });

  it("requires entity type, rule kind and template on a new row", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(
      expect.arrayContaining(["entity_type", "rule_kind", "template"])
    );
  });

  it("exposes the four rule kinds as an enum dropdown", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const kind = capturedProps.columns.find((c: any) => c.field === "rule_kind");
    expect(kind.cellEditorParams.values).toEqual(
      expect.arrayContaining(["short_name", "long_name", "tia_path", "label"])
    );
  });

  it("runs the dry-run endpoint for the picked rule and shows the server render", async () => {
    wrap();
    await screen.findByLabelText("Naming rule");
    // The rule options arrive with the row data — wait for one before picking.
    await screen.findByRole("option", { name: /cables/ });
    fireEvent.change(screen.getByLabelText("Naming rule"), {
      target: { value: "7" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run dry-run" }));

    await waitFor(() => expect(api.dryRunNamingRule).toHaveBeenCalledWith(7));
    expect(await screen.findByText("vfhm-A01-1")).toBeDefined();
    expect(screen.getByText("{name}-{sequence}")).toBeDefined();
  });

  it("substitutes the sample into the {name} token", async () => {
    wrap();
    await screen.findByRole("option", { name: /cables/ });
    fireEvent.change(screen.getByLabelText("Naming rule"), {
      target: { value: "7" },
    });
    fireEvent.change(screen.getByLabelText(/Sample value for/), {
      target: { value: "patch-cable-01" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run dry-run" }));

    await screen.findByText("patch-cable-01-{sequence}");
  });

  it("shows an error when the dry-run endpoint fails", async () => {
    (api.dryRunNamingRule as any).mockRejectedValueOnce(new Error("404: Naming rule not found"));
    wrap();
    await screen.findByRole("option", { name: /cables/ });
    fireEvent.change(screen.getByLabelText("Naming rule"), {
      target: { value: "7" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run dry-run" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Dry-run failed");
  });

  it("shows the empty state when there are no rules", async () => {
    (api.list as any).mockResolvedValue([]);
    wrap();
    await screen.findByText("No naming rules defined yet");
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("NamingRules a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    const { container } = wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "NamingRules");
  });
});

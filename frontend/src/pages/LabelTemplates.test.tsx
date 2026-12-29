// Issue #60 — wiring tests for the Label Templates kernel page.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import LabelTemplates from "./LabelTemplates";
import { api } from "../api";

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

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: { ...actual.api, list: vi.fn().mockResolvedValue([]) },
  };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LabelTemplates />
    </QueryClientProvider>
  );
}

describe("LabelTemplates — kernel page (ADR-002)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = null;
  });

  it("renders an EntityGrid over the label-templates resource", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    expect(capturedProps.resource).toBe("label-templates");
    expect(api.list).toHaveBeenCalledWith("label-templates");
  });

  it("exposes media_code/object_kind as enum dropdowns and lines as JSON text", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const byField = new Map<string, any>(
      capturedProps.columns.map((c: any) => [c.field, c])
    );
    const media = byField.get("media_code");
    expect(media.cellEditorParams.values).toEqual(
      expect.arrayContaining(["tze-18", "tze-fx-12", "dymo-25x54", "hse"])
    );
    const kind = byField.get("object_kind");
    expect(kind.cellEditorParams.values).toEqual(
      expect.arrayContaining(["device", "port", "cable", "asset"])
    );
    expect(byField.get("lines")).toBeDefined();
    expect(byField.get("qr_field")).toBeDefined();
  });

  it("requires media, object kind, name and lines on a new row", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const fields = capturedProps.requiredFields.map((r: any) => r.field);
    expect(fields).toEqual(
      expect.arrayContaining(["media_code", "object_kind", "name", "lines"])
    );
  });

  it("pre-fills a new template on tze-18/device with a one-line token array", async () => {
    wrap();
    await waitFor(() => expect(capturedProps).not.toBeNull());
    const defaults = capturedProps.newRowDefaults;
    expect(defaults.media_code).toBe("tze-18");
    expect(defaults.object_kind).toBe("device");
    expect(defaults.lines).toEqual(["{short_name}"]);
  });

  it("shows the empty state when the table has no rows", async () => {
    wrap();
    await screen.findByText("No label templates defined yet");
  });
});

// Issue #33 — the reusable SiteFilter select.
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import SiteFilter from "./SiteFilter";
import { api } from "../api";

const SITES = [
  { id: 1, simple_name: "hq-bogota-1" },
  { id: 2, simple_name: "hq-medellin-1" },
];

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn((resource: string) =>
        resource === "sites" ? Promise.resolve(SITES) : Promise.resolve([])
      ),
    },
  };
});

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("SiteFilter", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.list as any).mockImplementation((resource: string) =>
      resource === "sites" ? Promise.resolve(SITES) : Promise.resolve([])
    );
  });

  it("is bound to GET /api/v1/sites and lists every site", async () => {
    wrap(<SiteFilter value="" onChange={() => {}} />);
    const select = await screen.findByLabelText("Filter by site");
    await waitFor(() => expect(screen.getByText("hq-bogota-1")).toBeTruthy());
    expect(screen.getByText("hq-medellin-1")).toBeTruthy();
    expect(select).not.toBeDisabled();
    expect(api.list).toHaveBeenCalledWith("sites");
  });

  it("reports the picked site id to onChange", async () => {
    const onChange = vi.fn();
    wrap(<SiteFilter value="" onChange={onChange} />);
    const select = await screen.findByLabelText("Filter by site");
    await screen.findByText("hq-medellin-1");
    fireEvent.change(select, { target: { value: "2" } });
    expect(onChange).toHaveBeenCalledWith(2);
  });

  it("reports '' (All sites) when the empty option is picked", async () => {
    const onChange = vi.fn();
    wrap(<SiteFilter value={2} onChange={onChange} />);
    const select = await screen.findByLabelText("Filter by site");
    await screen.findByText("hq-medellin-1");
    await waitFor(() => expect((select as HTMLSelectElement).value).toBe("2"));
    fireEvent.change(select, { target: { value: "" } });
    expect(onChange).toHaveBeenCalledWith("");
  });
});

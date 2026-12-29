import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import SimpleGridPage from "./SimpleGridPage";

let capturedProps: any[] = [];

vi.mock("../components/EntityGrid", () => ({
  default: (props: any) => {
    capturedProps.push(props);
    return (
      <div data-testid={`entity-grid-${props.resource}`}>
        mock entity grid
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

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Alert pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedProps = [];
  });

  it.each(["alert-rules", "alert-deliveries"] as const)(
    "renders %s grid",
    async (kind) => {
      wrap(<SimpleGridPage kind={kind} />);
      await waitFor(() =>
        expect(capturedProps.some((p) => p.resource === kind)).toBe(true)
      );
      const props = capturedProps.find((p) => p.resource === kind);
      expect(props).toBeDefined();
      expect(props.columns.length).toBeGreaterThan(0);
    }
  );
});
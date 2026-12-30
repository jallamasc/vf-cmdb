import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ImportWizard from "./ImportWizard";

import { expectNoCriticalA11yViolations } from "../test/a11y";
// Mock fetch globally
const mockFetch = vi.fn();
global.fetch = mockFetch;

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("ImportWizard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockFetch.mockReset();
  });

  it("renders step 1 with entity selector and file upload", async () => {
    // Mock the meta/entities endpoint
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => [
        { slug: "organizations", name: "Organizations" },
        { slug: "sites", name: "Sites" },
      ],
    });

    wrap(<ImportWizard />);

    // Wait for entities to load
    await waitFor(() =>
      expect(mockFetch).toHaveBeenCalledWith("/api/v1/meta/entities")
    );

    expect(screen.getByText(/Select Entity Type & Upload File/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Entity Type/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/File/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Preview Import/i })).toBeDisabled();
  });

  it("enables preview button when entity and file are selected", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => [{ slug: "organizations", name: "Organizations" }],
    });

    wrap(<ImportWizard />);
    await waitFor(() => expect(mockFetch).toHaveBeenCalled());

    // Simulate selecting an entity
    fireEvent.change(screen.getByLabelText(/Entity Type/i), {
      target: { value: "organizations" },
    });

    // Simulate selecting a file
    const file = new File(["dummy"], "test.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText(/File/i), {
      target: { files: [file] },
    });

    const previewButton = screen.getByRole("button", { name: /Preview Import/i });
    expect(previewButton).not.toBeDisabled();
  });

  it("calls preview endpoint and moves to step 2", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [{ slug: "organizations", name: "Organizations" }],
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          mapping: { "full_name": "full_name", "abbreviation": "abbreviation" },
          unknown_columns: [],
          rows: [{ __row: 1, full_name: "Test Org", abbreviation: "TO" }],
          errors: [],
          summary: { total_rows: 1, rows_with_errors: 0, unknown_columns_count: 0 },
        }),
      });

    wrap(<ImportWizard />);
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(1));

    // Select entity and file
    fireEvent.change(screen.getByLabelText(/Entity Type/i), {
      target: { value: "organizations" },
    });
    const file = new File(["dummy"], "test.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText(/File/i), {
      target: { files: [file] },
    });

    // Click preview
    fireEvent.click(screen.getByRole("button", { name: /Preview Import/i }));

    // Wait for second fetch call (preview endpoint)
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
    expect(mockFetch.mock.calls[1][0]).toMatch(
      /\/api\/v1\/imports\/organizations\/preview/
    );

    // Should now show column mapping step
    await waitFor(() =>
      expect(screen.getByText(/Column Mapping/i)).toBeInTheDocument()
    );
    // Wait for mapping table to render
    await waitFor(() =>
      expect(screen.getAllByText('full_name')).toHaveLength(2)
    );
    expect(screen.getAllByText('Mapped')).toHaveLength(2);
  });

  it("shows errors in preview step", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [{ slug: "organizations", name: "Organizations" }],
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          mapping: { "full_name": "full_name" },
          unknown_columns: [],
          rows: [],
          errors: [
            { row: 1, field: "full_name", message: "Required field missing" },
          ],
          summary: { total_rows: 2, rows_with_errors: 1, unknown_columns_count: 0 },
        }),
      });

    wrap(<ImportWizard />);
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText(/Entity Type/i), {
      target: { value: "organizations" },
    });
    const file = new File(["dummy"], "test.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText(/File/i), {
      target: { files: [file] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Preview Import/i }));

    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
    // Go to step 3 (preview errors)
    fireEvent.click(screen.getByRole("button", { name: /Next: Preview Errors/i }));

    await waitFor(() =>
      expect(screen.getByText(/Preview Errors/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/Required field missing/i)).toBeInTheDocument();
  });

  it("calls apply endpoint and moves to success step", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [{ slug: "organizations", name: "Organizations" }],
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          mapping: { "full_name": "full_name" },
          unknown_columns: [],
          rows: [],
          errors: [],
          summary: { total_rows: 1, rows_with_errors: 0, unknown_columns_count: 0 },
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          imported: 1,
          failed: 0,
          errors: [],
        }),
      });

    wrap(<ImportWizard />);
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText(/Entity Type/i), {
      target: { value: "organizations" },
    });
    const file = new File(["dummy"], "test.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText(/File/i), {
      target: { files: [file] },
    });
    fireEvent.click(screen.getByRole("button", { name: /Preview Import/i }));

    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
    // Skip mapping step
    fireEvent.click(screen.getByRole("button", { name: /Next: Preview Errors/i }));

    // Apply import
    fireEvent.click(screen.getByRole("button", { name: /Apply Import/i }));

    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(3));
    expect(mockFetch.mock.calls[2][0]).toMatch(
      /\/api\/v1\/imports\/organizations\/apply/
    );

    // Should show success step
    await waitFor(() =>
      expect(screen.getByText(/Import Complete/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/Imported 1 row/i)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: assert ZERO critical WCAG 2.2 AA violations.
// Serious findings are reported (console.warn) without failing, so the
// gate stays a signal rather than noise.
// ---------------------------------------------------------------------------
describe("ImportWizard a11y gate (issue #84)", () => {
  it("renders step 1 with zero critical axe violations", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => [
        { slug: "organizations", name: "Organizations" },
        { slug: "sites", name: "Sites" },
      ],
    });
    const { container } = wrap(<ImportWizard />);
    await screen.findByText(/Select Entity Type & Upload File/i);
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "ImportWizard");
  });
});

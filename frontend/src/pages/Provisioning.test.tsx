// Issue #24 slice D — the Provisioning page. No AG Grid here (the claim flow
// and run history are plain forms/tables), so the only mock is ../api: the
// tests exercise the REAL page while asserting the exact calls it makes.
//
// The claim/run endpoints are slice B's and don't exist in the backend yet —
// the tests cover both worlds: data flowing (tests 4–6) and the honest
// 404 "not deployed yet" state (test 2).
import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Provisioning from "./Provisioning";
import { api } from "../api";

import { expectNoCriticalA11yViolations } from "../test/a11y";

vi.mock("../api", async (orig) => {
  const actual = await orig<typeof import("../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      list: vi.fn().mockResolvedValue([]),
      provisionConfigs: vi.fn().mockResolvedValue([]),
      provisionClaim: vi.fn().mockResolvedValue({ id: 1 }),
      provisionRuns: vi.fn().mockResolvedValue([]),
    },
  };
});

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const PHYSICAL = [{ id: 3, theme_name: "atlas", vf_short_name: "vfatl01" }];
const VMS = [{ id: 7, vf_short_name: "vfzeta02" }];

const ONE_CONFIG = [
  {
    id: 11,
    device_type: "physical_servers",
    device_id: 3,
    device_label: "atlas",
    claimed_mac: "00:11:22:33:44:55",
    os_profile: "ubuntu-24.04",
    enabled: true,
    claimed_at: "2026-12-30T10:00:00Z",
  },
];

// Three runs in three states: a finished success with steps, a failed run,
// and one still running (no finished_at). Each exercises a different chip.
const THREE_RUNS = [
  {
    id: 1,
    config_id: 11,
    started_at: "2026-12-30T10:01:00Z",
    finished_at: "2026-12-30T10:09:00Z",
    outcome: "installed",
    steps: [
      { name: "DHCP/HTTP boot", status: "ok" },
      { name: "autoinstall seed", status: "ok" },
      { name: "Semaphore post-config", status: "ok" },
    ],
  },
  {
    id: 2,
    config_id: 11,
    started_at: "2026-12-29T08:00:00Z",
    finished_at: "2026-12-29T08:03:00Z",
    outcome: "failed",
    steps: [
      { name: "DHCP/HTTP boot", status: "ok" },
      { name: "autoinstall seed", status: "failed" },
    ],
  },
  {
    id: 3,
    config_id: 11,
    started_at: "2026-12-31T12:00:00Z",
    finished_at: null,
    outcome: "claimed",
    steps: [{ name: "DHCP/HTTP boot", status: "running" }],
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  (api.list as ReturnType<typeof vi.fn>).mockResolvedValue(PHYSICAL);
  (api.provisionConfigs as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  (api.provisionRuns as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  (api.provisionClaim as ReturnType<typeof vi.fn>).mockResolvedValue({ id: 1 });
});

describe("Provisioning (issue #24 slice D)", () => {
  it("renders the header, the claim flow and the explainer that nothing boots unclaimed", async () => {
    wrap(<Provisioning />);
    expect(
      await screen.findByRole("heading", { name: "Provisioning", level: 1 })
    ).toBeInTheDocument();
    // The claim contract, stated plainly.
    expect(
      screen.getByText(/Nothing boots unattended until a MAC is claimed/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/unclaimed MAC gets the generic netboot.xyz menu/i)
    ).toBeInTheDocument();
    // Claim form controls, each with a visible label.
    expect(screen.getByLabelText("Device type")).toBeInTheDocument();
    expect(screen.getByLabelText("Device")).toBeInTheDocument();
    expect(screen.getByLabelText("MAC address")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Claim MAC" })).toBeInTheDocument();
    // The device picker loads its options through api.list.
    await waitFor(() =>
      expect(api.list).toHaveBeenCalledWith("physical-servers")
    );
  });

  it("renders the honest unavailable state when the provisioning API answers 404", async () => {
    (api.provisionConfigs as ReturnType<typeof vi.fn>).mockRejectedValue(
      new Error("404: Not Found")
    );
    wrap(<Provisioning />);
    expect(
      await screen.findByText(/The provisioning API isn't deployed yet/i)
    ).toBeInTheDocument();
    // No invented claims, no run history for a backend that has none.
    expect(screen.queryByText("00:11:22:33:44:55")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("table", { name: /Claimed MACs and the devices/i })
    ).not.toBeInTheDocument();
  });

  it("claims a MAC through api.provisionClaim with device + MAC + optional OS profile", async () => {
    wrap(<Provisioning />);
    // Wait for the device options to land, then fill the form.
    await screen.findByRole("option", { name: /atlas/ });
    fireEvent.change(screen.getByLabelText("Device"), {
      target: { value: "3" },
    });
    fireEvent.change(screen.getByLabelText("MAC address"), {
      target: { value: "00:11:22:33:44:55" },
    });
    fireEvent.change(screen.getByLabelText("OS profile (optional)"), {
      target: { value: "ubuntu-24.04" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Claim MAC" }));
    await waitFor(() =>
      expect(api.provisionClaim).toHaveBeenCalledTimes(1)
    );
    expect(api.provisionClaim).toHaveBeenCalledWith({
      device_type: "physical_servers",
      device_id: 3,
      claimed_mac: "00:11:22:33:44:55",
      os_profile: "ubuntu-24.04",
    });
    // The confirmation tells the operator what the claim changes.
    expect(
      await screen.findByText(/Claimed 00:11:22:33:44:55 for atlas/)
    ).toBeInTheDocument();
  });

  it("blocks an invalid MAC before any call is made", async () => {
    wrap(<Provisioning />);
    await screen.findByRole("option", { name: /atlas/ });
    fireEvent.change(screen.getByLabelText("MAC address"), {
      target: { value: "not-a-mac" },
    });
    expect(screen.getByRole("button", { name: "Claim MAC" })).toBeDisabled();
    expect(screen.getByText(/Not a MAC address/)).toBeInTheDocument();
    expect(api.provisionClaim).not.toHaveBeenCalled();
  });

  it("renders run history in three states — success, failure, still running — with step status", async () => {
    (api.provisionConfigs as ReturnType<typeof vi.fn>).mockResolvedValue(ONE_CONFIG);
    (api.provisionRuns as ReturnType<typeof vi.fn>).mockResolvedValue(THREE_RUNS);
    wrap(<Provisioning />);
    await screen.findByRole("table", {
      name: /Provisioning runs for the selected device/i,
    });
    // The runs endpoint was hit for the one claimed device.
    await waitFor(() => expect(api.provisionRuns).toHaveBeenCalledWith(11));
    // State 1: finished success, all steps ok.
    expect(screen.getByText("installed")).toBeInTheDocument();
    // "DHCP/HTTP boot: ok" appears in both the success run and the failed
    // run's first step.
    expect(screen.getAllByText("DHCP/HTTP boot: ok").length).toBe(2);
    expect(screen.getByText("Semaphore post-config: ok")).toBeInTheDocument();
    // State 2: failure, with the failing step visible.
    expect(screen.getByText("failed")).toBeInTheDocument();
    expect(screen.getByText("autoinstall seed: failed")).toBeInTheDocument();
    // State 3: still running — no finished timestamp.
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("DHCP/HTTP boot: running")).toBeInTheDocument();
  });

  it("shows the no-runs empty state for a claimed device with no recorded boots", async () => {
    (api.provisionConfigs as ReturnType<typeof vi.fn>).mockResolvedValue(ONE_CONFIG);
    (api.provisionRuns as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    wrap(<Provisioning />);
    expect(
      await screen.findByText(/No provisioning runs recorded yet/i)
    ).toBeInTheDocument();
  });

  it("switches the device picker's resource with the device type", async () => {
    wrap(<Provisioning />);
    await screen.findByRole("option", { name: /atlas/ });
    (api.list as ReturnType<typeof vi.fn>).mockResolvedValue(VMS);
    fireEvent.change(screen.getByLabelText("Device type"), {
      target: { value: "virtual_machines" },
    });
    await waitFor(() =>
      expect(api.list).toHaveBeenCalledWith("virtual-machines")
    );
    expect(
      await screen.findByRole("option", { name: /vfzeta02/ })
    ).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Issue #84 — axe a11y gate: zero critical WCAG 2.2 AA violations, rendered
// with data on screen (the busiest state this page has).
// ---------------------------------------------------------------------------
describe("Provisioning a11y gate (issue #84)", () => {
  it("renders with zero critical axe violations", async () => {
    (api.provisionConfigs as ReturnType<typeof vi.fn>).mockResolvedValue(ONE_CONFIG);
    (api.provisionRuns as ReturnType<typeof vi.fn>).mockResolvedValue(THREE_RUNS);
    const { container } = wrap(<Provisioning />);
    await screen.findByRole("table", {
      name: /Provisioning runs for the selected device/i,
    });
    await new Promise((r) => setTimeout(r, 10));
    await expectNoCriticalA11yViolations(container, "Provisioning");
  });
});

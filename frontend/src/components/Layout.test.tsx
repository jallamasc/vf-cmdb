// Phase 5 Task 8 — every nav entry (and section header) renders an icon,
// not just text (Req 6.1).
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Layout from "./Layout";

function wrap() {
  // Layout now mounts <VersionFooter/>, which calls useQuery — it needs a
  // QueryClientProvider ancestor (as in the live app's main.tsx).
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<div>home</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Layout — navigation icons (Req 6.1)", () => {
  const sidebarLinks = (container: HTMLElement) =>
    Array.from(container.querySelectorAll("aside a[href]"));

  it("renders an svg icon inside every nav link", () => {
    const { container } = wrap();
    const links = sidebarLinks(container);
    expect(links.length).toBeGreaterThan(0);
    links.forEach((link) => {
      expect(link.querySelector("svg")).toBeTruthy();
    });
  });

  it("renders an icon next to every section header", () => {
    wrap();
    expect(screen.getByText("Reference / Admin").querySelector("svg")).toBeTruthy();
    expect(screen.getByText("Network & IPAM").querySelector("svg")).toBeTruthy();
  });
});

describe("Layout — accessibility foundation (issue #27)", () => {
  it("exposes a skip link that targets the main landmark", () => {
    const { container } = wrap();
    const skip = screen.getByText("Skip to main content") as HTMLAnchorElement;
    expect(skip.getAttribute("href")).toBe("#main");
    expect(container.querySelector("main#main")).toBeTruthy();
  });

  it("lists every navigation destination exactly once", () => {
    const { container } = wrap();
    const hrefs = Array.from(container.querySelectorAll("aside a[href]")).map((link) =>
      link.getAttribute("href")
    ) as string[];
    const duplicates = hrefs.filter((href, i) => hrefs.indexOf(href) !== i);
    expect(duplicates).toEqual([]);
  });
});

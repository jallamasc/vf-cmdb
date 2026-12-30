// Phase 5 Task 8 — every nav entry (and section header) renders an icon,
// not just text (Req 6.1).
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Layout from "./Layout";

const THEME_KEY = "vf-cmdb.theme";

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

describe("Layout — theme toggle (issue #76)", () => {
  // Plain save/restore rather than vi.stubGlobal: unstubbing globals clobbers
  // jsdom's window (localStorage becomes undefined) in this vitest version.
  let originalMatchMedia: typeof window.matchMedia;
  // happy-dom's localStorage is unavailable in this vitest run (Node needs
  // --localstorage-file), so tests install a Map-backed stub.
  const storage = new Map<string, string>();

  const stubPrefersDark = (matches: boolean) => {
    window.matchMedia = vi.fn().mockReturnValue({
      matches,
      media: "(prefers-color-scheme: dark)",
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      onchange: null,
      dispatchEvent: () => false,
    }) as unknown as typeof window.matchMedia;
  };

  beforeEach(() => {
    originalMatchMedia = window.matchMedia;
    storage.clear();
    Object.defineProperty(window, "localStorage", {
      value: {
        getItem: (k: string) => storage.get(k) ?? null,
        setItem: (k: string, v: string) => storage.set(k, String(v)),
        removeItem: (k: string) => storage.delete(k),
        clear: () => storage.clear(),
        key: (i: number) => Array.from(storage.keys())[i] ?? null,
        get length() {
          return storage.size;
        },
      },
      configurable: true,
      writable: true,
    });
    delete document.documentElement.dataset.theme;
    // jsdom's matchMedia (when present) always reports matches:false; stub it
    // so the prefers-color-scheme fallback is deterministic.
    stubPrefersDark(false);
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    delete (window as { localStorage?: unknown }).localStorage;
    delete document.documentElement.dataset.theme;
    cleanup();
  });

  it("the shell renders no string matching /placeholder/i", () => {
    const { container } = wrap();
    // Text nodes…
    expect(container.textContent ?? "").not.toMatch(/placeholder/i);
    // …and attribute values (aria-labels, titles, placeholders, class names).
    expect(container.innerHTML).not.toMatch(/placeholder/i);
  });

  it("clicking the toggle sets data-theme on <html> and persists it", () => {
    const { container } = wrap();
    // Stub prefers light → initial theme is light.
    expect(document.documentElement.dataset.theme).toBe("light");
    const button = screen.getByRole("button", { name: "Switch to dark mode" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    // Light mode shows the sun; dark mode shows the moon (lucide classes).
    expect(container.querySelector("svg.lucide-sun")).toBeTruthy();

    fireEvent.click(button);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" }).getAttribute("aria-pressed")).toBe("true");
    expect(container.querySelector("svg.lucide-moon")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Switch to light mode" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("light");
  });

  it("re-reads the persisted theme on mount", () => {
    window.localStorage.setItem(THEME_KEY, "dark");
    const { unmount } = wrap();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" }).getAttribute("aria-pressed")).toBe("true");
    unmount();
    delete document.documentElement.dataset.theme;

    window.localStorage.setItem(THEME_KEY, "light");
    wrap();
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("falls back to prefers-color-scheme when nothing is persisted", () => {
    stubPrefersDark(true);
    wrap();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" }).getAttribute("aria-pressed")).toBe("true");
  });
});

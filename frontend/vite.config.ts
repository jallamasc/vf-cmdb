/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import pkg from "./package.json";

export default defineConfig({
  plugins: [react()],
  // Build-time version exposed to the app (informational; the authoritative
  // running/update answer comes from the backend /api/v1/meta/version).
  define: {
    __APP_VERSION__: JSON.stringify(
      process.env.VF_VERSION || pkg.version || "dev",
    ),
    __APP_GIT_SHA__: JSON.stringify(process.env.VF_GIT_SHA || "unknown"),
  },
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/health": { target: "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
  test: {
    environment: "happy-dom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    // #67: vitest's default maxWorkers scales with CPU count (15 cores -> 14
    // forked workers), but this suite is memory-bound, not CPU-bound: each
    // happy-dom worker boots React + AG Grid (~150-300MB RSS) on a machine
    // that can be at <2% free RAM with swap nearly full. 14 concurrent forks
    // then swap-thrash and starve happy-dom timers, stretching tests 25x+
    // (AgGrid integration: 133ms isolated vs >5s in-suite) and timing tests
    // out. Cap the fork count to keep worker memory inside physical RAM.
    poolOptions: { forks: { minForks: 6, maxForks: 6 } },
  },
});

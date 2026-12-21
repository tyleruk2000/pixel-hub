/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The PixelHub service (FastAPI) listens here in development.
const BACKEND = "http://127.0.0.1:8080";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    // Served by the Python package; see ADR-6 in docs/architecture.md.
    outDir: "../src/pixelhub/web/static",
    // Vite collects notices from the modules that actually enter the bundle.
    license: { fileName: "third-party-licenses.json" },
    emptyOutDir: true,
    target: "es2020",
  },
  server: {
    proxy: {
      "/api": { target: BACKEND },
      "/ws": { target: BACKEND, ws: true },
    },
  },
  preview: {
    proxy: {
      "/api": { target: BACKEND },
      "/ws": { target: BACKEND, ws: true },
    },
  },
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.ts"],
      reporter: ["text", "json-summary"],
      thresholds: { lines: 30, functions: 22, branches: 27, statements: 30 },
    },
    // The dashboard theme test reads its stylesheet (?raw) to check every token.
    css: { include: [/dashboard\.css/] },
  },
});

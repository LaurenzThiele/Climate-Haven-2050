/// <reference types="vitest/config" />
import { resolve } from "node:path";
import { defineConfig } from "vite";

// BASE_PATH is set by the GitHub Pages workflow (e.g. "/climate-haven-2050/").
export default defineConfig({
  base: process.env.BASE_PATH ?? "./",
  build: {
    target: "es2022",
    // deck.gl + MapLibre are one ~2.1 MB chunk (~0.6 MB gzipped); splitting buys nothing here.
    chunkSizeWarningLimit: 2500,
    rollupOptions: {
      input: {
        main: resolve(__dirname, "index.html"),
        about: resolve(__dirname, "about.html"),
      },
    },
  },
  test: { environment: "node" },
});

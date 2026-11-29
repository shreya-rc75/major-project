import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, /api and /health are proxied to the FastAPI backend so the
// httpOnly refresh-token cookie is same-origin.
export default defineConfig({
  plugins: [react()],
  esbuild: { jsx: "automatic" },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: process.env.VITE_BACKEND_URL || "http://127.0.0.1:8000", changeOrigin: true },
      "/health": { target: process.env.VITE_BACKEND_URL || "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
  build: {
    chunkSizeWarningLimit: 1200,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.js",
    css: false,
  },
});

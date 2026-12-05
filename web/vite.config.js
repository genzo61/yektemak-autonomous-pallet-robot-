import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// "npm run build" ciktisi dist/ altina yazilir; filo backend'i (fleet/) onu API ile ayni kokenden
// sunar (--panel-dir). Gelistirmede (npm run dev) /api ve WebSocket'i Vite filo API'sine aktarir.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 400 },
  server: { proxy: { "/api": { target: "http://127.0.0.1:8091", ws: true }, "/healthz": "http://127.0.0.1:8091" } },
  test: { environment: "jsdom", globals: false, include: ["src/**/*.test.{js,jsx}"] },
});

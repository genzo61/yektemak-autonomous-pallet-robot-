import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// "npm run build" ciktisi ROS paketine kopyalanir; dashboard_server onu sunar ve /api/ isteklerini
// API v2'ye (127.0.0.1:8091) aktarir. Gelistirmede (npm run dev) ayni aktarimi Vite yapar.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "../src/yektemak_fleet/web", emptyOutDir: true, chunkSizeWarningLimit: 400 },
  server: { proxy: { "/api": "http://127.0.0.1:8091", "/healthz": "http://127.0.0.1:8091" } },
  test: { environment: "jsdom", globals: false, include: ["src/**/*.test.{js,jsx}"] },
});

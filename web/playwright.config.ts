import { defineConfig, devices } from "@playwright/test";

// Gercek filo backend'ine (fleet/, bellek modu, ROS koprusu yok) karsi uctan uca testler.
// Once `npm run build` (dist/) gerekir; backend dist/'i ayni portta sunar.
const PORT = Number(process.env.E2E_PORT ?? 18091);
const BASE_URL = process.env.E2E_BASE_URL ?? `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "off",
    locale: "tr-TR",
    // Onceden kurulu bir Chromium kullanmak icin (CI'da `npx playwright install` yeterli)
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1400, height: 900 } } }],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : {
        command: `uv run --project ../fleet --frozen movera-fleet --config e2e/fixtures/fleet.yaml --port ${PORT} --log-level warning`,
        url: `${BASE_URL}/api/v2/healthz`,
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
        stdout: "ignore",
        stderr: "pipe",
      },
});

import { defineConfig } from "@playwright/test";

// Requires the backend (:8000, freshly seeded) and frontend (:3000) to be running — see README.
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  workers: 1,
  use: { baseURL: process.env.E2E_BASE_URL || "http://localhost:3000", viewport: { width: 1400, height: 900 },
    // Optional: use a preinstalled Chromium instead of `npx playwright install`.
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  reporter: [["list"]],
});

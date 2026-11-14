import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  timeout: 120_000,
  workers: 1,
  use: {
    baseURL: process.env.EVANS_TEST_BASE_URL || "http://127.0.0.1:3000",
    viewport: { width: 1440, height: 950 },
    trace: "retain-on-failure",
    actionTimeout: 15_000,
    screenshot: "only-on-failure",
  },
  reporter: "list",
});

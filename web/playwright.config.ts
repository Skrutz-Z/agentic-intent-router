import { defineConfig } from "@playwright/test";

// Uses the system Chrome (no browser download). The app must already be running with
// ENABLE_MOCK_PROVIDER=1; see scripts/screenshots.ps1.
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.SHOT_BASE_URL ?? "http://127.0.0.1:8010",
    channel: "chrome",
    headless: true,
    deviceScaleFactor: 1,
    launchOptions: { args: ["--enable-unsafe-webgpu", "--use-angle=d3d11"] },
  },
});

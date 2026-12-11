import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  use: { baseURL: process.env.E2E_WEB_URL ?? "http://localhost:3100", headless: true },
  reporter: [["list"]],
});

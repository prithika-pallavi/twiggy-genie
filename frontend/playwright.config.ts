import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

// Browser tests. They use the Chrome that is already on this computer, start their own backend with an empty
// database, and test the built website. Run them with: npm test   (with the Python environment switched on)
const PORT = 8123;
const database = join(tmpdir(), `twiggy-e2e-${Date.now()}.db`).replaceAll("\\", "/");

export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  expect: { timeout: 12_000 },
  fullyParallel: true,
  workers: 2,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    channel: "chrome",
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
  },
  webServer: {
    command: "python run.py",
    cwd: "../backend",
    url: `http://localhost:${PORT}/healthz`,
    env: { PORT: String(PORT), DATABASE_URL: `sqlite:///${database}`, GENIE_MODE: "rules", PUBLIC_URL: "" },
  },
});

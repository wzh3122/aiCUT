import { defineConfig } from "@playwright/test";

const backendCommand = process.platform === "win32"
  ? "..\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --app-dir ..\\backend --host 127.0.0.1 --port 8001"
  : "python -m uvicorn app.main:app --app-dir ../backend --host 127.0.0.1 --port 8001";

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 30_000,
  workers: 1,
  reporter: "line",
  use: {
    baseURL: "http://127.0.0.1:4173",
    channel: process.env.CI ? undefined : "msedge",
    headless: true,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: backendCommand,
      url: "http://127.0.0.1:8001/api/health",
      env: { CLIPMATCH_DATABASE: "../backend/data/e2e.db", CLIPMATCH_STORAGE: "../backend/data/e2e_uploads", CLIPMATCH_REQUIRE_AUTH: "false", CLIPMATCH_ALLOWED_ORIGINS: "http://127.0.0.1:4173" },
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 4173",
      url: "http://127.0.0.1:4173",
      env: { CLIPMATCH_API_TARGET: "http://127.0.0.1:8001" },
      reuseExistingServer: false,
    },
  ],
});

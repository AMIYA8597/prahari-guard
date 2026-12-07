import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: {
    timeout: 15_000,
  },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://localhost:3010",
    trace: "on-first-retry",
  },
  webServer: [
    {
      command: "uv --directory ../backend run python ../web/e2e/support/run_e2e_backend.py",
      url: "http://127.0.0.1:8010/health/live",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npm run start -- --port 3010",
      url: "http://localhost:3010",
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        NEXT_PUBLIC_API_BASE_URL: "http://127.0.0.1:8010",
        NEXT_PUBLIC_FF_3D_NETWORK_SCENE: "true",
        NEXT_PUBLIC_FF_AI_CASE_SUMMARY: "true",
        NEXT_PUBLIC_FF_AI_EVIDENCE_SEARCH: "true",
        NEXT_PUBLIC_FF_AI_NOTICE_DRAFTING: "true",
        NEXT_PUBLIC_FF_AI_MULTILINGUAL_DRAFTING: "true",
        NEXT_PUBLIC_FF_AI_INVESTIGATION_ASSIST: "true",
        NEXT_PUBLIC_FF_DEV_DEMO_SIMULATOR: "true",
      },
    },
  ],
});

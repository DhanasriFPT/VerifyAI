import { defineConfig } from '@playwright/test';
import { BACKEND_DIR, FRONTEND_DIR } from './env';

const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python';

export default defineConfig({
  testDir: './tests',
  globalSetup: './global-setup.ts',
  fullyParallel: false, // shared dev database + per-IP login rate limit
  workers: 1,
  retries: 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: 'http://127.0.0.1:5173',
    // Uses the locally installed Microsoft Edge (no browser download needed).
    channel: process.env.PW_CHANNEL ?? 'msedge',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command: `${python} -m uvicorn verifyai.main:create_app --factory --app-dir src --host 127.0.0.1 --port 8000`,
      cwd: BACKEND_DIR,
      url: 'http://127.0.0.1:8000/api/v1/health',
      // The whole suite signs in from one IP; raise the per-IP login limit for this test server only
      // (the production default stays strict).
      env: { VERIFYAI_LOGIN_IP_MAX_ATTEMPTS: '500' },
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1',
      cwd: FRONTEND_DIR,
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});

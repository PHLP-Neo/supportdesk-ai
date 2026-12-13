import { defineConfig } from '@playwright/test'

export default defineConfig({
    testDir: './e2e',
    timeout: 30_000,
    retries: process.env.CI ? 2 : 0,
    workers: 1,

    use: {
        baseURL: 'http://127.0.0.1:5174',
        browserName: 'chromium',
        trace: 'retain-on-failure',
        screenshot: 'only-on-failure',
    },

    webServer: [
        {
            command: 'python -m uvicorn backend.main:app --host 127.0.0.1 --port 8002',
            cwd: '..',
            url: 'http://127.0.0.1:8002/health',
            reuseExistingServer: false,
            timeout: 60_000,
            env: {
                POSTGRES_DB: 'supportdesk_e2e',
                ALLOWED_ORIGINS: '["http://127.0.0.1:5174"]',
                SESSION_COOKIE_SECURE: 'false',
            },
        },
        {
            command: 'npm run dev -- --mode e2e',
            url: 'http://127.0.0.1:5174',
            reuseExistingServer: false,
            timeout: 60_000,
        },
    ],
})
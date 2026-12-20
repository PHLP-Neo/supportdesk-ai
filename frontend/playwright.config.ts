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
                VISITOR_DEMO_ENABLED: 'true',
                DOCUMENT_JOBS_ENABLED: 'true',
                RESOLUTION_WEBHOOK_URL: 'https://receiver.example.test/hook',
                RESOLUTION_WEBHOOK_SECRET: 'playwright-webhook-only',
                ALLOWED_ORIGINS: '["http://127.0.0.1:5174"]',
                SESSION_COOKIE_SECURE: 'false',
                STORAGE_ENDPOINT: 'http://127.0.0.1:8334',
                STORAGE_ACCESS_KEY: 'playwright-access',
                STORAGE_SECRET_KEY: 'playwright-secret',
                STORAGE_BUCKET: 'supportdesk-e2e',
            },
        },
        {
            command: 'npm run dev -- --mode e2e --bypass-lock',
            url: 'http://127.0.0.1:5174',
            reuseExistingServer: false,
            timeout: 60_000,
        },
    ],
})
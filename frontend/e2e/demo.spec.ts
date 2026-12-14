import { expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

test('visitor can manage the same ticket as customer and agent', async ({ page }) => {
    const title = `E2E visitor ticket ${crypto.randomUUID()}`

    let sandboxId: number | undefined

    try {
        await page.goto('/')
        const [started] = await Promise.all([
            page.waitForResponse(response =>
                new URL(response.url()).pathname === '/api/v1/demo/start'
                && response.request().method() === 'POST',
            ),
            page.getByRole('button', { name: 'Try live demo' }).click(),
        ])
        expect(started.status()).toBe(201)
        sandboxId = (await started.json()).organisation_id
    
        await expect(page.getByText('Role: customer', { exact: true })).toBeVisible()

        await page.getByLabel('Title').fill(title)
        await page.getByLabel('Description').fill('Checking the demo role switch.')
        await page.getByRole('button', { name: 'Create ticket' }).click()

        const ticket = page.getByRole('listitem').filter({ hasText: title })
        await expect(ticket).toBeVisible()

        await page.getByRole('button', { name: 'Switch to agent view' }).click()
        await expect(page.getByText('Role: agent', { exact: true })).toBeVisible()
        await ticket.getByRole('button', { name: 'View details' }).click()
        await expect(page.getByRole('heading', { name: 'Manage ticket' })).toBeVisible()
        await expect(page.getByText('Uploads are disabled in the visitor demo.')).toBeVisible()

        await page.getByRole('button', { name: 'Switch to customer view' }).click()
        await expect(page.getByText('Role: customer', { exact: true })).toBeVisible()
        await ticket.getByRole('button', { name: 'View details' }).click()

        const details = page.getByRole('region', { name: 'Ticket details' })
        await expect(details).toContainText(title)
        await expect(details.getByRole('heading', { name: 'Manage ticket' })).toHaveCount(0)
    } finally {
        if (sandboxId !== undefined) {
            execFileSync('python', ['-c', `
import sys
from datetime import UTC, datetime
from sqlalchemy import update
from backend.database import engine
from backend.models import Organisation

if engine.url.database != "supportdesk_e2e":
    raise RuntimeError("Demo teardown requires supportdesk_e2e")

with engine.begin() as db:
    db.execute(
        update(Organisation)
        .where(
            Organisation.id == int(sys.argv[1]),
            Organisation.demo_expires_at.is_not(None),
        )
        .values(demo_expires_at=datetime.now(UTC))
    )
`, String(sandboxId)], {
                cwd: fileURLToPath(new URL('../..', import.meta.url)),
                env: { ...process.env, POSTGRES_DB: 'supportdesk_e2e' },
                stdio: 'inherit',
            })
        }
    }
})
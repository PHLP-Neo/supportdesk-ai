import { test, expect } from '@playwright/test'

test('customer creates and retrieves a persistent ticket', async ({ page }) => {
    const title = `E2E customer ticket ${crypto.randomUUID()}`
    const description = 'My application crashes during startup.'

    await page.goto('/')

    await page.getByLabel('Email').fill('customer1.a@example.com')
    await page.getByLabel('Password').fill('playwright-test-only')

    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(
        page.getByRole('heading', { name: 'Tickets' }),
    ).toBeVisible()

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill(description)

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    const ticket = page.getByRole('listitem').filter({
        hasText: title,
    })

    await expect(ticket).toBeVisible()

    await page.reload()

    await expect(ticket).toBeVisible()

    await ticket.getByRole('button', {
        name: 'View details',
    }).click()

    const details = page.getByRole('region', {
        name: 'Ticket details',
    })

    await expect(details).toContainText(title)
    await expect(details).toContainText(description)

    await expect(
        details.getByRole('heading', { name: 'Manage ticket' }),
    ).toHaveCount(0)

    await page.getByRole('button', { name: 'Sign out' }).click()

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()
})
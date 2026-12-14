import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

async function signIn(page: Page, email: string) {
    await page.goto('/')

    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password').fill('playwright-test-only')

    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(
        page.getByRole('heading', { name: 'Tickets' }),
    ).toBeVisible()
}

async function openTicket(page: Page, title: string) {
    const ticket = page.getByRole('listitem').filter({
        hasText: title,
    })

    await ticket.getByRole('button', {
        name: 'View details',
    }).click()

    await expect(
        page.getByRole('region', { name: 'Ticket details' }),
    ).toContainText(title)
}

test('staff manages a ticket and protects internal notes', async ({
    page,
}) => {
    const title = `E2E staff ticket ${crypto.randomUUID()}`
    const internalNote = 'Private investigation in progress.'
    const publicReply = 'We are investigating your issue.'

    await signIn(page, 'customer1.a@example.com')

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('Unable to sign in.')

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    await page.getByRole('button', { name: 'Sign out' }).click()

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()

    await signIn(page, 'agent.a@example.com')
    await openTicket(page, title)

    await page.getByLabel('Priority').selectOption('high')
    await page.getByLabel('Category').selectOption('bug')
    await page.getByLabel('Status', { exact: true })
        .selectOption('in_progress')

    await page.getByLabel('Assigned agent').selectOption({
        label: 'agent.a@example.com',
    })

    await page.getByRole('button', { name: 'Save changes' }).click()

    await expect(
        page.getByText('Priority: normal → high'),
    ).toBeVisible()

    await expect(
        page.getByText('Status: open → in progress'),
    ).toBeVisible()

    await page.getByRole('checkbox', {
        name: /Internal note/,
    }).check()

    await page.getByRole('textbox', {
        name: 'Internal note',
    }).fill(internalNote)

    await page.getByRole('button', {
        name: 'Save internal note',
    }).click()

    await expect(
        page.getByText(internalNote, { exact: true }),
    ).toBeVisible()

    await page.getByRole('checkbox', {
        name: /Internal note/,
    }).uncheck()

    await page.getByRole('textbox', {
        name: 'Public reply',
    }).fill(publicReply)

    await page.getByRole('button', { name: 'Post reply' }).click()

    await expect(
        page.getByText(publicReply, { exact: true }),
    ).toBeVisible()

    await page.getByRole('button', { name: 'Sign out' }).click()

    await expect(
        page.getByRole('heading', { name: 'Sign in' }),
    ).toBeVisible()

    await signIn(page, 'customer1.a@example.com')
    await openTicket(page, title)

    await expect(
        page.getByText(publicReply, { exact: true }),
    ).toBeVisible()

    await expect(
        page.getByText(internalNote, { exact: true }),
    ).toHaveCount(0)

    await expect(
        page.getByRole('heading', { name: 'Manage ticket' }),
    ).toHaveCount(0)
})

test('stale ticket updates cannot overwrite newer changes', async ({
    page,
    context,
}) => {
    const title = `E2E conflict ticket ${crypto.randomUUID()}`

    await signIn(page, 'agent.a@example.com')

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill(
        'Testing concurrent ticket updates.',
    )

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    await openTicket(page, title)

    const secondPage = await context.newPage()

    await secondPage.goto('/')
    await openTicket(secondPage, title)

    await expect(
        secondPage.getByLabel('Priority'),
    ).toHaveValue('normal')

    await page.getByLabel('Priority').selectOption('high')

    await page.getByRole('button', {
        name: 'Save changes',
    }).click()

    await expect(
        page.getByText('Priority: normal → high'),
    ).toBeVisible()

    await secondPage.getByLabel('Category').selectOption('feature')

    await secondPage.getByRole('button', {
        name: 'Save changes',
    }).click()

    await expect(
        secondPage.getByText(/Someone else updated this ticket/),
    ).toBeVisible()

    await expect(
        secondPage.getByLabel('Category'),
    ).toHaveValue('feature')

    await expect(
        secondPage.getByRole('button', { name: 'Save changes' }),
    ).toBeDisabled()

    await secondPage.getByRole('button', {
        name: 'Close details',
    }).click()

    await openTicket(secondPage, title)

    await expect(
        secondPage.getByLabel('Priority'),
    ).toHaveValue('high')

    await expect(
        secondPage.getByLabel('Category'),
    ).toHaveValue('')

    await expect(
        secondPage.getByText('Priority: normal → high'),
    ).toBeVisible()

    await expect(
        secondPage.getByText(/Updated by user #/),
    ).toHaveCount(1)
})

test('staff can review and override a category suggestion before saving', async ({ page }) => {
    const title = `E2E category suggestion ${crypto.randomUUID()}`

    await signIn(page, 'agent.a@example.com')
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill('Export crashes after the update.')
    await page.getByRole('button', { name: 'Create ticket' }).click()
    await expect(page.getByText(/Ticket #\d+ created\./)).toBeVisible()

    await page.route('**/api/v1/tickets/*/category-suggestion', async (route) => {
        await route.fulfill({
            json: { category: 'bug', model_version: 'test-v1' },
        })
    })

    await openTicket(page, title)
    const category = page.getByLabel('Category', { exact: true })
    const suggest = page.getByRole('button', { name: 'Suggest category' })

    await expect(category).toHaveValue('')
    await suggest.click()
    await expect(category).toHaveValue('bug')
    await expect(page.getByText('Suggested bug · test-v1')).toBeVisible()

    await page.getByRole('button', { name: 'Close details' }).click()
    await openTicket(page, title)
    await expect(category).toHaveValue('')

    await suggest.click()
    await expect(category).toHaveValue('bug')
    await category.selectOption('question')
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Category: Not set → question')).toBeVisible()

    await page.reload()
    await openTicket(page, title)
    await expect(category).toHaveValue('question')
})
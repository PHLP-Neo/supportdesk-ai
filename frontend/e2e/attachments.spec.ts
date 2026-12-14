import { test, expect, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'


async function createTicketAndOpenDetails(page: Page) {
    const title = `E2E attachment ticket ${crypto.randomUUID()}`

    await page.goto('/')

    await page.getByLabel('Email').fill('customer1.a@example.com')
    await page.getByLabel('Password').fill('playwright-test-only')

    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(
        page.getByRole('heading', { name: 'Tickets' }),
    ).toBeVisible()

    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Description').fill(
        'Testing attachment upload and download.',
    )

    await page.getByRole('button', { name: 'Create ticket' }).click()

    await expect(
        page.getByText(/Ticket #\d+ created\./),
    ).toBeVisible()

    const ticket = page.getByRole('listitem').filter({
        hasText: title,
    })

    await ticket.getByRole('button', {
        name: 'View details',
    }).click()

    const details = page.getByRole('region', {
        name: 'Ticket details',
    })

    await expect(
        details.getByText('No attachments yet.'),
    ).toBeVisible()

    return { ticket, details }
}

test('customer uploads and downloads an attachment', async ({ page }) => {
    const { ticket, details } = await createTicketAndOpenDetails(page)

    const content = Buffer.from('SupportDesk attachment integrity test')

    await details.getByLabel('Select files').setInputFiles({
        name: 'example.txt',
        mimeType: 'text/plain',
        buffer: content,
    })

    await details.getByRole('button', {
        name: 'Upload files',
    }).click()

    await expect(
        details.getByText('example.txt', { exact: true }),
    ).toBeVisible()

    await expect(
        details.getByText(/1 of 3 attachments used/),
    ).toBeVisible()

    await page.reload()

    await ticket.getByRole('button', {
        name: 'View details',
    }).click()

    await expect(
        details.getByText('example.txt', { exact: true }),
    ).toBeVisible()

    const downloadPromise = page.waitForEvent('download')

    await details.getByRole('link', {
        name: 'Download',
    }).click()

    const download = await downloadPromise

    expect(download.suggestedFilename()).toBe('example.txt')

    const downloadedContent = await readFile(await download.path())

    expect(downloadedContent.equals(content)).toBe(true)
})

test('rejects invalid attachments', async ({ page }) => {
    const { details } = await createTicketAndOpenDetails(page)

    const input = details.getByLabel('Select files')
    const upload = details.getByRole('button', {
        name: 'Upload files',
    })

    await input.setInputFiles({
        name: 'empty.txt',
        mimeType: 'text/plain',
        buffer: Buffer.alloc(0),
    })

    await upload.click()

    await expect(details.getByRole('alert')).toContainText(
        'empty.txt is empty.',
    )

    await input.setInputFiles({
        name: 'oversized.txt',
        mimeType: 'text/plain',
        buffer: Buffer.alloc(5 * 1024 * 1024 + 1),
    })

    await upload.click()

    await expect(details.getByRole('alert')).toContainText(
        'exceeds the 5 MB limit',
    )

    await input.setInputFiles({
        name: 'fake.png',
        mimeType: 'image/png',
        buffer: Buffer.from('This is not a PNG image.'),
    })

    await upload.click()

    await expect(details.getByRole('alert')).toContainText(
        'Not actually a PNG',
    )

    await expect(
        details.getByText('No attachments yet.'),
    ).toBeVisible()
})

test('rejects duplicate attachment content', async ({ page }) => {
    const { details } = await createTicketAndOpenDetails(page)

    const content = Buffer.from('Identical file content')

    const input = details.getByLabel('Select files')
    const upload = details.getByRole('button', {
        name: 'Upload files',
    })

    await input.setInputFiles({
        name: 'original.txt',
        mimeType: 'text/plain',
        buffer: content,
    })

    await upload.click()

    await expect(
        details.getByText('original.txt', { exact: true }),
    ).toBeVisible()

    await input.setInputFiles({
        name: 'renamed.txt',
        mimeType: 'text/plain',
        buffer: content,
    })

    await upload.click()

    await expect(details.getByRole('alert')).toContainText(
        'Duplicate attachment',
    )

    await expect(
        details.getByText(/1 of 3 attachments used/),
    ).toBeVisible()

    await expect(
        details.getByRole('link', { name: 'Download' }),
    ).toHaveCount(1)
})

test('supports multiple uploads and enforces quota', async ({ page }) => {
    const { details } = await createTicketAndOpenDetails(page)

    const input = details.getByLabel('Select files')
    const upload = details.getByRole('button', {
        name: 'Upload files',
    })

    const files = [1, 2, 3, 4].map((number) => ({
        name: `file-${number}.txt`,
        mimeType: 'text/plain',
        buffer: Buffer.from(`File content ${number}`),
    }))

    await input.setInputFiles(files.slice(0, 2))
    await upload.click()

    await expect(
        details.getByText(/2 of 3 attachments used/),
    ).toBeVisible()

    await input.setInputFiles(files.slice(2))
    await upload.click()

    await expect(details.getByRole('alert')).toContainText(
        'You can upload only 1 more file',
    )

    await input.setInputFiles(files[2])
    await upload.click()

    await expect(
        details.getByText('Attachment limit reached.'),
    ).toBeVisible()

    await expect(
        details.getByRole('link', { name: 'Download' }),
    ).toHaveCount(3)

    await expect(input).toHaveCount(0)
})

test('retries remaining files after a partial upload failure', async ({
    page,
}) => {
    const { details } = await createTicketAndOpenDetails(page)

    const files = [1, 2, 3].map((number) => ({
        name: `retry-${number}.txt`,
        mimeType: 'text/plain',
        buffer: Buffer.from(`Retry test content ${number}`),
    }))

    let uploadAttempts = 0

    await page.route('**/api/v1/tickets/*/attachments', async (route) => {
        if (route.request().method() !== 'POST') {
            await route.continue()
            return
        }

        uploadAttempts++

        if (uploadAttempts === 2) {
            await route.fulfill({
                status: 503,
                contentType: 'application/json',
                json: {
                    detail: 'Attachment storage unavailable',
                },
            })
            return
        }

        await route.continue()
    })

    await details.getByLabel('Select files').setInputFiles(files)

    await details.getByRole('button', {
        name: 'Upload files',
    }).click()

    await expect(details.getByRole('alert')).toContainText(
        'Attachment storage unavailable',
    )

    await expect(
        details.getByText(/1 of 3 attachments used/),
    ).toBeVisible()

    await expect(
        details.getByText('retry-1.txt', { exact: true }),
    ).toBeVisible()

    await details.getByRole('button', {
        name: 'Retry remaining files',
    }).click()

    await expect(
        details.getByText(/3 of 3 attachments used/),
    ).toBeVisible()

    await expect(
        details.getByRole('link', { name: 'Download' }),
    ).toHaveCount(3)

    expect(uploadAttempts).toBe(4)
})